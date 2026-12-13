import ast
import hashlib
import posixpath
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import bleach
import markdown
from django.db import transaction

from .models import Exercise, Lesson, RuntimeProfile, stable_slug

GROUPS = ['Day01-20', 'Day21-30', 'Day31-35', 'Day36-45', 'Day46-60', 'Day61-65', 'Day66-80', 'Day81-90', 'Day91-100', '后端开发专题', '番外篇', '公开课']
FENCE = chr(96) * 3
FENCE_PATTERN = re.compile(r'^' + FENCE + r'([^\n]*)\n(.*?)^' + FENCE + r'[ \t]*$', re.M | re.S)
TITLE_PATTERN = re.compile(r'^#{1,2}\s+(.+?)\s*$', re.M)
TAGS = set(bleach.sanitizer.ALLOWED_TAGS) | {'p', 'br', 'pre', 'code', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'img', 'table', 'thead', 'tbody', 'tr', 'td', 'th', 'div', 'span', 'sup', 'sub', 'del'}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def lesson_title(text, path):
    match = TITLE_PATTERN.search(text)
    return (match.group(1).strip() if match else path.stem)[:200]


def day_number_for(path):
    if not path.parts[0].startswith('Day'):
        return None
    match = re.match(r'(\d+)', path.stem)
    return int(match.group(1)) if match else None


class ResourceRewriter(HTMLParser):
    def __init__(self, source_path):
        super().__init__(convert_charrefs=False)
        self.source_path = source_path
        self.parts = []

    def handle_starttag(self, tag, attrs):
        from html import escape
        cleaned = []
        for name, value in attrs:
            if name in {'src', 'href'} and value:
                parsed = urlsplit(value)
                if not parsed.scheme and not parsed.netloc and parsed.path and not value.startswith('/'):
                    target = posixpath.normpath(posixpath.join(posixpath.dirname(self.source_path), unquote(parsed.path)))
                    if target.startswith('../') or target == '..':
                        continue
                    if target.endswith('.md'):
                        value = '/source/' + quote(target, safe='/') + '/'
                    else:
                        value = '/resources/' + quote(target, safe='/')
                    if parsed.fragment:
                        value += '#' + quote(parsed.fragment)
            cleaned.append(f' {name}="{escape(value or "", quote=True)}"')
        self.parts.append(f'<{tag}{"".join(cleaned)}>')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        self.parts.append(f'</{tag}>')

    def handle_data(self, data):
        self.parts.append(data)

    def handle_entityref(self, name):
        self.parts.append(f'&{name};')

    def handle_charref(self, name):
        self.parts.append(f'&#{name};')


def render_markdown(text, source_path=''):
    html = markdown.markdown(text, extensions=['fenced_code', 'tables', 'toc'])
    html = bleach.clean(html, tags=TAGS, attributes={'*': ['id', 'class'], 'a': ['href', 'title'], 'img': ['src', 'alt', 'title']}, protocols=['http', 'https', 'mailto'], strip=True)
    parser = ResourceRewriter(source_path)
    parser.feed(html)
    return ''.join(parser.parts)


def python_blocks(text):
    for index, match in enumerate(FENCE_PATTERN.finditer(text), 1):
        language, code = match.group(1).strip().lower(), match.group(2).strip('\n')
        if language not in {'python', 'py', ''} or not code or code.startswith('>>>'):
            continue
        try:
            ast.parse(code)
        except SyntaxError:
            continue
        yield index, code


@transaction.atomic
def import_lessons(source_root):
    source_root = Path(source_root).resolve()
    runtime, _ = RuntimeProfile.objects.get_or_create(name='Python 标准库')
    imported = []
    for group_index, group in enumerate(GROUPS):
        folder = source_root / group
        if not folder.is_dir():
            continue
        paths = sorted(folder.rglob('*.md')) if group in {'番外篇', '公开课'} else sorted(folder.glob('*.md'))
        for path in paths:
            if path.is_symlink():
                continue
            relative = path.relative_to(source_root)
            source_path = relative.as_posix()
            text = path.read_text(encoding='utf-8-sig')
            title = lesson_title(text, path)
            day = day_number_for(relative)
            lesson, created = Lesson.objects.get_or_create(source_path=source_path, defaults={
                'title': title, 'slug': stable_slug(source_path, title), 'body_markdown': text,
                'source_hash': digest(text), 'day_number': day, 'group': group,
                'sort_order': (day or 200 + group_index) * 1000,
            })
            if not created and lesson.source_hash != digest(text):
                lesson.title, lesson.body_markdown, lesson.source_hash = title, text, digest(text)
                lesson.save()
            for index, code in python_blocks(text):
                ref = f'{source_path}#block-{index}'
                exercise, new = Exercise.objects.get_or_create(source_reference=ref, defaults={
                    'title': f'{title[:170]} · 示例 {index}', 'lesson': lesson,
                    'starter_code': code, 'source_code': code, 'source_hash': digest(code),
                    'prompt': '根据课文补全代码。此题尚待管理员配置空位与测试。',
                    'runtime_profile': runtime, 'sort_order': index, 'anchor_index': index,
                })
                if not new and exercise.source_hash != digest(code):
                    exercise.source_code, exercise.source_hash = code, digest(code)
                    exercise.review_needed = True
                    exercise.save(update_fields=['source_code', 'source_hash', 'review_needed', 'updated_at'])
            imported.append(lesson)
    return imported
