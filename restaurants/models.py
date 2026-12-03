from datetime import date

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from .franchises import is_franchise


OLD_SHOP_YEARS = 20  # 인허가일로부터 이 이상 지난 '오래된 식당 자리'를 표시


class Restaurant(models.Model):
    """
    식당 기본 정보: 행정안전부 일반음식점 인허가 공공데이터
    카카오에서는 장소 ID와 링크만 저장 (카카오 운영정책상 검색 결과 영구 저장 금지)
    """

    # 공공데이터의 관리번호: 중복 제거·갱신의 기준
    license_no = models.CharField("관리번호", max_length=50, unique=True)

    name = models.CharField(max_length=100)
    category_main = models.CharField(max_length=30)                  # 화면용 분류 (예: 한식, 중식, 술집)
    category_detail = models.CharField(max_length=100, blank=True)   # 공공데이터 업태 원문 (예: 중국식)
    address = models.CharField(max_length=255, blank=True)           # 지번 주소
    road_address = models.CharField(max_length=255, blank=True)      # 도로명 주소
    phone = models.CharField(max_length=30, blank=True)
    lon = models.FloatField()  # 경도 (공공데이터 좌표를 변환한 값)
    lat = models.FloatField()  # 위도
    licensed_on = models.DateField("인허가일자", null=True, blank=True)
    is_open = models.BooleanField("영업 중", default=True)  # 다시 수집했을 때 빠진 곳은 False
    # 같은 가게가 인허가 2건으로 중복 등록된 경우, 대표 식당을 가리킴 (중복은 목록에서 숨김)
    duplicate_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="duplicates"
    )

    # 인증 배지 (import_badges 명령으로 채움)
    is_excellent = models.BooleanField("모범음식점", default=False)
    is_centennial = models.BooleanField("백년가게", default=False)

    # 카카오맵 연결 정보 (허용된 범위: 장소 ID와 URL만)
    kakao_place_id = models.CharField(max_length=20, blank=True)
    place_url = models.URLField(blank=True)
    kakao_checked_at = models.DateTimeField(null=True, blank=True)  # 카카오 매칭을 시도한 시각

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    @property
    def years_open(self):
        """인허가일자부터 지금까지 몇 년째인지 (모르면 None)"""
        if not self.licensed_on:
            return None
        today = date.today()
        years = today.year - self.licensed_on.year
        if (today.month, today.day) < (self.licensed_on.month, self.licensed_on.day):
            years -= 1
        return years

    @property
    def is_old_shop(self):
        """
        OLD_SHOP_YEARS년 넘은 식당 자리 (인허가일 기준, 체인점 제외)
        ※ 인수·양도(영업자 지위승계)해도 인허가일은 그대로라 '같은 주인·같은 가게'라는 보장은 없음
        """
        return (self.years_open or 0) >= OLD_SHOP_YEARS and not is_franchise(self.name)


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


class ReviewTag(models.Model):
    """키워드 리뷰: 점심 식당 고를 때 궁금한 점을 리뷰마다 여러 개 선택"""

    FAST = "fast"
    SOLO = "solo"
    VALUE = "value"
    NO_WAIT = "no_wait"
    GROUP = "group"
    PORTION = "portion"
    TASTY = "tasty"
    CLEAN = "clean"
    REGULAR = "regular"
    CHOICES = [
        (FAST, "⚡ 음식이 빨리 나와요"),
        (SOLO, "🙋 혼밥하기 좋아요"),
        (VALUE, "💰 가성비가 좋아요"),
        (NO_WAIT, "⏱️ 웨이팅이 없어요"),
        (GROUP, "👥 단체로 가기 좋아요"),
        (PORTION, "🍚 양이 많아요"),
        (TASTY, "😋 맛있어요"),
        (CLEAN, "✨ 매장이 깨끗해요"),
        (REGULAR, "🕰️ 오래된 단골집이에요"),
    ]
    LABELS = dict(CHOICES)

    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name="tags")
    tag = models.CharField(max_length=20, choices=CHOICES)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["review", "tag"], name="one_tag_per_review"),
        ]

    def __str__(self):
        return self.get_tag_display()
