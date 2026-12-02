"""
공공데이터포털 API 공통 호출 코드

- apis.data.go.kr 형식(response.header/body.items.item) : 일반음식점, 모범음식점
- api.odcloud.kr 형식(data 배열)                        : 백년가게 같은 파일데이터 자동변환 API
"""
import os
import sys
import time
from urllib.parse import unquote

import requests
from django.core.management.base import CommandError

from .progress import Progress

SLEEP_SEC = 0.1
TIMEOUT_SEC = 60  # 전국 데이터에서 조건으로 거르는 요청은 응답이 느릴 수 있음


_output = None  # 진행 바·알림을 쓸 곳 (명령에서 use_output으로 지정, 테스트에서는 StringIO로 받아짐)


def use_output(stream):
    global _output
    _output = stream


def _stream():
    return _output or sys.stdout


def _log(message):
    _stream().write(message + "\n")


def service_key():
    key = (os.getenv("DATA_GO_KR_API_KEY") or "").strip()
    if not key:
        raise CommandError(".env에 DATA_GO_KR_API_KEY(공공데이터포털 일반 인증키 Decoding)가 없어요.")
    if "%" in key:
        # 포털에 보이는 키가 Encoding(%2B, %3D 등) 형태면 Decoding 형태로 되돌려서 사용.
        # (그대로 보내면 requests가 한 번 더 인코딩해서 '등록되지 않은 키'가 됨)
        key = unquote(key)
    return key


GATEWAY_ERRORS = {
    "SERVICE_KEY_IS_NOT_REGISTERED_ERROR": "등록되지 않은 인증키예요. Decoding 키인지, 이 API를 활용신청했는지 확인하고, "
                                           "발급·신청 직후라면 1~2시간 뒤 다시 실행해 주세요.",
    "SERVICE_ACCESS_DENIED_ERROR": "이 API에 대한 이용 권한이 없어요. 공공데이터포털에서 활용신청했는지 확인해 주세요.",
    "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR": "오늘 호출 허용량을 다 썼어요. 내일 다시 실행해 주세요.",
    "DEADLINE_HAS_EXPIRED_ERROR": "인증키 사용 기한이 끝났어요. 공공데이터포털에서 연장해 주세요.",
}


class ServerBusyError(CommandError):
    """서버가 제시간에 답하지 못함 (ReadTimeout, SERVICETIMEOUT_ERROR 등) → 잠시 뒤·작게 나눠 다시 시도할 수 있음"""


# 서버가 바쁘거나 느려서 생기는 오류: 다시 시도하면 될 수 있음
BUSY_CODES = {"SERVICETIMEOUT_ERROR", "HTTP_ERROR", "UNKNOWN_ERROR"}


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
        error_class = ServerBusyError if code in BUSY_CODES else CommandError
        raise error_class(f"[{what}] 공공데이터포털 오류 {code}: {GATEWAY_ERRORS.get(code, header)}")
    if status_code >= 500:
        raise ServerBusyError(f"[{what}] 공공데이터포털 서버 오류(HTTP {status_code})")
    if status_code != 200:
        raise CommandError(f"[{what}] 공공데이터포털 응답 오류(HTTP {status_code}): {str(data)[:300]}")


def _get_json(session, url, params, what, retries=3, log=None):
    """요청 1번. 서버가 바쁘면(시간 초과 등) 조금씩 더 기다렸다가 retries번까지 다시 시도"""
    log = log or _log
    last_error = None
    for attempt in range(retries):
        time.sleep(SLEEP_SEC)
        try:
            res = session.get(url, params=params, timeout=TIMEOUT_SEC)
            try:
                data = res.json()
            except ValueError:
                if res.status_code >= 500:
                    raise ServerBusyError(f"[{what}] 공공데이터포털 서버 오류(HTTP {res.status_code})")
                # 인증키 오류·미신청 등은 JSON이 아닌 XML/텍스트로 오는 경우가 있음
                raise CommandError(
                    f"[{what}] 공공데이터포털 응답을 읽을 수 없어요({res.status_code}). "
                    f"이 API를 활용신청했는지, 인증키가 승인됐는지 확인해 주세요.\n{res.text[:300]}"
                )
            check_gateway_error(data, res.status_code, what)
            return data
        except (requests.RequestException, ServerBusyError) as e:
            last_error = e
            name = type(e).__name__ if isinstance(e, requests.RequestException) else "서버 응답 지연"
            log(f"  ⚠ [{what}] {name}, {attempt + 1}/{retries}번째 실패 → 잠시 후 다시 시도")
            time.sleep(3 * (attempt + 1))
    raise ServerBusyError(f"[{what}] 서버가 계속 응답하지 않아요 ({str(last_error)[:200]})")


