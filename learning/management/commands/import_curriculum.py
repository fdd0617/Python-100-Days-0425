from pathlib import Path

from django.core.management.base import BaseCommand

from learning.content import import_lessons


class Command(BaseCommand):
    help = '从仓库 Markdown 文件导入课程、代码示例和练习草稿。'

    def add_arguments(self, parser):
        parser.add_argument('--source', default='.', help='课程仓库根目录')

    def handle(self, *args, **options):
        source = Path(options['source']).resolve()
        lessons = import_lessons(source)
        exercises = sum(lesson.exercises.count() for lesson in lessons)
        self.stdout.write(self.style.SUCCESS(f'已同步 {len(lessons)} 篇课程，当前包含 {exercises} 个代码练习。'))
