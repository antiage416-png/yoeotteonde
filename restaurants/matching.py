"""
다른 데이터(카카오, 모범음식점, 백년가게)의 가게를 우리 식당과 연결할 때 쓰는 비교 함수
"""
import re


def normalize_name(name):
    """비교용 이름: 공백·특수문자 제거, 소문자, '신촌점' 같은 지점명 제거"""
    name = re.sub(r"[\s\-_.,·()\[\]&/'\"]", "", name or "").lower()
    return re.sub(r"(신촌|홍대|연대|이대|서강대|본|직영)?점$", "", name)


def is_same_name(a, b):
    a, b = normalize_name(a), normalize_name(b)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = sorted((a, b), key=len)
    return len(shorter) >= 2 and shorter in longer


def district(address):
    """'서울특별시 마포구 신촌로 1' → '마포구'"""
    m = re.search(r"(\S+구)\s", (address or "") + " ")
    return m.group(1) if m else ""


def street_key(address):
    """'서울특별시 서대문구 연세로 3-5, 2층' → '연세로3-5' (도로명 + 건물번호)"""
    m = re.search(r"([가-힣A-Za-z0-9]+(?:로|길))\s*(\d+(?:-\d+)?)", address or "")
    return f"{m.group(1)}{m.group(2)}" if m else ""


def find_match(name, address, restaurants):
    """
    이름이 같은 식당 중에서 주소로 하나를 고른다.
    - 도로명+건물번호가 같으면 확정
    - 아니면 같은 구에 이름이 같은 식당이 딱 하나일 때만 확정 (애매하면 연결하지 않음)
    """
    same_name = [r for r in restaurants if is_same_name(name, r.name)]
    if not same_name:
        return None
    key = street_key(address)
    if key:
        exact = [r for r in same_name if key in (street_key(r.road_address), street_key(r.address))]
        if len(exact) == 1:
            return exact[0]
    gu = district(address)
    same_gu = [r for r in same_name if gu and gu in (r.road_address + " " + r.address)]
    return same_gu[0] if len(same_gu) == 1 else None