GENERAL_RESTAURANT_URL = "https://apis.data.go.kr/1741000/general_restaurants/info"


def district_code(session, district):
    """
    '서울특별시 서대문구' → 개방자치단체코드(예: 3120000)
    주소 LIKE 검색은 전국 데이터를 훑어서 100개씩 받으면 응답이 느려 시간 초과(ReadTimeout)가 난다.
    그래서 LIKE로는 1건만 받아 그 구의 코드를 알아내고, 실제 수집은 코드(=정확히 일치)로 한다.
    """
    data = _get_json(session, GENERAL_RESTAURANT_URL, {
        "serviceKey": service_key(), "pageNo": 1, "numOfRows": 1, "returnType": "json",
        "cond[ROAD_NM_ADDR::LIKE]": district,
    }, f"{district} 코드 확인")
    item = _items(data.get("response", data).get("body", {}))
    code = (item[0].get("OPN_ATMY_GRP_CD") or "").strip() if item else ""
    if not code:
        raise CommandError(f"'{district}'의 자치단체코드를 찾지 못했어요. 지역 이름을 확인해 주세요.")
    return code


PAGE_SIZES = (100, 50, 25, 5)  # 서버가 느리면 한 번에 받는 개수를 줄여 다시 시도 (앞의 수가 뒤의 수로 나누어떨어지게)


def _items(body):
    items = body.get("items") or {}
    item = items.get("item", []) if isinstance(items, dict) else items
    return [item] if isinstance(item, dict) else item  # 결과가 1개면 객체로 오는 경우 대비


RECOVER_AFTER = 10  # 작은 크기로 이만큼 연속 성공하면 다시 크게 받아 보기


def fetch_all(session, url, params, what):
    """
    apis.data.go.kr 형식 API를 모든 페이지에 걸쳐 가져오기. (결과 목록, 요청 횟수)
    - 서버가 시간 초과로 답을 못 하면 한 페이지 크기를 100 → 50 → 25 → 5 로 줄여 가며 이어서 받음
    - 작은 크기로 잘 받아지면 다시 큰 크기로 올려서 시간 절약
    - 진행 상황은 한 줄 진행 바로 실시간 표시
    """
    results, requests_made, size_index, streak = [], 0, 0, 0
    bar = Progress(what, stream=_stream())
    while True:
        size = PAGE_SIZES[size_index]
        page = len(results) // size + 1  # 지금까지 받은 개수에서 이어서
        try:
            data = _get_json(session, url, {**params, "serviceKey": service_key(),
                                             "pageNo": page, "numOfRows": size, "returnType": "json"},
                             what, log=bar.log)
        except ServerBusyError:
            if size_index + 1 >= len(PAGE_SIZES):
                bar.finish()
                raise
            size_index, streak = size_index + 1, 0
            bar.log(f"  ⚠ [{what}] 한 번에 받는 개수를 {PAGE_SIZES[size_index]}개로 줄여서 이어 받을게요")
            continue
        requests_made += 1
        response = data.get("response", data)
        header = response.get("header", {})
        if str(header.get("resultCode", "00")) not in ("00", "0"):
            bar.finish()
            raise CommandError(f"[{what}] 공공데이터포털 오류: {header.get('resultCode')} {header.get('resultMsg')}")
        body = response.get("body", {})
        item = _items(body)
        results.extend(item)
        total = int(body.get("totalCount") or 0)
        bar.update(len(results), total, extra=f"한 번에 {size}개")

        if len(results) >= total or not item:
            bar.finish()
            return results, requests_made

        # 작은 크기로 계속 잘 되면 한 단계 큰 크기로 (이어 받기 위치가 나누어떨어질 때만)
        streak += 1
        if size_index > 0 and streak >= RECOVER_AFTER and len(results) % PAGE_SIZES[size_index - 1] == 0:
            size_index, streak = size_index - 1, 0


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
