from django.contrib.auth.forms import UserCreationForm

from .models import User


class SignUpForm(UserCreationForm):
    """아이디 + 닉네임 + 비밀번호(2번 입력) 회원가입 폼"""

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "nickname")
        labels = {"username": "아이디", "nickname": "닉네임"}