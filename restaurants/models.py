from django.db import models

# Create your models here.

class Restaurant(models.Model):
    # 카카오 장소 ID: 중복 제거와 평점 연결의 기준
    kakao_id = models.CharField(max_length=20, unique=True)

    name = models.CharField(max_length=100)
    category_main = models.CharField(max_length=30)                  # 예: 한식, 일식
    category_detail = models.CharField(max_length=100, blank=True)   # 예: 찌개,전골
    address = models.CharField(max_length=255, blank=True)           # 지번 주소
    road_address = models.CharField(max_length=255, blank=True)      # 도로명 주소
    phone = models.CharField(max_length=30, blank=True)
    lon = models.FloatField()  # 경도 (카카오의 x)
    lat = models.FloatField()  # 위도 (카카오의 y)
    place_url = models.URLField(blank=True)  # 카카오맵 상세 페이지

    # 평점은 나중에 크롤링으로 채우기 때문에 비어 있어도 됨
    rating = models.FloatField(null=True, blank=True)
    review_count = models.PositiveIntegerField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name