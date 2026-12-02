"""수집 명령 테스트: 실제 API 대신 가짜 응답으로 동작 확인"""
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase
from pyproj import Transformer

from restaurants.categories import to_category
from restaurants.matching import is_same_name as is_same_place
from restaurants.models import Restaurant

TO_5174 = Transformer.from_crs("EPSG:4326", "EPSG:5174", always_xy=True)
SINCHON = (37.555134, 126.936893)


def public_row(no, name, d_lat=0.0, business_type="한식", x=None, y=None):
    """공공데이터 한 줄 (좌표는 신촌역 근처를 EPSG:5174로 변환한 값)"""
    if x is None:
        x, y = TO_5174.transform(SINCHON[1], SINCHON[0] + d_lat)
    return {
        "MNG_NO": no, "BPLC_NM": name, "BZSTAT_SE_NM": business_type,
        "ROAD_NM_ADDR": "서울특별시 서대문구 연세로 1", "LOTNO_ADDR": "서울특별시 서대문구 창천동 1",
        "TELNO": "02-000-0000", "LCPMT_YMD": "20200102",
        "CRD_INFO_X": str(x), "CRD_INFO_Y": str(y),
    }


class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status_code, self.text = data, status, str(data)

    def json(self):
        if isinstance(self._data, str):
            raise ValueError("not json")
        return self._data


CODES = {"서울특별시 서대문구": "3120000", "서울특별시 마포구": "3130000"}


def code_lookup_response(params):
    """주소 LIKE로 1건 조회 → 그 구의 자치단체코드가 담긴 응답"""
    code = CODES.get(params["cond[ROAD_NM_ADDR::LIKE]"])
    items = [{"OPN_ATMY_GRP_CD": code}] if code else []
    return FakeResponse({"response": {"header": {"resultCode": "00"},
                                      "body": {"items": {"item": items}, "totalCount": len(items)}}})


def fake_public_api(rows_by_district):
    """구별 rows를 자치단체코드로 조회하면 페이지 단위(100개)로 돌려주는 가짜 공공데이터 API"""
    by_code = {CODES[d]: rows for d, rows in rows_by_district.items()}

    def get(url, params=None, timeout=None):
        if "cond[ROAD_NM_ADDR::LIKE]" in params:
            return code_lookup_response(params)
        assert "cond[ROAD_NM_ADDR::LIKE]" not in params  # 대량 조회는 반드시 코드로
        rows = by_code.get(params["cond[OPN_ATMY_GRP_CD::EQ]"], [])
        page, size = int(params["pageNo"]), int(params["numOfRows"])
        chunk = rows[(page - 1) * size: page * size]
        return FakeResponse({"response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE"},
            "body": {"items": {"item": chunk}, "totalCount": len(rows), "pageNo": page, "numOfRows": size},
        }})
    return get


class ImportRestaurantsTest(TestCase):
    def run_import(self, rows_by_district):
        out = StringIO()
        with mock.patch.dict("os.environ", {"DATA_GO_KR_API_KEY": "test"}), \
                mock.patch("requests.Session.get", side_effect=fake_public_api(rows_by_district)), \
                mock.patch("time.sleep"):
            call_command("import_restaurants", stdout=out)
        return out.getvalue()

    def test_import_converts_coordinates_and_filters_radius(self):
        rows = [public_row(f"A{i}", f"식당{i}", d_lat=0.0001 * i) for i in range(150)]  # 2페이지 분량
        rows.append(public_row("FAR", "먼식당", d_lat=0.05))                          # 약 5.5km
        rows.append(public_row("NOXY", "좌표없음", x="", y=""))
        self.run_import({"서울특별시 서대문구": rows})

        # 0.0001도 ≈ 11m 간격 → 반경 1km 안은 0~89번 90곳 (2페이지째 데이터까지 받아야 맞는 숫자)
        self.assertEqual(Restaurant.objects.count(), 90)
        r0 = Restaurant.objects.get(license_no="A0")
        self.assertAlmostEqual(r0.lat, SINCHON[0], places=5)  # 5174 → WGS84 변환이 원래 좌표로 돌아옴
        self.assertAlmostEqual(r0.lon, SINCHON[1], places=5)
        self.assertFalse(Restaurant.objects.filter(license_no__in=["FAR", "NOXY"]).exists())

    def test_date_formats(self):
        from datetime import date
        from restaurants.management.commands.import_restaurants import to_date
        for value in ("20050312", "2005-03-12", "2005.03.12", "20050312000000", 20050312):
            self.assertEqual(to_date(value), date(2005, 3, 12), value)
        self.assertIsNone(to_date(""))
        self.assertIsNone(to_date(None))

    def test_category_mapping(self):
        self.assertEqual(to_category("중국식"), ("중식", "중국식"))
        self.assertEqual(to_category("호프/통닭"), ("술집", "호프/통닭"))
        self.assertEqual(to_category("처음보는업태"), ("기타", "처음보는업태"))

    def test_reimport_updates_and_marks_closed(self):
        self.run_import({"서울특별시 서대문구": [public_row("A", "가게A"), public_row("B", "가게B")]})
        self.run_import({"서울특별시 서대문구": [public_row("A", "가게A 새이름")]})  # B가 빠짐(폐업)

        self.assertEqual(Restaurant.objects.count(), 2)  # 중복 없이 갱신
        self.assertEqual(Restaurant.objects.get(license_no="A").name, "가게A 새이름")
        self.assertFalse(Restaurant.objects.get(license_no="B").is_open)

    def test_bad_key_message(self):
        with mock.patch.dict("os.environ", {"DATA_GO_KR_API_KEY": "bad"}), \
                mock.patch("requests.Session.get", return_value=FakeResponse("SERVICE_KEY_IS_NOT_REGISTERED_ERROR")), \
                mock.patch("time.sleep"):
            with self.assertRaisesMessage(Exception, "인증키"):
                call_command("import_restaurants", stdout=StringIO())


