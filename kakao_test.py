import os

import requests
from dotenv import load_dotenv

# .env 파일에서 키 읽어오기
load_dotenv()
KEY = os.getenv("KAKAO_REST_API_KEY")

if not KEY:
    raise SystemExit(".env에서 KAKAO_REST_API_KEY를 찾지 못했어요. 파일 내용을 확인해 주세요.")

# 신촌역(2호선) 좌표 — x: 경도, y: 위도
SINCHON_X = 126.936893
SINCHON_Y = 37.555134

url = "https://dapi.kakao.com/v2/local/search/category.json"
headers = {"Authorization": f"KakaoAK {KEY}"}
params = {
    "category_group_code": "FD6",  # FD6 = 음식점
    "x": SINCHON_X,
    "y": SINCHON_Y,
    "radius": 500,                 # 신촌역 반경 500m
    "sort": "distance",            # 가까운 순
    "size": 15,                    # 한 페이지 최대 15개
}

response = requests.get(url, headers=headers, params=params, timeout=10)

if response.status_code != 200:
    print("요청 실패:", response.status_code)
    print(response.text)
    raise SystemExit()

data = response.json()
meta = data["meta"]
print(f"반경 500m 음식점 총 {meta['total_count']}개 (API로 가져올 수 있는 최대 {meta['pageable_count']}개)\n")

for place in data["documents"]:
    category = place["category_name"].replace("음식점 > ", "")
    print(f"[{place['id']}] {place['place_name']} | {category} | {place['distance']}m | x={place['x']}, y={place['y']}")