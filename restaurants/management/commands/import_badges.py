"""
인증 배지 가져오기: 🏅 모범음식점, 🏛️ 백년가게

사용법:
    python manage.py import_badges

- 모범음식점: 공공데이터포털 「행정안전부_모범음식점정보 조회서비스」 (서대문구·마포구)
  영업 중이고 지정이 취소되지 않은 곳만
- 백년가게: 공공데이터포털 「소상공인시장진흥공단_전국 백년가게 지정리스트 현황 정보」 (최신판)
- 우리 식당과 연결: 관리번호/인허가번호가 같으면 바로 연결, 아니면 이름 + 주소로 연결
  (같은 이름이 여러 곳이라 애매하면 연결하지 않음)
- 다시 실행하면 지정이 취소·삭제된 곳은 배지가 빠짐
※ 🕰️ 노포 배지는 인허가일자로 계산하므로 이 명령이 필요 없음
※ 두 API 모두 공공데이터포털에서 각각 '활용신청'을 해야 함 (같은 인증키 사용)
"""
import requests
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from restaurants.matching import district, find_match, is_same_name
from restaurants.models import Restaurant
from restaurants.public_data import district_code, fetch_all, fetch_odcloud, service_key, use_output

EXCELLENT_URL = "https://apis.data.go.kr/1741000/excellent_restaurant_info/info"
# 백년가게 2026.08.20 기준 데이터 (매년 새 버전이 나오면 주소의 uddi 부분만 바꾸면 됨)
CENTENNIAL_URL = "https://api.odcloud.kr/api/15132695/v1/uddi:706576c0-3d19-4e32-96be-d446b2b76bab"
DISTRICTS = ["서울특별시 서대문구", "서울특별시 마포구"]


def is_valid_excellent(row):
    """영업 중이고 지정이 취소되지 않은 모범음식점인지"""
    if (row.get("DSGN_RTRCN_YMD") or "").strip():
        return False
    status_code = (row.get("SALS_STTS_CD") or "").strip()
    status_name = row.get("SALS_STTS_NM") or ""
    return status_code in ("", "01") and "폐업" not in status_name


class Command(BaseCommand):
    help = "모범음식점·백년가게 배지를 가져와 우리 식당에 표시합니다."

    def handle(self, *args, **options):
        use_output(self.stdout._out)  # 진행 바를 이 명령의 출력으로
        service_key()
        session = requests.Session()
        restaurants = list(Restaurant.objects.filter(is_open=True))
        if not restaurants:
            raise CommandError("식당 데이터가 없어요. 먼저 python manage.py import_restaurants 를 실행해 주세요.")
        by_license = {r.license_no: r for r in restaurants}
        gus = {district(d) for d in DISTRICTS}

        # 1) 모범음식점
        rows = []
        for d in DISTRICTS:
            code = district_code(session, d)
            got, _ = fetch_all(session, EXCELLENT_URL, {"cond[OPN_ATMY_GRP_CD::EQ]": code}, f"모범음식점 {d}")
            rows.extend(got)
        valid = [r for r in rows if is_valid_excellent(r)]
        excellent_ids = set()
        for row in valid:
            r = (by_license.get((row.get("LCPMT_NO") or "").strip())
                 or by_license.get((row.get("MNG_NO") or "").strip())
                 or find_match(row.get("BSNSSP_NM"),
                               row.get("ROAD_NM_ADDR") or row.get("LCTN_ADDR"), restaurants))
            if r:
                excellent_ids.add(r.pk)
        self.stdout.write(f"모범음식점: 두 구 {len(rows)}곳 중 유효 {len(valid)}곳 → 우리 식당 {len(excellent_ids)}곳 연결")

        # 2) 백년가게 (전국 데이터에서 서대문구·마포구만)
        all_rows = fetch_odcloud(session, CENTENNIAL_URL, "백년가게")
        local = [r for r in all_rows if "서울" in (r.get("업체주소") or "") and district(r.get("업체주소")) in gus]
        centennial_ids = set()
        all_open = list(Restaurant.objects.filter(is_open=True))
        for row in local:
            name, address = row.get("업체명"), row.get("업체주소")
            r = find_match(name, address, restaurants)
            if r:
                centennial_ids.add(r.pk)
                continue
            # 왜 연결이 안 됐는지 알려주기 (음식점이 아니거나, 반경 밖이거나, 이름이 다르거나)
            similar = [x for x in all_open if is_same_name(name, x.name)]
            reason = (f"이름 같은 식당은 있지만 주소가 달라요: {similar[0].road_address}" if similar
                      else "우리 식당 목록(신촌역 1km 일반음식점)에 같은 이름이 없어요")
            self.stdout.write(f"    · 연결 안 됨: {name} ({address}) → {reason}")
        self.stdout.write(f"백년가게: 전국 {len(all_rows)}곳 중 두 구 {len(local)}곳 → 우리 식당 {len(centennial_ids)}곳 연결")

        # 3) 한 번에 반영 (중간에 실패하면 이전 상태 유지)
        with transaction.atomic():
            Restaurant.objects.update(is_excellent=False, is_centennial=False)
            Restaurant.objects.filter(pk__in=excellent_ids).update(is_excellent=True)
            Restaurant.objects.filter(pk__in=centennial_ids).update(is_centennial=True)

        self.stdout.write(self.style.SUCCESS(
            f"배지 반영 완료: 🏅 모범음식점 {len(excellent_ids)}곳, 🏛️ 백년가게 {len(centennial_ids)}곳"
        ))
