from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Sum
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .forms import ReviewForm
from .geo import distance_m, meters_to_degrees
from .models import Restaurant, Review
from .ratings import bayesian_score, global_mean

# 기본 위치: 신촌역 (브라우저 위치를 못 받았거나 서비스 지역 밖일 때 사용)
DEFAULT_LAT = 37.555134
DEFAULT_LON = 126.936893
SERVICE_RADIUS_M = 1000  # 데이터를 모은 범위 (신촌역 반경 1km)

# 점심시간 계산 기준 (README의 "점심 1시간" 아이디어를 숫자로 정리)
EAT_MIN = 25            # 식사 시간
WAIT_MIN = 10           # 주문 후 음식이 나오기까지
WALK_M_PER_MIN = 67     # 걷는 속도: 시속 약 4km
DETOUR = 1.3            # 실제 길은 직선보다 약 30% 더 멂


def to_float(value, default):
    """주소창 값이 비었거나 이상하면 기본값 사용"""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def get_location(params):
    """
    주소창(lat, lon)에서 기준 위치를 정한다.
    반환: (검색에 쓸 위도, 경도, 위치 상태, 사용자가 보낸 위도, 경도)
    위치 상태: default(기본 위치) / mine(내 위치) / outside(서비스 지역 밖)
    """
    lat = to_float(params.get("lat"), None)
    lon = to_float(params.get("lon"), None)

    if lat is None or lon is None:
        return DEFAULT_LAT, DEFAULT_LON, "default", DEFAULT_LAT, DEFAULT_LON
    if distance_m(DEFAULT_LAT, DEFAULT_LON, lat, lon) > SERVICE_RADIUS_M:
        # 검색은 신촌역 기준으로 하되, 사용자 좌표는 보관 (조건을 바꿔도 위치를 다시 묻지 않도록)
        return DEFAULT_LAT, DEFAULT_LON, "outside", lat, lon
    return lat, lon, "mine", lat, lon


def walk_minutes(distance):
    return max(round(distance * DETOUR / WALK_M_PER_MIN), 1)


def with_review_stats(queryset):
    """리뷰 수·평균·합계를 DB에서 한 번에 계산해서 붙이기 (식당마다 따로 조회하지 않도록)"""
    return queryset.annotate(
        review_count=Count("reviews"),
        rating_avg=Avg("reviews__rating"),
        rating_sum=Sum("reviews__rating"),
    )


def restaurant_list(request):
    lat, lon, location_status, user_lat, user_lon = get_location(request.GET)
    lunch_min = int(to_float(request.GET.get("lunch"), 60))
    category = request.GET.get("category", "")
    sort = request.GET.get("sort", "distance")

    # 1) 왕복으로 걸을 수 있는 시간 -> 편도 최대 직선거리
    one_way_min = max((lunch_min - EAT_MIN - WAIT_MIN) / 2, 0)
    max_distance = one_way_min * WALK_M_PER_MIN / DETOUR

    # 2) DB에서 사각형 범위로 먼저 거르기 (전체를 다 계산하지 않도록)
    d_lat, d_lon = meters_to_degrees(max_distance, lat)
    qs = Restaurant.objects.filter(
        lat__range=(lat - d_lat, lat + d_lat),
        lon__range=(lon - d_lon, lon + d_lon),
    )
    if category:
        qs = qs.filter(category_main=category)
    qs = with_review_stats(qs)

    # 3) 남은 것만 정확한 거리 계산 + 베이지안 점수
    mean = global_mean()
    results = []
    for r in qs:
        dist = distance_m(lat, lon, r.lat, r.lon)
        if dist <= max_distance:
            r.distance = round(dist)
            r.walk_min = walk_minutes(dist)
            r.score = bayesian_score(r.rating_sum or 0, r.review_count, mean)
            results.append(r)

    if sort == "rating":
        # 리뷰 있는 곳 먼저 → 점수 높은 순 → 리뷰 많은 순 → 가까운 순
        # (리뷰 없는 곳은 점수가 전체 평균이라, 평균보다 조금 낮은 진짜 리뷰보다 위로 가는 것을 막음)
        results.sort(key=lambda r: (r.review_count == 0, -r.score, -r.review_count, r.distance))
    else:
        sort = "distance"
        results.sort(key=lambda r: r.distance)

    categories = (
        Restaurant.objects.values_list("category_main", flat=True)
        .distinct()
        .order_by("category_main")
    )

    # 지도에 넘길 데이터 (템플릿에서 json_script로 안전하게 JSON 변환)
    map_data = {
        "center": {"lat": lat, "lon": lon},
        "radius": round(max_distance),
        "places": [
            {
                "name": r.name,
                "lat": r.lat,
                "lon": r.lon,
                "walk_min": r.walk_min,
                "category": r.category_main,
                "url": reverse("restaurants:detail", args=[r.pk]),
            }
            for r in results
        ],
    }

    context = {
        "restaurants": results,
        "categories": categories,
        "selected_category": category,
        "sort": sort,
        "lunch_min": lunch_min,
        "one_way_min": round(one_way_min, 1),
        "max_distance": round(max_distance),
        "eat_min": EAT_MIN,
        "wait_min": WAIT_MIN,
        "location_status": location_status,
        "user_lat": user_lat,
        "user_lon": user_lon,
        "map_data": map_data,
        "kakao_js_key": settings.KAKAO_JS_KEY,
        "query": request.GET.urlencode(),  # 상세 페이지 갔다가 돌아올 때 검색 조건 유지
    }
    return render(request, "restaurants/list.html", context)


