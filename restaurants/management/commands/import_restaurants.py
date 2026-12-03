"""
공공데이터포털 「행정안전부_식품_일반음식점 조회서비스」로 신촌 주변 영업 중인 음식점을 가져와 저장

사용법:
    python manage.py import_restaurants
    python manage.py import_restaurants --radius 1500

- 서대문구·마포구(신촌은 두 구에 걸쳐 있음)의 영업 중인 일반음식점을 모두 받은 뒤
  신촌역 반경 안의 식당만 저장
- 공공데이터 좌표(EPSG:5174, 보정계수 없는 Bessel 중부원점 TM) → 위도·경도(WGS84)로 변환
- 관리번호 기준으로 있으면 갱신, 없으면 추가 (여러 번 실행해도 중복 없음)
- 이번 수집에서 빠진 식당(폐업 등)은 is_open=False 로 표시해 목록에서 제외
"""
import re
from datetime import datetime

import requests
from django.core.management.base import BaseCommand, CommandError
from pyproj import Transformer

from restaurants.categories import to_category
from restaurants.dedupe import merge_duplicates
from restaurants.geo import distance_m
from restaurants.models import Restaurant
from restaurants.public_data import ServerBusyError, district_code, fetch_all, service_key, use_output

API_URL = "https://apis.data.go.kr/1741000/general_restaurants/info"
OPEN_STATUS_CODE = "01"    # 영업상태코드: 01 = 영업/정상
DEFAULT_DISTRICTS = ["서울특별시 서대문구", "서울특별시 마포구"]

# 신촌역(2호선)
SINCHON_LAT = 37.555134
SINCHON_LON = 126.936893

# EPSG:5174 → EPSG:4326(위도·경도). always_xy=True: (x=경도, y=위도) 순서로 통일
TO_WGS84 = Transformer.from_crs("EPSG:5174", "EPSG:4326", always_xy=True)


def to_lat_lon(x, y):
    """공공데이터 좌표 → (위도, 경도). 좌표가 없거나 이상하면 None"""
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        return None
    if x == 0 or y == 0:
        return None
    lon, lat = TO_WGS84.transform(x, y)
    return lat, lon


def to_date(value):
    """
    날짜 문자열 → date. 형식이 데이터마다 달라서 숫자만 뽑아 앞 8자리(YYYYMMDD)로 읽는다.
    예: '20050312', '2005-03-12', '2005.03.12', '20050312000000' → 2005-03-12
    """
    digits = re.sub(r"\D", "", str(value or ""))[:8]
    try:
        return datetime.strptime(digits, "%Y%m%d").date()
    except ValueError:
        return None


