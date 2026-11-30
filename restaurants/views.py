from django.conf import settings
from django.shortcuts import render
from .geo import distance_m, meters_to_degrees
from .models import Restaurant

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


def restaurant_list(request):
    lat = to_float(request.GET.get("lat"), None)
    lon = to_float(request.GET.get("lon"), None)

    # 위치 상태: default(기본 위치) / mine(내 위치) / outside(서비스 지역 밖)
    if lat is None or lon is None:
        location_status = "default"
        lat, lon = DEFAULT_LAT, DEFAULT_LON
    elif distance_m(DEFAULT_LAT, DEFAULT_LON, lat, lon) > SERVICE_RADIUS_M:
        location_status = "outside"
        user_lat, user_lon = lat, lon  # 검색 조건을 바꿔도 다시 위치를 묻지 않도록 보관
        lat, lon = DEFAULT_LAT, DEFAULT_LON
    else:
        location_status = "mine"

    if location_status != "outside":
        user_lat, user_lon = lat, lon

    lunch_min = int(to_float(request.GET.get("lunch"), 60))
    category = request.GET.get("category", "")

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

    # 3) 남은 것만 정확한 거리 계산 후 가까운 순 정렬
    results = []
    for r in qs:
        dist = distance_m(lat, lon, r.lat, r.lon)
        if dist <= max_distance:
            r.distance = round(dist)
            r.walk_min = max(round(dist * DETOUR / WALK_M_PER_MIN), 1)
            results.append(r)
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
                "url": r.place_url,
            }
            for r in results
        ],
    }
    
    context = {
        "restaurants": results,
        "categories": categories,
        "selected_category": category,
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
    }
    return render(request, "restaurants/list.html", context)