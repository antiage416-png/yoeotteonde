"""
같은 가게가 두 번 나오는 중복 정리 (API 호출 없이 DB만 정리)

사용법:
    python manage.py dedupe_restaurants

import_restaurants 마지막에도 자동으로 실행됨
"""
from django.core.management.base import BaseCommand

from restaurants.dedupe import DUPLICATE_RADIUS_M, merge_duplicates


class Command(BaseCommand):
    help = "이름이 같고 거의 같은 위치에 있는 중복 식당을 하나로 합칩니다."

    def handle(self, *args, **options):
        groups, hidden = merge_duplicates()
        self.stdout.write(self.style.SUCCESS(
            f"중복 정리 완료: {groups}묶음, 숨긴 식당 {hidden}곳 (이름이 같고 {DUPLICATE_RADIUS_M}m 이내)"
        ))
