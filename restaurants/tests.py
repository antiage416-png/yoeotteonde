from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from .models import Favorite, Restaurant, Review, ReviewTag
from .ratings import PRIOR_WEIGHT, bayesian_score

SINCHON = {"lat": 37.555134, "lon": 126.936893}


def make_restaurant(name, d_lat=0.0, **kwargs):
    return Restaurant.objects.create(
        license_no=kwargs.pop("license_no", name), name=name, category_main=kwargs.pop("category", "한식"),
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


class FilterTest(TestCase):
    def setUp(self):
        self.good = make_restaurant("맛집", d_lat=0.001)
        self.soso = make_restaurant("보통집", d_lat=0.002)
        self.no_review = make_restaurant("리뷰없는집", d_lat=0.003)
        self.bar = make_restaurant("호프집", d_lat=0.001, category="술집")
        self.closed = make_restaurant("폐업집", d_lat=0.001, is_open=False)
        u1 = User.objects.create_user("a", password="pw!12345", nickname="a")
        u2 = User.objects.create_user("b", password="pw!12345", nickname="b")
        Review.objects.create(restaurant=self.good, user=u1, rating=4, content="굿")
        Review.objects.create(restaurant=self.good, user=u2, rating=3, content="괜찮")   # 평균 3.5
        Review.objects.create(restaurant=self.soso, user=u1, rating=3, content="보통")   # 평균 3.0

    def names(self, params=None):
        res = self.client.get(reverse("restaurants:list"), params or {})
        return {r.name for r in res.context["restaurants"]}

    def test_default_excludes_bars_and_closed(self):
        self.assertEqual(self.names(), {"맛집", "보통집", "리뷰없는집"})

    def test_include_bars(self):
        self.assertIn("호프집", self.names({"include_bars": "1"}))

    def test_choosing_bar_category_shows_bars(self):
        self.assertEqual(self.names({"category": "술집"}), {"호프집"})

    def test_high_rated_only(self):
        # 평균 3.5 이상 + 리뷰 1개 이상
        self.assertEqual(self.names({"high_rated": "1"}), {"맛집"})

    def test_random_pick_respects_filters(self):
        res = self.client.get(reverse("restaurants:random"), {"high_rated": "1"})
        self.assertTrue(res["Location"].startswith(reverse("restaurants:detail", args=[self.good.pk])))
        self.assertIn("high_rated=1", res["Location"])  # 돌아갈 때 필터 유지

    def test_closed_restaurant_detail_shows_notice(self):
        res = self.client.get(reverse("restaurants:detail", args=[self.closed.pk]))
        self.assertContains(res, "영업 중이 아닌 곳")


class BadgeAndTagTest(TestCase):
    def setUp(self):
        from datetime import date
        self.old = make_restaurant("노포집", d_lat=0.001, licensed_on=date(1995, 3, 1))
        self.new = make_restaurant("새집", d_lat=0.002, licensed_on=date(2024, 3, 1))
        self.model = make_restaurant("모범집", d_lat=0.003, is_excellent=True)
        self.user = User.objects.create_user("jaeho", password="pw!12345", nickname="재호")
        self.other = User.objects.create_user("other", password="pw!12345", nickname="다른사람")

    def names(self, params):
        res = self.client.get(reverse("restaurants:list"), params)
        return {r.name for r in res.context["restaurants"]}

    def test_old_shop(self):
        self.assertTrue(self.old.is_old_shop)
        self.assertFalse(self.new.is_old_shop)
        self.assertFalse(make_restaurant("날짜없음").is_old_shop)

    def test_franchise_is_not_old_shop(self):
        from datetime import date
        franchise = make_restaurant("이디야", d_lat=0.004, licensed_on=date(1977, 6, 9))
        self.assertFalse(franchise.is_old_shop)  # 1977년 허가 자리라도 체인점이면 배지 없음
        res = self.client.get(reverse("restaurants:list"), {"badge": "old"})
        self.assertNotIn("이디야", {r.name for r in res.context["restaurants"]})

    def test_regular_keyword(self):
        self.client.login(username="jaeho", password="pw!12345")
        self.client.post(reverse("restaurants:review_save", args=[self.old.pk]),
                         {"rating": 5, "content": "30년 단골", "tags": ["regular"]})
        self.assertEqual(list(ReviewTag.objects.values_list("tag", flat=True)), ["regular"])
        res = self.client.get(reverse("restaurants:list"), {"tag": "regular"})
        self.assertEqual([r.name for r in res.context["restaurants"]], ["노포집"])

    def test_badge_filters(self):
        self.assertEqual(self.names({"badge": "old"}), {"노포집"})
        self.assertEqual(self.names({"badge": "excellent"}), {"모범집"})
        self.assertEqual(self.names({"badge": "any"}), {"노포집", "모범집"})
        self.assertEqual(self.names({"badge": "이상한값"}), {"노포집", "새집", "모범집"})  # 잘못된 값은 무시

    def test_review_tags_saved_and_replaced(self):
        self.client.login(username="jaeho", password="pw!12345")
        url = reverse("restaurants:review_save", args=[self.new.pk])
        self.client.post(url, {"rating": 5, "content": "빨라요", "tags": ["fast", "solo"]})
        review = Review.objects.get()
        self.assertEqual(set(review.tags.values_list("tag", flat=True)), {"fast", "solo"})
        self.client.post(url, {"rating": 4, "content": "수정", "tags": ["value"]})
        self.assertEqual(list(review.tags.values_list("tag", flat=True)), ["value"])

    def test_invalid_tag_rejected(self):
        self.client.login(username="jaeho", password="pw!12345")
        res = self.client.post(reverse("restaurants:review_save", args=[self.new.pk]),
                               {"rating": 5, "content": "x", "tags": ["hack"]})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(Review.objects.exists())

    def test_tag_filter_and_counts_not_inflated(self):
        r1 = Review.objects.create(restaurant=self.new, user=self.user, rating=5, content="a")
        r2 = Review.objects.create(restaurant=self.new, user=self.other, rating=3, content="b")
        for review, tags in ((r1, ["fast", "solo"]), (r2, ["fast"])):
            for t in tags:
                ReviewTag.objects.create(review=review, tag=t)

        res = self.client.get(reverse("restaurants:list"), {"tag": "fast"})
        found = res.context["restaurants"]
        self.assertEqual([r.name for r in found], ["새집"])
        # 키워드로 걸렀어도 리뷰 수·평균은 그대로여야 함 (JOIN으로 부풀려지지 않음)
        self.assertEqual((found[0].review_count, found[0].rating_avg), (2, 4.0))
        self.assertEqual(found[0].top_tags[0], (ReviewTag.LABELS["fast"], 2))

    def test_detail_shows_tag_counts_and_badges(self):
        review = Review.objects.create(restaurant=self.old, user=self.user, rating=5, content="a")
        ReviewTag.objects.create(review=review, tag="no_wait")
        res = self.client.get(reverse("restaurants:detail", args=[self.old.pk]))
        self.assertContains(res, "웨이팅이 없어요")
        self.assertContains(res, "넘은 자리")

    def test_random_respects_badge(self):
        res = self.client.get(reverse("restaurants:random"), {"badge": "excellent"})
        self.assertTrue(res["Location"].startswith(reverse("restaurants:detail", args=[self.model.pk])))


class DedupeTest(TestCase):
    def setUp(self):
        from datetime import date
        self.etc = make_restaurant("버거옥", license_no="B1", category="기타", licensed_on=date(2024, 11, 19))
        self.real = make_restaurant("버거옥", license_no="B2", category="양식", licensed_on=date(2024, 11, 8))
        self.far = make_restaurant("버거옥", license_no="B3", d_lat=0.003, category="양식")  # 약 330m 떨어진 다른 지점
        self.old = make_restaurant("고기랑", license_no="G1", category="일식", licensed_on=date(1991, 1, 16))
        self.new = make_restaurant("고기랑", license_no="G2", category="일식", licensed_on=date(2018, 8, 2))
        self.user = User.objects.create_user("jaeho", password="pw!12345", nickname="재호")

    def test_merge_keeps_specific_category_and_hides_duplicate(self):
        from restaurants.dedupe import merge_duplicates
        Review.objects.create(restaurant=self.etc, user=self.user, rating=5, content="중복 쪽 리뷰")
        Favorite.objects.create(restaurant=self.etc, user=self.user)

        groups, hidden = merge_duplicates()
        self.assertEqual((groups, hidden), (2, 2))

        self.etc.refresh_from_db()
        self.assertEqual((self.etc.is_open, self.etc.duplicate_of_id), (False, self.real.pk))  # '기타' 쪽을 숨김
        self.assertTrue(Restaurant.objects.get(pk=self.far.pk).is_open)                       # 멀리 있는 지점은 그대로
        self.assertEqual(Review.objects.get().restaurant_id, self.real.pk)                     # 리뷰·찜은 대표로 이동
        self.assertEqual(Favorite.objects.get().restaurant_id, self.real.pk)

        kept = Restaurant.objects.get(name="고기랑", is_open=True)
        self.assertEqual(kept.pk, self.new.pk)                       # 더 최근 인허가가 대표
        self.assertEqual(kept.licensed_on.year, 1991)                # 자리 나이는 가장 이른 날짜로

        self.assertEqual(merge_duplicates(), (0, 0))                 # 다시 돌려도 그대로

    def test_list_shows_one_and_old_link_redirects(self):
        from restaurants.dedupe import merge_duplicates
        merge_duplicates()
        res = self.client.get(reverse("restaurants:list"))
        names = [r.name for r in res.context["restaurants"]]
        self.assertEqual(names.count("버거옥"), 2)  # 같은 자리 중복 1개 숨김, 330m 떨어진 지점은 별개
        res = self.client.get(reverse("restaurants:detail", args=[self.etc.pk]), {"lunch": "60"})
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res["Location"], reverse("restaurants:detail", args=[self.real.pk]) + "?lunch=60")