class GatewayErrorTest(TestCase):
    """인증키 오류가 '0건'으로 조용히 넘어가지 않고 명확한 오류가 되는지"""

    def test_unregistered_key_is_reported(self):
        err = {"OpenAPI_ServiceResponse": {"cmmMsgHeader": {
            "errMsg": "SERVICE_KEY_IS_NOT_REGISTERED_ERROR", "returnReasonCode": "30"}}}
        with mock.patch.dict("os.environ", {"DATA_GO_KR_API_KEY": "test"}), \
                mock.patch("requests.Session.get", return_value=FakeResponse(err, status=403)), \
                mock.patch("time.sleep"):
            with self.assertRaisesMessage(Exception, "SERVICE_KEY_IS_NOT_REGISTERED_ERROR"):
                call_command("import_restaurants", stdout=StringIO())

    def test_encoding_key_is_decoded(self):
        from restaurants.public_data import service_key
        with mock.patch.dict("os.environ", {"DATA_GO_KR_API_KEY": "abc%2Bdef%2Fg%3D%3D"}):
            self.assertEqual(service_key(), "abc+def/g==")  # Encoding 키 → Decoding 키
        with mock.patch.dict("os.environ", {"DATA_GO_KR_API_KEY": "abc+def/g=="}):
            self.assertEqual(service_key(), "abc+def/g==")  # Decoding 키는 그대로


class SlowServerTest(TestCase):
    """서버가 100개짜리 요청에 시간 초과로 답하면 개수를 줄여 이어 받고, 같은 데이터를 빠짐없이 저장"""

    def test_shrinks_page_size_on_timeout(self):
        rows = [public_row(f"A{i}", f"식당{i}", d_lat=0.00005 * i) for i in range(120)]
        normal = fake_public_api({"서울특별시 서대문구": rows})
        timeout = {"OpenAPI_ServiceResponse": {"cmmMsgHeader": {"errMsg": "SERVICETIMEOUT_ERROR"}}}
        sizes = []

        def get(url, params=None, timeout_=None, **kw):
            if "cond[OPN_ATMY_GRP_CD::EQ]" in params:
                sizes.append(int(params["numOfRows"]))
                if int(params["numOfRows"]) > 25:   # 25개 넘게 달라고 하면 시간 초과
                    return FakeResponse(timeout)
            return normal(url, params=params)

        out = StringIO()
        with mock.patch.dict("os.environ", {"DATA_GO_KR_API_KEY": "test"}), \
                mock.patch("requests.Session.get", side_effect=get), mock.patch("time.sleep"), \
                mock.patch("builtins.print"):
            call_command("import_restaurants", "--district", "서울특별시 서대문구", stdout=out)
        self.assertEqual(Restaurant.objects.count(), 120)  # 0.00005도≈5.6m 간격, 모두 1km 안
        self.assertIn(25, sizes)

    def test_status_filter_fallback(self):
        rows = [public_row("OPEN", "영업집"), {**public_row("CLOSED", "폐업집"), "SALS_STTS_CD": "03"}]
        rows[0]["SALS_STTS_CD"] = "01"
        normal = fake_public_api({"서울특별시 서대문구": rows})
        timeout = {"OpenAPI_ServiceResponse": {"cmmMsgHeader": {"errMsg": "SERVICETIMEOUT_ERROR"}}}

        def get(url, params=None, **kw):
            if "cond[SALS_STTS_CD::EQ]" in params:
                return FakeResponse(timeout)        # 영업상태 조건을 걸면 항상 시간 초과
            return normal(url, params=params)

        with mock.patch.dict("os.environ", {"DATA_GO_KR_API_KEY": "test"}), \
                mock.patch("requests.Session.get", side_effect=get), mock.patch("time.sleep"), \
                mock.patch("builtins.print"):
            call_command("import_restaurants", "--district", "서울특별시 서대문구", stdout=StringIO())
        self.assertEqual(list(Restaurant.objects.values_list("name", flat=True)), ["영업집"])


