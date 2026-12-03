# PythonAnywhere 배포 안내 (무료 Beginner 계정)

> PythonAnywhere 사용자 이름: `BaekJaeho`
> - 폴더 경로는 대소문자 그대로: `/home/BaekJaeho/...`
> - 사이트 주소는 소문자: `https://baekjaeho.pythonanywhere.com`

## 전체 흐름

```
[내 PC]  데이터 수집(import_restaurants 등) → db.sqlite3 완성 → GitHub에 코드 push
   ↓
[PythonAnywhere]  코드 내려받기 → 라이브러리 설치 → .env 작성 → db.sqlite3 업로드
                  → 정적 파일 모으기 → 웹 앱 설정 → Reload
```

- 무료 계정은 외부 인터넷 접속이 허용 목록으로 제한돼서, **공공데이터·카카오 API 수집은 내 PC에서** 하고 완성된 DB 파일만 올립니다.
- 서버에는 지도용 `KAKAO_JS_KEY`만 있으면 됩니다. (REST 키·공공데이터 키는 서버에 두지 않음)

---

## 1. Bash 콘솔에서 코드 내려받기

PythonAnywhere → **Consoles** → **Bash**

```bash
git clone https://github.com/antiage416-png/yoeotteonde.git
cd yoeotteonde
```

## 2. 가상환경 만들고 라이브러리 설치

Django 6.1은 **Python 3.12 이상**이 필요합니다. 먼저 쓸 수 있는 버전을 확인하세요.

```bash
ls /usr/bin/python3.1*
```

`python3.12`(또는 더 높은 버전)가 보이면:

```bash
python3.12 -m venv ~/.virtualenvs/yoeotteonde
source ~/.virtualenvs/yoeotteonde/bin/activate
pip install -r requirements.txt
```

## 3. `.env` 만들기 (서버용)

비밀키를 하나 새로 만듭니다. (GitHub에 올라간 예전 키는 쓰지 않음)

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

출력된 값을 복사해 두고 `.env`를 엽니다.

```bash
nano .env
```

아래 내용을 붙여 넣고(값 채우기) `Ctrl+O` → `Enter` → `Ctrl+X`로 저장합니다.

```
DJANGO_DEBUG=False
DJANGO_SECRET_KEY=위에서_만든_값
DJANGO_ALLOWED_HOSTS=baekjaeho.pythonanywhere.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://baekjaeho.pythonanywhere.com
KAKAO_JS_KEY=카카오_JavaScript_키
```

## 4. DB 파일 올리기

1. PythonAnywhere → **Files** → `yoeotteonde` 폴더로 이동
2. **Upload a file** → 내 PC의 `C:\dev\yoeotteonde\db.sqlite3` 선택

Bash 콘솔로 돌아와서:

```bash
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check --deploy
```

마지막 줄이 `System check identified no issues (3 silenced).`이면 정상입니다.

## 5. 웹 앱 만들기

PythonAnywhere → **Web** → **Add a new web app**

1. 주소 확인 → **Next**
2. **Manual configuration** 선택 (⚠️ "Django"를 고르면 새 프로젝트가 만들어지니 고르지 마세요)
3. 2번에서 쓴 것과 **같은 Python 버전**(3.12) 선택 → **Next**

### 5-1. Web 탭 설정값

| 항목 | 값 |
|---|---|
| Source code | `/home/BaekJaeho/yoeotteonde` |
| Working directory | `/home/BaekJaeho/yoeotteonde` |
| Virtualenv | `/home/BaekJaeho/.virtualenvs/yoeotteonde` |
| Static files: URL | `/static/` |
| Static files: Directory | `/home/BaekJaeho/yoeotteonde/staticfiles` |
| Force HTTPS | **Enabled** |

### 5-2. WSGI 파일 수정

Web 탭 **Code** 영역의 `WSGI configuration file` 링크(`/var/www/baekjaeho_pythonanywhere_com_wsgi.py`)를 열어 **내용을 전부 지우고** 아래로 바꾼 뒤 저장합니다.
(프로젝트 안의 `config/wsgi.py`가 아니라 이 파일을 고쳐야 합니다)

```python
import os
import sys

path = "/home/BaekJaeho/yoeotteonde"
if path not in sys.path:
    sys.path.insert(0, path)

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"

from django.core.wsgi import get_wsgi_application  # noqa: E402

application = get_wsgi_application()
```

### 5-3. Reload

Web 탭 맨 위의 초록색 **Reload** 버튼 → `https://baekjaeho.pythonanywhere.com` 접속

## 6. 카카오 지도 도메인 등록

developers.kakao.com → `요어떤데` 앱 → **앱 키 → JavaScript 키 → JavaScript SDK 도메인**에 추가:

```
https://baekjaeho.pythonanywhere.com
```

---

## 문제가 생기면

- Web 탭의 **Error log**를 확인하세요 (`/var/log/baekjaeho.pythonanywhere.com.error.log`).
- `DisallowedHost` → `.env`의 `DJANGO_ALLOWED_HOSTS` 주소 확인
- CSS가 안 나옴 → Static files 설정과 `collectstatic` 실행 여부 확인
- 지도가 안 나옴 → 카카오 콘솔 도메인 등록, `.env`의 `KAKAO_JS_KEY` 확인
- 로그인할 때 CSRF 오류 → `DJANGO_CSRF_TRUSTED_ORIGINS`가 `https://`로 시작하는지 확인
- `.env`를 고친 뒤에는 꼭 **Reload**

## 코드를 고친 뒤 다시 배포할 때

```bash
cd ~/yoeotteonde
source ~/.virtualenvs/yoeotteonde/bin/activate
git pull
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
```

그다음 Web 탭에서 **Reload**.

> ⚠️ 서비스를 연 뒤에는 서버 DB에 **회원·리뷰·찜**이 쌓이므로, 내 PC의 `db.sqlite3`를 다시 올려서 덮어쓰면 안 됩니다.
> 식당 데이터를 새로 고칠 때는 식당 데이터만 내보내서 서버에 넣습니다 (그때 따로 안내).
