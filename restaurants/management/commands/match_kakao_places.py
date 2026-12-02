"""
공공데이터 식당 ↔ 카카오맵 장소 연결 (장소 ID와 카카오맵 링크만 저장)

사용법:
    python manage.py match_kakao_places            # 아직 확인 안 한 식당만
    python manage.py match_kakao_places --limit 50 # 50곳만 (테스트용)
    python manage.py match_kakao_places --recheck  # 전부 다시

카카오 운영정책상 로컬 API 검색 결과는 서버에 영구 저장할 수 없고,
장소 ID와 URL만 저장하는 것은 허용됨. 그래서 검색 결과 중 ID·URL만 저장한다.
"""
import os
import statistics
import time

import requests
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from restaurants.matching import is_same_name
from restaurants.models import Restaurant
from restaurants.progress import Progress

API_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
SEARCH_RADIUS_M = 200   # 우리 좌표 주변 이 반경 안에서 검색
MAX_MATCH_M = 150       # 이보다 멀면 같은 가게로 보지 않음
SLEEP_SEC = 0.1


class Command(BaseCommand):
    help = "공공데이터 식당에 카카오맵 장소 ID·링크를 연결합니다."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=0, help="이번에 확인할 최대 식당 수 (0 = 전부)")
        parser.add_argument("--recheck", action="store_true", help="이미 확인한 식당도 다시 확인")

    def handle(self, *args, **options):
        key = os.getenv("KAKAO_REST_API_KEY")
        if not key:
            raise CommandError(".env에 KAKAO_REST_API_KEY가 없어요.")
        session = requests.Session()
        session.headers["Authorization"] = f"KakaoAK {key}"

        qs = Restaurant.objects.filter(is_open=True).order_by("id")
        if not options["recheck"]:
            qs = qs.filter(kakao_checked_at__isnull=True)
        if options["limit"]:
            qs = qs[: options["limit"]]
        targets = list(qs)
        self.stdout.write(f"확인할 식당 {len(targets)}곳")

        matched, distances = 0, []
        self.bar = Progress("카카오맵 연결", total=len(targets), stream=self.stdout._out)
        for i, r in enumerate(targets, 1):
            doc = self.search(session, r)
            r.kakao_checked_at = timezone.now()
            if doc:
                r.kakao_place_id = doc["id"]
                r.place_url = doc.get("place_url", "")
                matched += 1
                distances.append(int(doc.get("distance") or 0))
            else:
                r.kakao_place_id = ""
                r.place_url = ""
            r.save(update_fields=["kakao_place_id", "place_url", "kakao_checked_at", "updated_at"])
            self.bar.update(i, extra=f"연결 {matched}곳")
        self.bar.finish()

        self.stdout.write(self.style.SUCCESS(f"완료: {len(targets)}곳 중 {matched}곳 카카오맵 연결"))
        if distances:
            # 좌표 변환이 잘 됐다면 우리 좌표와 카카오 좌표 차이가 보통 수십 m 이내
            self.stdout.write(f"우리 좌표 ↔ 카카오 좌표 거리: 중앙값 {statistics.median(distances):.0f}m")

    def search(self, session, r):
        params = {"query": r.name, "x": r.lon, "y": r.lat, "radius": SEARCH_RADIUS_M, "sort": "distance", "size": 5}
        for attempt in range(3):
            time.sleep(SLEEP_SEC)
            res = session.get(API_URL, params=params, timeout=10)
            if res.status_code == 200:
                break
            if res.status_code in (401, 403):
                raise CommandError(f"카카오 인증 오류({res.status_code}): 키 또는 카카오맵 사용 설정을 확인하세요.")
            time.sleep(2 ** attempt)
        else:
            self.bar.log(f"  ⚠ '{r.name}' 검색 실패({res.status_code}), 건너뜀")
            return None

        # 응답에서 필요한 값(이름 비교·거리)만 잠깐 쓰고, 저장은 ID·URL만
        for doc in res.json().get("documents", []):
            if int(doc.get("distance") or 0) <= MAX_MATCH_M and is_same_name(r.name, doc.get("place_name")):
                return doc
        return None