class MatchKakaoTest(TestCase):
    def test_name_matching(self):
        self.assertTrue(is_same_place("신촌부대찌개", "신촌부대찌개"))
        self.assertTrue(is_same_place("역전우동0410 신촌점", "역전우동0410 신촌점"))
        self.assertTrue(is_same_place("버거옥", "버거옥 신촌점"))
        self.assertFalse(is_same_place("해람", "버거옥"))

    def test_saves_only_id_and_url(self):
        r = Restaurant.objects.create(
            license_no="A", name="버거옥", category_main="양식", lat=SINCHON[0], lon=SINCHON[1]
        )
        kakao = {"documents": [
            {"id": "999", "place_name": "다른가게", "distance": "10", "place_url": "http://place.map.kakao.com/999",
             "address_name": "주소", "phone": "02"},
            {"id": "123", "place_name": "버거옥 신촌점", "distance": "30", "place_url": "http://place.map.kakao.com/123",
             "address_name": "주소", "phone": "02"},
        ]}
        with mock.patch.dict("os.environ", {"KAKAO_REST_API_KEY": "test"}), \
                mock.patch("requests.Session.get", return_value=FakeResponse(kakao)), \
                mock.patch("time.sleep"):
            call_command("match_kakao_places", stdout=StringIO())
        r.refresh_from_db()
        self.assertEqual((r.kakao_place_id, r.place_url), ("123", "http://place.map.kakao.com/123"))
        self.assertEqual(r.name, "버거옥")  # 이름 등 다른 정보는 카카오 값으로 바꾸지 않음
        self.assertIsNotNone(r.kakao_checked_at)

    def test_too_far_is_not_matched(self):
        Restaurant.objects.create(license_no="A", name="버거옥", category_main="양식", lat=SINCHON[0], lon=SINCHON[1])
        kakao = {"documents": [{"id": "123", "place_name": "버거옥", "distance": "180", "place_url": "u"}]}
        with mock.patch.dict("os.environ", {"KAKAO_REST_API_KEY": "test"}), \
                mock.patch("requests.Session.get", return_value=FakeResponse(kakao)), \
                mock.patch("time.sleep"):
            call_command("match_kakao_places", stdout=StringIO())
        self.assertEqual(Restaurant.objects.get().kakao_place_id, "")


class MatchingTest(TestCase):
    def test_street_key_and_district(self):
        from restaurants.matching import district, street_key
        self.assertEqual(street_key("서울특별시 서대문구 연세로 3-5, 2층"), "연세로3-5")
        self.assertEqual(street_key("서울특별시 마포구 신촌로12길 7"), "신촌로12길7")
        self.assertEqual(district("서울특별시 마포구 신촌로 1"), "마포구")

    def test_find_match_needs_unambiguous_address(self):
        from restaurants.matching import find_match
        a = Restaurant.objects.create(license_no="1", name="원조감자탕", category_main="한식", lat=0, lon=0,
                                      road_address="서울특별시 서대문구 연세로 10")
        b = Restaurant.objects.create(license_no="2", name="원조감자탕", category_main="한식", lat=0, lon=0,
                                      road_address="서울특별시 서대문구 명물길 5")
        rs = [a, b]
        self.assertEqual(find_match("원조감자탕", "서울특별시 서대문구 명물길 5", rs), b)  # 도로명+번호로 확정
        self.assertIsNone(find_match("원조감자탕", "서울특별시 서대문구", rs))           # 같은 구에 2곳 → 애매해서 연결 안 함
        self.assertIsNone(find_match("없는집", "서울특별시 서대문구 명물길 5", rs))


