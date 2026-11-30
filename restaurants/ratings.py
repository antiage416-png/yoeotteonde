"""
별점 계산: 베이지안 평균

리뷰가 1~2개뿐인 가게는 평균이 쉽게 5.0이 되어 순위가 왜곡된다.
그래서 모든 가게가 '전체 평균 점수를 받은 가상 리뷰 PRIOR_WEIGHT개'를
기본으로 가지고 있다고 보고 계산한다.

    점수 = (PRIOR_WEIGHT × 전체평균 + 이 가게 별점 합) / (PRIOR_WEIGHT + 이 가게 리뷰 수)

- 리뷰가 적으면 → 전체 평균에 가까움
- 리뷰가 많아질수록 → 그 가게의 실제 평균에 가까워짐
"""
from django.db.models import Avg

PRIOR_WEIGHT = 5      # 가상 리뷰 개수 (클수록 보수적으로 평가)
DEFAULT_MEAN = 3.5    # 리뷰가 하나도 없을 때 쓸 전체 평균


def global_mean():
    """서비스 전체 리뷰의 평균 별점"""
    from .models import Review

    mean = Review.objects.aggregate(avg=Avg("rating"))["avg"]
    return mean if mean is not None else DEFAULT_MEAN


def bayesian_score(rating_sum, review_count, mean):
    return (PRIOR_WEIGHT * mean + rating_sum) / (PRIOR_WEIGHT + review_count)
