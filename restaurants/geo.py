"""위치·거리 계산 도우미 함수 모음"""
import math

EARTH_RADIUS_M = 6_371_000
M_PER_DEG_LAT = 111_320  # 위도 1도의 길이(m)


def meters_to_degrees(meters, lat):
    """미터를 위도/경도 각도로 바꾸기 (위도에 따라 경도 1도의 길이가 달라짐)"""
    d_lat = meters / M_PER_DEG_LAT
    d_lon = meters / (M_PER_DEG_LAT * math.cos(math.radians(lat)))
    return d_lat, d_lon


def distance_m(lat1, lon1, lat2, lon2):
    """두 좌표 사이 직선거리(m) - 하버사인 공식"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))