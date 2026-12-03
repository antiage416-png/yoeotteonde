import random
from datetime import date

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Q, Sum
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .categories import BAR
from .forms import ReviewForm
from .franchises import franchise_q
from .geo import distance_m, meters_to_degrees
from .models import OLD_SHOP_YEARS, Favorite, Restaurant, Review, ReviewTag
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

MIN_RATING = 3.5        # "★3.5 이상만" 필터 기준 (우리 서비스 리뷰 평균)

BADGE_CHOICES = [
    ("any", "🏅🏛️🕰️ 인증 아무거나"),
    ("excellent", "🏅 모범음식점"),
    ("centennial", "🏛️ 백년가게"),
    ("old", f"🕰️ {OLD_SHOP_YEARS}년 넘은 식당 자리"),
]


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


def lunch_range(lunch_min):
    """점심시간(분) -> 편도로 걸을 수 있는 시간(분), 최대 직선거리(m)"""
    one_way_min = max((lunch_min - EAT_MIN - WAIT_MIN) / 2, 0)
    return one_way_min, one_way_min * WALK_M_PER_MIN / DETOUR


def get_filters(params):
    """주소창의 검색 조건 읽기 (목록 화면과 랜덤 추천이 함께 사용)"""
    badge = params.get("badge", "")
    tag = params.get("tag", "")
    return {
        "category": params.get("category", ""),
        "include_bars": params.get("include_bars") == "1",
        "high_rated": params.get("high_rated") == "1",
        "badge": badge if badge in dict(BADGE_CHOICES) else "",
        "tag": tag if tag in ReviewTag.LABELS else "",
    }


def old_shop_cutoff():
    """'오래된 식당 자리' 기준일: 오늘로부터 OLD_SHOP_YEARS년 전 (2월 29일이면 28일로)"""
    today = date.today()
    try:
        return today.replace(year=today.year - OLD_SHOP_YEARS)
    except ValueError:
        return today.replace(year=today.year - OLD_SHOP_YEARS, day=28)


def badge_q(badge):
    old = Q(licensed_on__lte=old_shop_cutoff()) & ~franchise_q()
    return {
        "excellent": Q(is_excellent=True),
        "centennial": Q(is_centennial=True),
        "old": old,
        "any": Q(is_excellent=True) | Q(is_centennial=True) | old,
    }[badge]


def find_nearby(lat, lon, max_distance, category="", include_bars=False, high_rated=False, badge="", tag=""):
    """
    기준 위치에서 max_distance(m) 안의 영업 중인 식당 목록 (목록 화면과 랜덤 추천이 함께 사용)
    각 식당에 distance, walk_min, score, review_count, rating_avg가 붙어서 나옴
    """
    # 1) DB에서 사각형 범위로 먼저 거르기 (전체를 다 계산하지 않도록)
    d_lat, d_lon = meters_to_degrees(max_distance, lat)
    qs = Restaurant.objects.filter(
        is_open=True,
        lat__range=(lat - d_lat, lat + d_lat),
        lon__range=(lon - d_lon, lon + d_lon),
    )
    if category:
        qs = qs.filter(category_main=category)
    elif not include_bars:
        qs = qs.exclude(category_main=BAR)  # 점심 추천이라 술집은 기본 제외 (카테고리로 직접 고르면 표시)
    if badge:
        qs = qs.filter(badge_q(badge))
    if tag:
        # 리뷰 집계(Count)와 겹치지 않도록 JOIN 대신 서브쿼리로 거르기
        qs = qs.filter(pk__in=ReviewTag.objects.filter(tag=tag).values("review__restaurant_id"))
    qs = with_review_stats(qs)
    if high_rated:
        qs = qs.filter(review_count__gte=1, rating_avg__gte=MIN_RATING)

    # 2) 남은 것만 정확한 거리 계산 + 베이지안 점수
    mean = global_mean()
    results = []
    for r in qs:
        dist = distance_m(lat, lon, r.lat, r.lon)
        if dist <= max_distance:
            r.distance = round(dist)
            r.walk_min = walk_minutes(dist)
            r.score = bayesian_score(r.rating_sum or 0, r.review_count, mean)
            results.append(r)
    return results


def attach_top_tags(restaurants, limit=2):
    """식당마다 가장 많이 받은 키워드를 붙이기 (리뷰 있는 식당만, 쿼리 1번)"""
    reviewed = [r.pk for r in restaurants if r.review_count]
    counts = {}
    if reviewed:
        rows = (
            ReviewTag.objects.filter(review__restaurant_id__in=reviewed)
            .values("review__restaurant_id", "tag")
            .annotate(n=Count("id"))
        )
        for row in rows:
            counts.setdefault(row["review__restaurant_id"], []).append((row["n"], row["tag"]))
    for r in restaurants:
        top = sorted(counts.get(r.pk, []), key=lambda x: (-x[0], x[1]))[:limit]
        r.top_tags = [(ReviewTag.LABELS[tag], n) for n, tag in top]


def favorite_ids(user):
    """로그인한 사용자가 찜한 식당 id 집합 (목록에서 ♥ 표시용, 쿼리 1번)"""
    if not user.is_authenticated:
        return set()
    return set(user.favorites.values_list("restaurant_id", flat=True))


