"""
식당 데이터 출처를 카카오 → 공공데이터(행정안전부 일반음식점 인허가)로 변경

카카오 운영정책상 로컬 API 검색 결과(이름·주소·좌표 등)를 서버에 영구 저장할 수 없으므로
기존에 카카오에서 가져온 식당 데이터를 모두 지우고, 공공데이터 기준으로 다시 수집한다.
(식당에 연결된 리뷰·찜도 함께 삭제됨)
"""
from django.db import migrations, models


def delete_kakao_restaurants(apps, schema_editor):
    Restaurant = apps.get_model("restaurants", "Restaurant")
    Restaurant.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("restaurants", "0003_favorite"),
    ]

    operations = [
        migrations.RunPython(delete_kakao_restaurants, migrations.RunPython.noop),
        migrations.RemoveField(model_name="restaurant", name="kakao_id"),
        migrations.AddField(
            model_name="restaurant",
            name="license_no",
            field=models.CharField(default="", max_length=50, unique=True, verbose_name="관리번호"),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="restaurant",
            name="licensed_on",
            field=models.DateField(blank=True, null=True, verbose_name="인허가일자"),
        ),
        migrations.AddField(
            model_name="restaurant",
            name="is_open",
            field=models.BooleanField(default=True, verbose_name="영업 중"),
        ),
        migrations.AddField(
            model_name="restaurant",
            name="kakao_place_id",
            field=models.CharField(blank=True, max_length=20),
        ),
        migrations.AddField(
            model_name="restaurant",
            name="kakao_checked_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
