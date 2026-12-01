from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from .models import Favorite, Restaurant, Review
from .ratings import PRIOR_WEIGHT, bayesian_score

SINCHON = {"lat": 37.555134, "lon": 126.936893}


def make_restaurant(name, d_lat=0.0, **kwargs):
    return Restaurant.objects.create(
        kakao_id=name, name=name, category_main=kwargs.pop("category", "한식"),
        lat=SINCHON["lat"] + d_lat, lon=SINCHON["lon"], **kwargs,
    )


class BayesianScoreTest(TestCase):
    def test_few_reviews_stay_near_mean(self):
        # 리뷰 1개짜리 5점은 리뷰 30개짜리 4.6점보다 낮아야 한다
        mean = 3.5
        one_five = bayesian_score(5, 1, mean)
        many_good = bayesian_score(4.6 * 30, 30, mean)
        self.assertLess(one_five, many_good)

    def test_no_reviews_equals_mean(self):
        self.assertEqual(bayesian_score(0, 0, 3.7), 3.7)

    def test_formula(self):
        self.assertAlmostEqual(bayesian_score(10, 2, 4.0), (PRIOR_WEIGHT * 4.0 + 10) / (PRIOR_WEIGHT + 2))


class RestaurantListTest(TestCase):
    def setUp(self):
        self.near = make_restaurant("가까운집", d_lat=0.001)          # 약 110m
        self.far = make_restaurant("먼집", d_lat=0.005)               # 약 560m
        self.out = make_restaurant("범위밖", d_lat=0.009)             # 약 1km (60분 기준 밖)
        self.users = [User.objects.create_user(f"u{i}", password="pw!12345", nickname=f"n{i}") for i in range(6)]

    def test_lunch_time_limits_distance(self):
        res = self.client.get(reverse("restaurants:list"))
        names = [r.name for r in res.context["restaurants"]]
        self.assertEqual(names, ["가까운집", "먼집"])

    def test_sort_by_rating_uses_bayesian_score(self):
        # 먼집: 5점 리뷰 6개 / 가까운집: 5점 리뷰 1개 → 평점순이면 먼집이 먼저
        for u in self.users:
            Review.objects.create(restaurant=self.far, user=u, rating=5, content="좋아요")
        Review.objects.create(restaurant=self.near, user=self.users[0], rating=5, content="좋아요")
        res = self.client.get(reverse("restaurants:list"), {"sort": "rating"})
        names = [r.name for r in res.context["restaurants"]]
        self.assertEqual(names[0], "먼집")

    def test_reviewed_restaurants_come_first_in_rating_sort(self):
        # 평균보다 낮은 리뷰라도 리뷰가 있는 곳이 리뷰 없는 곳보다 먼저
        Review.objects.create(restaurant=self.far, user=self.users[0], rating=5, content="최고")
        Review.objects.create(restaurant=self.far, user=self.users[1], rating=5, content="최고")
        Review.objects.create(restaurant=self.near, user=self.users[2], rating=4, content="괜찮음")
        self.out.lat = self.near.lat  # 범위 안으로 옮겨서 리뷰 없는 식당 하나 추가
        self.out.save()
        res = self.client.get(reverse("restaurants:list"), {"sort": "rating"})
        names = [r.name for r in res.context["restaurants"]]
        self.assertEqual(names, ["먼집", "가까운집", "범위밖"])

    def test_outside_location_falls_back_to_sinchon(self):
        res = self.client.get(reverse("restaurants:list"), {"lat": 37.4979, "lon": 127.0276})  # 강남역
        self.assertEqual(res.context["location_status"], "outside")
        self.assertEqual(len(res.context["restaurants"]), 2)


