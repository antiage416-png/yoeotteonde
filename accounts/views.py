from django.contrib.auth import login
from django.shortcuts import redirect, render

from .forms import SignUpForm


def signup(request):
    if request.user.is_authenticated:
        return redirect("restaurants:list")

    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()       # 비밀번호는 자동으로 암호화(해시)되어 저장됨
            login(request, user)     # 가입하자마자 로그인 상태로
            return redirect("restaurants:list")
    else:
        form = SignUpForm()

    return render(request, "accounts/signup.html", {"form": form})

# Create your views here.
