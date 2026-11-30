from django import forms

from .models import Review


class ReviewForm(forms.ModelForm):
    rating = forms.TypedChoiceField(
        label="별점",
        choices=[(5, "★★★★★ 5"), (4, "★★★★ 4"), (3, "★★★ 3"), (2, "★★ 2"), (1, "★ 1")],
        coerce=int,
        widget=forms.RadioSelect,
    )

    class Meta:
        model = Review
        fields = ("rating", "content")
        widgets = {
            "content": forms.Textarea(attrs={"rows": 3, "placeholder": "맛, 양, 대기 시간 등을 알려 주세요 (최대 500자)"}),
        }