class ReviewTest(TestCase):
    def setUp(self):
        self.r = make_restaurant("테스트식당")
        self.user = User.objects.create_user("jaeho", password="pw!12345", nickname="재호")
        self.other = User.objects.create_user("other", password="pw!12345", nickname="다른사람")
        self.save_url = reverse("restaurants:review_save", args=[self.r.pk])
        self.delete_url = reverse("restaurants:review_delete", args=[self.r.pk])

    def test_login_required(self):
        res = self.client.post(self.save_url, {"rating": 5, "content": "맛있어요"})
        self.assertEqual(res.status_code, 302)
        self.assertIn(reverse("accounts:login"), res["Location"])
        self.assertEqual(Review.objects.count(), 0)

    def test_create_then_update_keeps_one_review(self):
        self.client.login(username="jaeho", password="pw!12345")
        self.client.post(self.save_url, {"rating": 5, "content": "처음"})
        self.client.post(self.save_url, {"rating": 3, "content": "다시 가보니 보통"})
        self.assertEqual(Review.objects.count(), 1)
        review = Review.objects.get()
        self.assertEqual((review.rating, review.content), (3, "다시 가보니 보통"))

    def test_invalid_rating_rejected(self):
        self.client.login(username="jaeho", password="pw!12345")
        res = self.client.post(self.save_url, {"rating": 9, "content": "조작"})
        self.assertEqual(res.status_code, 200)  # 폼 오류와 함께 다시 보여줌
        self.assertEqual(Review.objects.count(), 0)

    def test_cannot_delete_others_review(self):
        Review.objects.create(restaurant=self.r, user=self.other, rating=4, content="남의 리뷰")
        self.client.login(username="jaeho", password="pw!12345")
        res = self.client.post(self.delete_url)
        self.assertEqual(res.status_code, 404)
        self.assertEqual(Review.objects.count(), 1)

    def test_delete_own_review(self):
        Review.objects.create(restaurant=self.r, user=self.user, rating=4, content="내 리뷰")
        self.client.login(username="jaeho", password="pw!12345")
        self.client.post(self.delete_url)
        self.assertEqual(Review.objects.count(), 0)

    def test_redirect_keeps_search_query_safely(self):
        self.client.login(username="jaeho", password="pw!12345")
        res = self.client.post(self.save_url, {"rating": 4, "content": "굿", "query": "lunch=90&sort=rating"})
        self.assertEqual(res["Location"], reverse("restaurants:detail", args=[self.r.pk]) + "?lunch=90&sort=rating")

    def test_detail_page_shows_reviews_escaped(self):
        Review.objects.create(restaurant=self.r, user=self.other, rating=4, content="<script>alert(1)</script>")
        res = self.client.get(reverse("restaurants:detail", args=[self.r.pk]))
        self.assertContains(res, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(res, "<script>alert(1)</script>")


class FavoriteTest(TestCase):
    def setUp(self):
        self.r = make_restaurant("찜식당")
        self.user = User.objects.create_user("jaeho", password="pw!12345", nickname="재호")
        self.other = User.objects.create_user("other", password="pw!12345", nickname="다른사람")
        self.toggle_url = reverse("restaurants:favorite_toggle", args=[self.r.pk])

    def test_login_required(self):
        res = self.client.post(self.toggle_url)
        self.assertIn(reverse("accounts:login"), res["Location"])
        self.assertFalse(Favorite.objects.exists())

    def test_toggle_on_and_off(self):
        self.client.login(username="jaeho", password="pw!12345")
        self.client.post(self.toggle_url)
        self.assertTrue(Favorite.objects.filter(user=self.user, restaurant=self.r).exists())
        self.client.post(self.toggle_url)
        self.assertFalse(Favorite.objects.exists())

    def test_get_does_not_toggle(self):
        self.client.login(username="jaeho", password="pw!12345")
        res = self.client.get(self.toggle_url)
        self.assertEqual(res.status_code, 405)  # POST만 허용
        self.assertFalse(Favorite.objects.exists())

    def test_favorite_list_shows_only_mine(self):
        other_r = make_restaurant("남의찜")
        Favorite.objects.create(user=self.user, restaurant=self.r)
        Favorite.objects.create(user=self.other, restaurant=other_r)
        self.client.login(username="jaeho", password="pw!12345")
        res = self.client.get(reverse("restaurants:favorites"))
        self.assertContains(res, "찜식당")
        self.assertNotContains(res, "남의찜")

    def test_next_to_other_site_is_ignored(self):
        self.client.login(username="jaeho", password="pw!12345")
        res = self.client.post(self.toggle_url, {"next": "https://evil.example.com/"})
        self.assertEqual(res["Location"], reverse("restaurants:detail", args=[self.r.pk]))

    def test_next_inside_site_is_used(self):
        self.client.login(username="jaeho", password="pw!12345")
        res = self.client.post(self.toggle_url, {"next": "/favorites/"})
        self.assertEqual(res["Location"], "/favorites/")


class RandomPickTest(TestCase):
    def setUp(self):
        self.near = make_restaurant("가까운집", d_lat=0.001)
        self.japanese = make_restaurant("일식집", d_lat=0.002, category="일식")
        self.out = make_restaurant("범위밖", d_lat=0.009)
        self.user = User.objects.create_user("jaeho", password="pw!12345", nickname="재호")
        self.url = reverse("restaurants:random")

    def picked(self, params=None):
        res = self.client.get(self.url, params or {})
        location = res["Location"]
        for r in Restaurant.objects.all():
            if location.startswith(reverse("restaurants:detail", args=[r.pk])):
                return r.name
        return None

    def test_picks_only_inside_range(self):
        names = {self.picked() for _ in range(30)}
        self.assertEqual(names, {"가까운집", "일식집"})

    def test_respects_category(self):
        names = {self.picked({"category": "일식"}) for _ in range(10)}
        self.assertEqual(names, {"일식집"})

    def test_excludes_places_i_rated_low(self):
        Review.objects.create(restaurant=self.near, user=self.user, rating=1, content="별로")
        self.client.login(username="jaeho", password="pw!12345")
        names = {self.picked() for _ in range(20)}
        self.assertEqual(names, {"일식집"})

    def test_only_favorites(self):
        Favorite.objects.create(user=self.user, restaurant=self.near)
        self.client.login(username="jaeho", password="pw!12345")
        names = {self.picked({"only_favorites": "1"}) for _ in range(10)}
        self.assertEqual(names, {"가까운집"})

    def test_no_candidates_goes_back_to_list(self):
        res = self.client.get(self.url, {"category": "없는카테고리", "lunch": "60"})
        self.assertTrue(res["Location"].startswith(reverse("restaurants:list")))
        self.assertIn("category=", res["Location"])
