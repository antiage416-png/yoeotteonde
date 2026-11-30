from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Django 기본 User(아이디, 비밀번호, 이메일 등)에 닉네임만 추가"""

    nickname = models.CharField("닉네임", max_length=20, unique=True)

    # createsuperuser 명령에서 추가로 물어볼 항목
    REQUIRED_FIELDS = ["email", "nickname"]

    def __str__(self):
        return self.nickname

# Create your models here.