class Command(BaseCommand):
    help = "공공데이터포털 일반음식점 인허가 데이터로 신촌 주변 식당을 가져옵니다."

    def add_arguments(self, parser):
        parser.add_argument("--lat", type=float, default=SINCHON_LAT, help="중심 위도 (기본: 신촌역)")
        parser.add_argument("--lon", type=float, default=SINCHON_LON, help="중심 경도 (기본: 신촌역)")
        parser.add_argument("--radius", type=int, default=1000, help="저장할 반경(m), 기본 1000")
        parser.add_argument(
            "--district", action="append", dest="districts",
            help="도로명주소로 거를 지역 (여러 번 지정 가능). 기본: 서대문구, 마포구",
        )

    def handle(self, *args, **options):
        use_output(self.stdout._out)  # 진행 바를 이 명령의 출력으로
        service_key()  # 키가 없으면 여기서 바로 안내

        center_lat, center_lon, radius = options["lat"], options["lon"], options["radius"]
        districts = options["districts"] or DEFAULT_DISTRICTS
        self.session = requests.Session()
        self.request_count = 0

        rows = []
        for district in districts:
            got = self.fetch_district(district)
            self.stdout.write(f"  → {district}: 영업 중 {len(got):,}곳")
            rows.extend(got)

        # 반경 안의 식당만 남기기
        inside, no_coord = [], 0
        for row in rows:
            coord = to_lat_lon(row.get("CRD_INFO_X"), row.get("CRD_INFO_Y"))
            if coord is None:
                no_coord += 1
                continue
            lat, lon = coord
            if distance_m(center_lat, center_lon, lat, lon) <= radius:
                inside.append((row, lat, lon))

        self.stdout.write(
            f"API 요청 {self.request_count}회, 받은 식당 {len(rows)}곳 "
            f"(좌표 없음 {no_coord}곳), 반경 {radius}m 안 {len(inside)}곳"
        )
        if not inside:
            raise CommandError("저장할 식당이 없어요. 인증키나 지역 이름을 확인해 주세요.")

        created, updated, closed = self.save(inside, center_lat, center_lon, radius)
        self.stdout.write(self.style.SUCCESS(
            f"저장 완료: 새로 추가 {created}곳, 갱신 {updated}곳, 영업 종료 처리 {closed}곳"
        ))
        groups, hidden = merge_duplicates()
        self.stdout.write(f"중복 정리: {groups}묶음, 숨긴 식당 {hidden}곳")
        # 인허가일자(노포 배지에 사용)가 제대로 읽혔는지 확인
        dated = sum(1 for row, _, _ in inside if to_date(row.get("LCPMT_YMD")))
        self.stdout.write(f"인허가일자 읽힘: {dated}/{len(inside)}곳")
        if inside and not dated:
            sample = inside[0][0]
            date_fields = {k: v for k, v in sample.items() if "YMD" in k or "DATE" in k.upper()}
            self.stdout.write(self.style.WARNING(f"  인허가일자를 읽지 못했어요. 날짜 관련 원본 값: {date_fields}"))
        self.stdout.write("다음 단계: python manage.py match_kakao_places (카카오맵 링크 연결)")

    def fetch_district(self, district):
        """한 지역(구)의 영업 중인 일반음식점을 모든 페이지에 걸쳐 가져오기"""
        code = district_code(self.session, district)
        self.request_count += 1
        try:
            rows, count = fetch_all(self.session, API_URL, {
                "cond[OPN_ATMY_GRP_CD::EQ]": code,
                "cond[SALS_STTS_CD::EQ]": OPEN_STATUS_CODE,
            }, f"일반음식점 {district}")
        except ServerBusyError:
            # 영업상태 조건까지 걸면 서버가 못 버틸 때: 구 코드로만 받고 영업 중인 곳은 직접 거르기
            self.stdout.write(self.style.WARNING("  영업상태 조건 없이 받아서 직접 거를게요 (시간이 좀 더 걸려요)"))
            rows, count = fetch_all(self.session, API_URL, {"cond[OPN_ATMY_GRP_CD::EQ]": code},
                                    f"일반음식점 {district}")
            rows = [r for r in rows if (r.get("SALS_STTS_CD") or "").strip() == OPEN_STATUS_CODE]
        self.request_count += count
        return rows

    def save(self, inside, center_lat, center_lon, radius):
        created = updated = 0
        seen = set()
        for row, lat, lon in inside:
            license_no = (row.get("MNG_NO") or "").strip()
            name = (row.get("BPLC_NM") or "").strip()
            if not license_no or not name:
                continue
            seen.add(license_no)
            main, detail = to_category(row.get("BZSTAT_SE_NM"))
            _, is_new = Restaurant.objects.update_or_create(
                license_no=license_no,
                defaults={
                    "name": name,
                    "category_main": main,
                    "category_detail": detail,
                    "address": (row.get("LOTNO_ADDR") or "").strip(),
                    "road_address": (row.get("ROAD_NM_ADDR") or "").strip(),
                    "phone": (row.get("TELNO") or "").strip(),
                    "lat": lat,
                    "lon": lon,
                    "licensed_on": to_date(row.get("LCPMT_YMD")),
                    "is_open": True,
                    "duplicate_of": None,  # 중복 여부는 저장 후 다시 판단
                },
            )
            if is_new:
                created += 1
            else:
                updated += 1

        # 이번에 안 나온 식당(폐업 등)은 영업 종료로 표시 (리뷰·찜은 남겨 둠)
        closed = 0
        for r in Restaurant.objects.filter(is_open=True).exclude(license_no__in=seen):
            if distance_m(center_lat, center_lon, r.lat, r.lon) <= radius:
                r.is_open = False
                r.save(update_fields=["is_open", "updated_at"])
                closed += 1
        return created, updated, closed