def restaurant_list(request):
    lat, lon, location_status, user_lat, user_lon = get_location(request.GET)
    lunch_min = int(to_float(request.GET.get("lunch"), 60))
    filters = get_filters(request.GET)
    sort = request.GET.get("sort", "distance")

    one_way_min, max_distance = lunch_range(lunch_min)
    results = find_nearby(lat, lon, max_distance, **filters)

    if sort == "rating":
        # 리뷰 있는 곳 먼저 → 점수 높은 순 → 리뷰 많은 순 → 가까운 순
        # (리뷰 없는 곳은 점수가 전체 평균이라, 평균보다 조금 낮은 진짜 리뷰보다 위로 가는 것을 막음)
        results.sort(key=lambda r: (r.review_count == 0, -r.score, -r.review_count, r.distance))
    else:
        sort = "distance"
        results.sort(key=lambda r: r.distance)
    attach_top_tags(results)

    categories = (
        Restaurant.objects.filter(is_open=True)
        .values_list("category_main", flat=True)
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
        "selected_category": filters["category"],
        "include_bars": filters["include_bars"],
        "high_rated": filters["high_rated"],
        "selected_badge": filters["badge"],
        "selected_tag": filters["tag"],
        "badge_choices": BADGE_CHOICES,
        "tag_choices": ReviewTag.CHOICES,
        "min_rating": MIN_RATING,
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
        "favorite_ids": favorite_ids(request.user),
    }
    return render(request, "restaurants/list.html", context)


def restaurant_detail(request, pk, form=None):
    restaurant = get_object_or_404(with_review_stats(Restaurant.objects.all()), pk=pk)
    if restaurant.duplicate_of_id:
        # 중복으로 숨긴 식당이면 대표 식당 페이지로 (예전 링크·찜 대비)
        return redirect(detail_url(restaurant.duplicate_of_id, request.GET.urlencode()))
    reviews = restaurant.reviews.select_related("user").prefetch_related("tags")
    score = bayesian_score(restaurant.rating_sum or 0, restaurant.review_count, global_mean())

    # 목록에서 넘어온 위치가 있으면 도보 시간 표시
    lat, lon, location_status, _, _ = get_location(request.GET)
    dist = distance_m(lat, lon, restaurant.lat, restaurant.lon)

    my_review = None
    is_favorite = False
    if request.user.is_authenticated:
        my_review = reviews.filter(user=request.user).first()
        is_favorite = Favorite.objects.filter(user=request.user, restaurant=restaurant).exists()
        if form is None:
            form = ReviewForm(instance=my_review)

    tag_counts = [
        (ReviewTag.LABELS[row["tag"]], row["n"])
        for row in ReviewTag.objects.filter(review__restaurant=restaurant)
        .values("tag").annotate(n=Count("id")).order_by("-n", "tag")
    ]

    context = {
        "restaurant": restaurant,
        "tag_counts": tag_counts,
        "reviews": reviews,
        "score": score,
        "my_review": my_review,
        "is_favorite": is_favorite,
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
        form.save_tags(review)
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


def safe_next(request, fallback):
    """돌아갈 주소(next)가 우리 사이트 안의 주소일 때만 사용 (다른 사이트로 보내는 공격 방지)"""
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return next_url
    return fallback


@login_required
@require_POST
def favorite_toggle(request, pk):
    """찜하기 ↔ 찜 해제"""
    restaurant = get_object_or_404(Restaurant, pk=pk)
    favorite, created = Favorite.objects.get_or_create(user=request.user, restaurant=restaurant)
    if created:
        messages.success(request, f"'{restaurant.name}'을(를) 찜했어요.")
    else:
        favorite.delete()
        messages.success(request, f"'{restaurant.name}' 찜을 해제했어요.")
    return redirect(safe_next(request, reverse("restaurants:detail", args=[pk])))


@login_required
def favorite_list(request):
    """내가 찜한 식당 (최근에 찜한 순)"""
    favorites = (
        request.user.favorites.select_related("restaurant")
        .order_by("-created_at")
    )
    stats = {
        r.pk: r
        for r in with_review_stats(Restaurant.objects.filter(favorited_by__user=request.user))
    }
    items = [(f, stats[f.restaurant_id]) for f in favorites]
    return render(request, "restaurants/favorites.html", {"items": items})


def random_pick(request):
    """
    오늘 뭐 먹지? - 지금 검색 조건 안에서 한 곳을 무작위로 골라 상세 페이지로 이동
    로그인 사용자: 내가 별점 1~2점을 준 곳은 제외, '찜한 곳 중에서만' 선택 가능
    """
    lat, lon, _, _, _ = get_location(request.GET)
    lunch_min = int(to_float(request.GET.get("lunch"), 60))
    only_favorites = request.GET.get("only_favorites") == "1"

    _, max_distance = lunch_range(lunch_min)
    candidates = find_nearby(lat, lon, max_distance, **get_filters(request.GET))

    if request.user.is_authenticated:
        disliked = set(
            Review.objects.filter(user=request.user, rating__lte=2).values_list("restaurant_id", flat=True)
        )
        candidates = [r for r in candidates if r.pk not in disliked]
        if only_favorites:
            liked = favorite_ids(request.user)
            candidates = [r for r in candidates if r.pk in liked]

    # 랜덤 추천 옵션은 목록 화면의 검색 조건에 섞이지 않게 빼고 넘김
    params = request.GET.copy()
    params.pop("only_favorites", None)
    query = params.urlencode()

    if not candidates:
        messages.error(request, "조건에 맞는 식당이 없어요. 점심시간·카테고리·★필터를 바꿔 보세요.")
        url = reverse("restaurants:list")
        return redirect(f"{url}?{query}" if query else url)

    pick = random.choice(candidates)
    messages.success(request, f"🎲 오늘의 추천은 '{pick.name}'! (후보 {len(candidates)}곳 중에서 골랐어요)")
    return redirect(detail_url(pick.pk, query))
