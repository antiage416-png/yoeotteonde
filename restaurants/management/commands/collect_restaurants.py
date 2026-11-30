"""
신촌 주변 음식점을 카카오 로컬 API로 수집해서 DB에 저장하는 명령

사용법:
    python manage.py collect_restaurants
    python manage.py collect_restaurants --radius 1500
"""
import math
import os
import time

import requests
from django.core.management.base import BaseCommand, CommandError
from dotenv import load_dotenv

from restaurants.models import Restaurant

API_URL = "https://dapi.kakao.com/v2/local/search/category.json"
PAGE_SIZE = 15        # 한 페이지 최대 개수
MAX_PAGE = 3          # 최대 3페이지
MAX_RESULTS = 45      # 한 구역에서 가져올 수 있는 최대 개수 (15 x 3)
MIN_CELL_M = 20       # 구역을 이보다 작게는 나누지 않음
SLEEP_SEC = 0.1       # 요청 사이 쉬는 시간 (서버 부담 줄이기)

# 신촌역(2호선)
SINCHON_LAT = 37.555134
SINCHON_LON = 126.936893


def meters_to_degrees(meters, lat):
    """미터를 위도/경도 각도로 바꾸기 (위도에 따라 경도 1도의 길이가 달라짐)"""
    d_lat = meters / 111_320
    d_lon = meters / (111_320 * math.cos(math.radians(lat)))
    return d_lat, d_lon


def distance_m(lat1, lon1, lat2, lon2):
    """두 좌표 사이 거리(m) - 하버사인 공식"""
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def parse_category(category_name):
    """'음식점 > 한식 > 찌개,전골' -> ('한식', '찌개,전골')"""
    parts = [p.strip() for p in category_name.split(">")]
    if parts and parts[0] == "음식점":
        parts = parts[1:]
    if not parts:
        return "기타", ""
    return parts[0], " > ".join(parts[1:])


class Command(BaseCommand):
    help = "카카오 로컬 API로 지정한 지역의 음식점을 수집해 DB에 저장합니다."

    def add_arguments(self, parser):
        parser.add_argument("--lat", type=float, default=SINCHON_LAT, help="중심 위도 (기본: 신촌역)")
        parser.add_argument("--lon", type=float, default=SINCHON_LON, help="중심 경도 (기본: 신촌역)")
        parser.add_argument("--radius", type=int, default=1000, help="수집 반경(m), 기본 1000")

    def handle(self, *args, **options):
        load_dotenv()
        key = os.getenv("KAKAO_REST_API_KEY")
        if not key:
            raise CommandError(".env에 KAKAO_REST_API_KEY가 없어요.")

        self.session = requests.Session()
        self.session.headers["Authorization"] = f"KakaoAK {key}"
        self.request_count = 0

        center_lat, center_lon = options["lat"], options["lon"]
        radius = options["radius"]

        # 원을 감싸는 정사각형을 첫 구역으로 잡기
        d_lat, d_lon = meters_to_degrees(radius, center_lat)
        first_rect = (center_lon - d_lon, center_lat - d_lat, center_lon + d_lon, center_lat + d_lat)

        self.stdout.write(f"수집 시작: 중심({center_lat}, {center_lon}), 반경 {radius}m")
        places = {}  # kakao_id -> 장소 정보 (같은 ID는 한 번만 저장됨)
        self.collect_rect(first_rect, places, depth=0)

        # 정사각형 모서리 부분은 원 밖이므로 반경 안쪽만 남기기
        inside = {
            pid: p for pid, p in places.items()
            if distance_m(center_lat, center_lon, float(p["y"]), float(p["x"])) <= radius
        }
        self.stdout.write(f"API 요청 {self.request_count}회, 찾은 음식점 {len(places)}개, 반경 안 {len(inside)}개")

        created, updated = self.save_places(inside.values())
        self.stdout.write(self.style.SUCCESS(f"저장 완료: 새로 추가 {created}개, 갱신 {updated}개"))

    def collect_rect(self, rect, places, depth):
        """한 구역을 조회하고, 45개가 넘으면 4등분해서 다시 조회"""
        first = self.request(rect, page=1)
        total = first["meta"]["total_count"]

        x1, y1, x2, y2 = rect
        cell_m = (y2 - y1) * 111_320  # 구역 한 변의 길이(m)

        if total > MAX_RESULTS and cell_m / 2 >= MIN_CELL_M:
            mid_x, mid_y = (x1 + x2) / 2, (y1 + y2) / 2
            for sub in (
                (x1, y1, mid_x, mid_y), (mid_x, y1, x2, mid_y),
                (x1, mid_y, mid_x, y2), (mid_x, mid_y, x2, y2),
            ):
                self.collect_rect(sub, places, depth + 1)
            return

        if total > MAX_RESULTS:
            self.stdout.write(self.style.WARNING(
                f"  더 나눌 수 없는 구역에 {total}개가 있어 {MAX_RESULTS}개만 가져옵니다."
            ))

        # 1페이지 저장 후, 마지막 페이지가 나올 때까지 계속
        data, page = first, 1
        while True:
            for doc in data["documents"]:
                places[doc["id"]] = doc
            if data["meta"]["is_end"] or page >= MAX_PAGE:
                break
            page += 1
            data = self.request(rect, page=page)

    def request(self, rect, page):
        """API 한 번 호출 (일시적인 오류는 최대 3번 재시도)"""
        params = {
            "category_group_code": "FD6",
            "rect": ",".join(f"{v:.7f}" for v in rect),
            "page": page,
            "size": PAGE_SIZE,
        }
        for attempt in range(3):
            time.sleep(SLEEP_SEC)
            self.request_count += 1
            res = self.session.get(API_URL, params=params, timeout=10)
            if res.status_code == 200:
                return res.json()
            if res.status_code in (401, 403):
                raise CommandError(f"인증 오류({res.status_code}): 키 또는 카카오맵 사용 설정을 확인하세요.\n{res.text}")
            self.stdout.write(self.style.WARNING(f"  요청 실패({res.status_code}), {attempt + 1}번째 재시도"))
            time.sleep(2 ** attempt)
        raise CommandError(f"요청이 계속 실패했어요: {res.status_code} {res.text}")

    def save_places(self, places):
        """kakao_id 기준으로 있으면 갱신, 없으면 추가 (여러 번 실행해도 중복 없음)"""
        created = updated = 0
        for p in places:
            main, detail = parse_category(p["category_name"])
            _, is_new = Restaurant.objects.update_or_create(
                kakao_id=p["id"],
                defaults={
                    "name": p["place_name"],
                    "category_main": main,
                    "category_detail": detail,
                    "address": p.get("address_name", ""),
                    "road_address": p.get("road_address_name", ""),
                    "phone": p.get("phone", ""),
                    "lon": float(p["x"]),
                    "lat": float(p["y"]),
                    "place_url": p.get("place_url", ""),
                },
            )
            if is_new:
                created += 1
            else:
                updated += 1
        return created, updated