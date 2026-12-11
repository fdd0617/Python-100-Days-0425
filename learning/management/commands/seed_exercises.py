from django.core.management.base import BaseCommand
from learning.seed import seed_examples, seed_extended_exercises


class Command(BaseCommand):
    help = '创建 Day02–20 填空题，并为 Day21 之后的 Python 示例发布完整代码语法练习。'

    def handle(self, *args, **options):
        curated = seed_examples()
        extended = seed_extended_exercises()
        self.stdout.write(self.style.SUCCESS(f'已新增 {curated} 道填空题、{extended} 道后续课程代码练习。'))
