"""
공공데이터포털 API 공통 호출 코드

- apis.data.go.kr 형식(response.header/body.items.item) : 일반음식점, 모범음식점
- api.odcloud.kr 형식(data 배열)                        : 백년가게 같은 파일데이터 자동변환 API
"""
import math
import os
import time

import requests
from django.core.management.base import CommandError

PAGE_SIZE = 100
SLEEP_SEC = 0.1


def service_key():
    key = (os.getenv("DATA_GO_KR_API_KEY") or "").strip()
    if not key:
        raise CommandError(".env에 DATA_GO_KR_API_KEY(공공데이터포털 일반 인증키 Decoding)가 없어요.")
    if "%" in key:
        # Encoding 키를 넣으면 requests가 한 번 더 인코딩해서 '등록되지 않은 키'가 됨
        raise CommandError(
            "DATA_GO_KR_API_KEY에 '%'가 들어 있어요. Encoding 키 대신 'Decoding' 키를 넣어 주세요."
        )
    return key


GATEWAY_ERRORS = {
    "SERVICE_KEY_IS_NOT_REGISTERED_ERROR": "등록되지 않은 인증키예요. Decoding 키인지, 이 API를 활용신청했는지 확인하고, "
                                           "발급·신청 직후라면 1~2시간 뒤 다시 실행해 주세요.",
    "SERVICE_ACCESS_DENIED_ERROR": "이 API에 대한 이용 권한이 없어요. 공공데이터포털에서 활용신청했는지 확인해 주세요.",
    "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR": "오늘 호출 허용량을 다 썼어요. 내일 다시 실행해 주세요.",
    "DEADLINE_HAS_EXPIRED_ERROR": "인증키 사용 기한이 끝났어요. 공공데이터포털에서 연장해 주세요.",
}


def check_gateway_error(data, status_code, what):
    """
    공공데이터포털 게이트웨이 오류 확인.
    인증키 오류 등은 정상 응답과 모양이 다른 JSON(OpenAPI_ServiceResponse)으로 오기 때문에
    그냥 읽으면 '결과 0건'처럼 보인다 → 여기서 잡아서 알려준다.
    """
    gw = data.get("OpenAPI_ServiceResponse") if isinstance(data, dict) else None
    if gw:
        header = gw.get("cmmMsgHeader", {})
        code = header.get("errMsg") or header.get("returnAuthMsg") or "UNKNOWN"
        raise CommandError(f"[{what}] 공공데이터포털 오류 {code}: {GATEWAY_ERRORS.get(code, header)}")
    if status_code != 200:
        raise CommandError(f"[{what}] 공공데이터포털 응답 오류(HTTP {status_code}): {str(data)[:300]}")


def _get_json(session, url, params, what):
    for attempt in range(3):
        time.sleep(SLEEP_SEC)
        try:
            res = session.get(url, params=params, timeout=20)
        except requests.RequestException:
            time.sleep(2 ** attempt)
            continue
        try:
            data = res.json()
        except ValueError:
            # 인증키 오류·미신청 등은 JSON이 아닌 XML/텍스트로 오는 경우가 있음
            raise CommandError(
                f"[{what}] 공공데이터포털 응답을 읽을 수 없어요({res.status_code}). "
                f"이 API를 활용신청했는지, 인증키가 승인됐는지 확인해 주세요.\n{res.text[:300]}"
            )
        check_gateway_error(data, res.status_code, what)
        return data
    raise CommandError(f"[{what}] 요청이 계속 실패했어요. 잠시 후 다시 실행해 주세요.")


def fetch_all(session, url, params, what):
    """apis.data.go.kr 형식 API를 모든 페이지에 걸쳐 가져오기. (결과 목록, 요청 횟수)"""
    results, page, requests_made = [], 1, 0
    while True:
        data = _get_json(session, url, {**params, "serviceKey": service_key(),
                                         "pageNo": page, "numOfRows": PAGE_SIZE, "returnType": "json"}, what)
        requests_made += 1
        response = data.get("response", data)
        header = response.get("header", {})
        if str(header.get("resultCode", "00")) not in ("00", "0"):
            raise CommandError(f"[{what}] 공공데이터포털 오류: {header.get('resultCode')} {header.get('resultMsg')}")
        body = response.get("body", {})
        items = body.get("items") or {}
        item = items.get("item", []) if isinstance(items, dict) else items
        if isinstance(item, dict):  # 결과가 1개면 리스트가 아니라 객체로 오는 경우 대비
            item = [item]
        results.extend(item)

        total = int(body.get("totalCount") or 0)
        if page >= math.ceil(total / PAGE_SIZE) or not item:
            return results, requests_made
        page += 1


def fetch_odcloud(session, url, what, per_page=1000):
    """api.odcloud.kr 형식(파일데이터 API)을 모든 페이지에 걸쳐 가져오기"""
    results, page = [], 1
    while True:
        data = _get_json(session, url, {"serviceKey": service_key(), "page": page,
                                         "perPage": per_page, "returnType": "JSON"}, what)
        if "data" not in data:
            raise CommandError(f"[{what}] 오류: {data.get('code')} {data.get('msg') or data}")
        results.extend(data["data"])
        if page * per_page >= int(data.get("totalCount") or 0) or not data["data"]:
            return results
        page += 1