def fake_badge_api(excellent_rows, centennial_rows):
    def get(url, params=None, timeout=None):
        if "general_restaurants" in url:
            return code_lookup_response(params)
        if "excellent_restaurant_info" in url:
            gu = {v: k for k, v in CODES.items()}[params["cond[OPN_ATMY_GRP_CD::EQ]"]]
            rows = [r for r in excellent_rows if gu in r.get("ROAD_NM_ADDR", "")]
            page, size = int(params["pageNo"]), int(params["numOfRows"])
            return FakeResponse({"response": {"header": {"resultCode": "00"}, "body": {
                "items": {"item": rows[(page - 1) * size: page * size]}, "totalCount": len(rows)}}})
        if "odcloud" in url:
            page, per = int(params["page"]), int(params["perPage"])
            return FakeResponse({"data": centennial_rows[(page - 1) * per: page * per],
                                 "totalCount": len(centennial_rows), "page": page, "perPage": per})
        raise AssertionError(url)
    return get


class ImportBadgesTest(TestCase):
    def setUp(self):
        def make(no, name, addr):
            return Restaurant.objects.create(license_no=no, name=name, category_main="한식",
                                             lat=SINCHON[0], lon=SINCHON[1], road_address=addr)
        self.a = make("3130000-101-2000-00001", "형제갈비", "서울특별시 서대문구 연세로 1")
        self.b = make("3130000-101-2001-00002", "독수리다방", "서울특별시 서대문구 연세로 36")
        self.c = make("3140000-101-1990-00003", "신촌설렁탕", "서울특별시 마포구 신촌로 10")
        self.d = make("3140000-101-2020-00004", "옛날모범집", "서울특별시 마포구 신촌로 20")

    def run_badges(self, excellent, centennial):
        with mock.patch.dict("os.environ", {"DATA_GO_KR_API_KEY": "test"}), \
                mock.patch("requests.Session.get", side_effect=fake_badge_api(excellent, centennial)), \
                mock.patch("time.sleep"):
            call_command("import_badges", stdout=StringIO())

    def test_badges_matched_by_license_and_name(self):
        excellent = [
            # 인허가번호가 같으면 바로 연결
            {"LCPMT_NO": "3130000-101-2000-00001", "BSNSSP_NM": "형제갈비 본점",
             "ROAD_NM_ADDR": "서울특별시 서대문구 연세로 1", "SALS_STTS_CD": "01", "DSGN_RTRCN_YMD": ""},
            # 번호 없이 이름+주소로 연결
            {"LCPMT_NO": "", "BSNSSP_NM": "신촌설렁탕", "ROAD_NM_ADDR": "서울특별시 마포구 신촌로 10",
             "SALS_STTS_CD": "01", "DSGN_RTRCN_YMD": ""},
            # 지정 취소된 곳은 제외
            {"LCPMT_NO": "3140000-101-2020-00004", "BSNSSP_NM": "옛날모범집",
             "ROAD_NM_ADDR": "서울특별시 마포구 신촌로 20", "SALS_STTS_CD": "01", "DSGN_RTRCN_YMD": "20240101"},
        ]
        centennial = [
            {"연번": "1", "업체명": "독수리다방", "업체주소": "서울특별시 서대문구 연세로 36", "연락처": ""},
            {"연번": "2", "업체명": "독수리다방", "업체주소": "부산광역시 중구 어딘가 1", "연락처": ""},  # 다른 지역
        ]
        self.run_badges(excellent, centennial)
        got = {r.name: (r.is_excellent, r.is_centennial) for r in Restaurant.objects.all()}
        self.assertEqual(got, {
            "형제갈비": (True, False), "신촌설렁탕": (True, False),
            "옛날모범집": (False, False), "독수리다방": (False, True),
        })

    def test_rerun_removes_cancelled_badges(self):
        row = {"LCPMT_NO": "3130000-101-2000-00001", "BSNSSP_NM": "형제갈비",
               "ROAD_NM_ADDR": "서울특별시 서대문구 연세로 1", "SALS_STTS_CD": "01", "DSGN_RTRCN_YMD": ""}
        self.run_badges([row], [])
        self.assertTrue(Restaurant.objects.get(pk=self.a.pk).is_excellent)
        self.run_badges([{**row, "DSGN_RTRCN_YMD": "20261201"}], [])
        self.assertFalse(Restaurant.objects.get(pk=self.a.pk).is_excellent)
