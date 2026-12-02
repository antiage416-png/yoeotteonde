from django import forms

from .models import Review, ReviewTag


class ReviewForm(forms.ModelForm):
    rating = forms.TypedChoiceField(
        label="별점",
        choices=[(5, "★★★★★ 5"), (4, "★★★★ 4"), (3, "★★★ 3"), (2, "★★ 2"), (1, "★ 1")],
        coerce=int,
        widget=forms.RadioSelect,
    )
    tags = forms.MultipleChoiceField(
        label="이런 점이 좋았어요 (여러 개 선택 가능)",
        choices=ReviewTag.CHOICES,
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    class Meta:
        model = Review
        fields = ("rating", "content")
        widgets = {
            "content": forms.Textarea(attrs={"rows": 3, "placeholder": "맛, 양, 대기 시간 등을 알려 주세요 (최대 500자)"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 리뷰를 수정할 때는 예전에 고른 키워드를 체크된 상태로
        if self.instance.pk and not self.is_bound:
            self.initial["tags"] = list(self.instance.tags.values_list("tag", flat=True))

    def save_tags(self, review):
        """고른 키워드로 교체 (리뷰를 먼저 저장한 뒤 호출)"""
        review.tags.all().delete()
        ReviewTag.objects.bulk_create(
            [ReviewTag(review=review, tag=tag) for tag in self.cleaned_data.get("tags", [])]
        )