def restaurant_detail(request, pk, form=None):
    restaurant = get_object_or_404(with_review_stats(Restaurant.objects.all()), pk=pk)
    reviews = restaurant.reviews.select_related("user")
    score = bayesian_score(restaurant.rating_sum or 0, restaurant.review_count, global_mean())

    # 목록에서 넘어온 위치가 있으면 도보 시간 표시
    lat, lon, location_status, _, _ = get_location(request.GET)
    dist = distance_m(lat, lon, restaurant.lat, restaurant.lon)

    my_review = None
    if request.user.is_authenticated:
        my_review = reviews.filter(user=request.user).first()
        if form is None:
            form = ReviewForm(instance=my_review)

    context = {
        "restaurant": restaurant,
        "reviews": reviews,
        "score": score,
        "my_review": my_review,
        "form": form,
        "distance": round(dist),
        "walk_min": walk_minutes(dist),
        "location_status": location_status,
        "kakao_js_key": settings.KAKAO_JS_KEY,
        "query": request.GET.urlencode(),
        "map_data": {"lat": restaurant.lat, "lon": restaurant.lon, "name": restaurant.name},
    }
    return render(request, "restaurants/detail.html", context)


def detail_url(pk, query):
    """상세 페이지 주소 (검색 조건은 다시 인코딩해서 안전하게 붙임)"""
    url = reverse("restaurants:detail", args=[pk])
    query = QueryDict(query).urlencode()
    return f"{url}?{query}" if query else url


@login_required
@require_POST
def review_save(request, pk):
    """리뷰 작성 또는 수정 (한 사람당 식당 하나에 리뷰 1개)"""
    restaurant = get_object_or_404(Restaurant, pk=pk)
    my_review = Review.objects.filter(restaurant=restaurant, user=request.user).first()
    form = ReviewForm(request.POST, instance=my_review)

    if form.is_valid():
        review = form.save(commit=False)
        review.restaurant = restaurant
        review.user = request.user
        review.save()
        messages.success(request, "리뷰를 수정했어요." if my_review else "리뷰를 등록했어요.")
        return redirect(detail_url(pk, request.POST.get("query", "")))

    # 입력이 잘못됐으면 오류 메시지와 함께 상세 페이지 다시 보여주기
    request.GET = QueryDict(request.POST.get("query", ""))
    return restaurant_detail(request, pk, form=form)


@login_required
@require_POST
def review_delete(request, pk):
    review = get_object_or_404(Review, restaurant_id=pk, user=request.user)  # 내 리뷰만 찾음
    review.delete()
    messages.success(request, "리뷰를 삭제했어요.")
    return redirect(detail_url(pk, request.POST.get("query", "")))
