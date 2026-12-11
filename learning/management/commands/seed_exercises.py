from django.core.management.base import BaseCommand
from learning.seed import seed_examples


class Command(BaseCommand):
    help = '创建并发布已校对的 Day02–20 基础填空练习（已有示例保留不覆盖）。'

    def handle(self, *args, **options):
        count = seed_examples()
        self.stdout.write(self.style.SUCCESS(f'已新增 {count} 道可运行填空题。'))
