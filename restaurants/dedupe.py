"""
같은 가게 중복 정리

공공데이터에는 한 가게가 인허가 2건으로 들어 있는 경우가 있다.
(업종을 바꾸며 새로 허가를 받았는데 예전 허가가 아직 '영업'으로 남아 있는 등)
→ 이름이 같고 거의 같은 위치(DUPLICATE_RADIUS_M 이내)면 하나로 합친다.

대표 식당 고르는 기준:
  1) 분류가 '기타'가 아닌 쪽 (더 구체적인 정보)
  2) 인허가일이 더 최근인 쪽 (지금 영업 형태일 가능성이 높음)
  3) 카카오맵이 연결된 쪽
대표 식당의 인허가일은 묶인 것 중 가장 이른 날짜로 ('○○년 넘은 자리' 배지 기준)
중복 쪽에 달린 리뷰·찜은 대표 식당으로 옮긴다.
"""
from django.db import transaction

from .geo import distance_m
from .matching import normalize_name
from .models import Favorite, Restaurant, Review

DUPLICATE_RADIUS_M = 30


def _rank(r):
    return (
        r.category_main != "기타",
        r.licensed_on.toordinal() if r.licensed_on else 0,
        bool(r.kakao_place_id),
        -r.pk,
    )


def find_duplicate_groups(restaurants):
    by_name = {}
    for r in restaurants:
        by_name.setdefault(normalize_name(r.name), []).append(r)

    groups = []
    for same_name in by_name.values():
        if len(same_name) < 2:
            continue
        used = set()
        for i, a in enumerate(same_name):
            if i in used:
                continue
            group = [a]
            for j in range(i + 1, len(same_name)):
                b = same_name[j]
                if j not in used and distance_m(a.lat, a.lon, b.lat, b.lon) <= DUPLICATE_RADIUS_M:
                    group.append(b)
                    used.add(j)
            if len(group) > 1:
                groups.append(group)
    return groups


@transaction.atomic
def merge_duplicates():
    """영업 중인 식당의 중복을 정리하고 (묶음 수, 숨긴 식당 수)를 돌려줌"""
    groups = find_duplicate_groups(list(Restaurant.objects.filter(is_open=True)))
    hidden = 0
    for group in groups:
        keep = max(group, key=_rank)
        dates = [r.licensed_on for r in group if r.licensed_on]
        if dates and keep.licensed_on != min(dates):
            keep.licensed_on = min(dates)
            keep.save(update_fields=["licensed_on", "updated_at"])

        for dup in group:
            if dup.pk == keep.pk:
                continue
            # 리뷰·찜 옮기기 (같은 사람이 양쪽에 남긴 경우엔 대표 식당 것을 유지)
            for review in Review.objects.filter(restaurant=dup):
                if not Review.objects.filter(restaurant=keep, user=review.user_id).exists():
                    review.restaurant = keep
                    review.save(update_fields=["restaurant"])
            for fav in Favorite.objects.filter(restaurant=dup):
                if not Favorite.objects.filter(restaurant=keep, user=fav.user_id).exists():
                    fav.restaurant = keep
                    fav.save(update_fields=["restaurant"])
            dup.is_open = False
            dup.duplicate_of = keep
            dup.save(update_fields=["is_open", "duplicate_of", "updated_at"])
            hidden += 1
    return len(groups), hidden
