from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Restaurant(models.Model):
    # 카카오 장소 ID: 중복 제거의 기준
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

    # 평점·리뷰 수는 따로 저장하지 않고 Review에서 계산 (값이 어긋나지 않도록)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class Review(models.Model):
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name="reviews")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    rating = models.PositiveSmallIntegerField(
        "별점", validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    content = models.TextField("내용", max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # 한 사람은 한 식당에 리뷰 1개만 (별점 조작 방지)
            models.UniqueConstraint(fields=["restaurant", "user"], name="one_review_per_user"),
        ]

    def __str__(self):
        return f"{self.restaurant.name} - {self.user} ({self.rating}점)"


class Favorite(models.Model):
    """찜: 사용자가 나중에 가 보고 싶은 식당"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="favorites")
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name="favorited_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "restaurant"], name="one_favorite_per_user"),
        ]

    def __str__(self):
        return f"{self.user} ♥ {self.restaurant.name}"
