import ast
import hashlib
import keyword
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.text import slugify


class Lesson(models.Model):
    title = models.CharField('标题', max_length=200)
    slug = models.SlugField(max_length=120, unique=True, allow_unicode=True)
    day_number = models.PositiveIntegerField('天数', null=True, blank=True)
    group = models.CharField('分组', max_length=100, blank=True)
    source_path = models.CharField('来源文件', max_length=500, unique=True)
    source_hash = models.CharField(max_length=64, blank=True)
    body_markdown = models.TextField('Markdown 正文')
    body_html = models.TextField(blank=True)
    is_published = models.BooleanField('已发布', default=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['sort_order', 'source_path']
        verbose_name = '课程'
        verbose_name_plural = '课程'

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        from .content import render_markdown
        self.body_html = render_markdown(self.body_markdown, self.source_path)
        super().save(*args, **kwargs)


class RuntimeProfile(models.Model):
    name = models.CharField('名称', max_length=100, unique=True)
    python_version = models.CharField('Python 版本', max_length=30, default='3.13')
    docker_image = models.CharField('已预装依赖的 Docker 镜像', max_length=200, default='python:3.13-slim')
    timeout_seconds = models.PositiveIntegerField('每用例秒数', default=5)
    memory_limit = models.CharField('内存限制', max_length=20, default='256m')
    output_limit = models.PositiveIntegerField('总输出字节', default=65536)
    enabled = models.BooleanField('启用', default=True)

    def __str__(self):
        return self.name

    def clean(self):
        if not 1 <= self.timeout_seconds <= 30 or not 1024 <= self.output_limit <= 1048576:
            raise ValidationError('运行时限为 1–30 秒，输出限制为 1KB–1MB。')
        match = re.fullmatch(r'([1-9][0-9]*)(m|g)', self.memory_limit)
        memory_mb = int(match.group(1)) * (1024 if match and match.group(2) == 'g' else 1) if match else 0
        if not 16 <= memory_mb <= 1024:
            raise ValidationError('内存限制需在 16m 到 1g 之间。')


class Exercise(models.Model):
    STATUS_CHOICES = [('draft', '草稿'), ('published', '已发布'), ('archived', '已下线')]
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='exercises')
    title = models.CharField('标题', max_length=200)
    slug = models.SlugField(max_length=140, unique=True, allow_unicode=True, blank=True)
    prompt = models.TextField('题干', blank=True)
    input_description = models.TextField('输入说明', blank=True)
    output_description = models.TextField('输出说明', blank=True)
    examples = models.JSONField('公开示例', default=list, blank=True)
    starter_code = models.TextField('代码模板', help_text='空位写成 {{blank_1}}。在下方配置同名空位。')
    solution_answers = models.JSONField('参考填空答案', default=dict, blank=True)
    runtime_profile = models.ForeignKey(RuntimeProfile, null=True, blank=True, on_delete=models.PROTECT)
    status = models.CharField('状态', max_length=20, choices=STATUS_CHOICES, default='draft')
    source_reference = models.CharField(max_length=500, null=True, blank=True, unique=True)
    source_code = models.TextField('原始代码（只作参考）', blank=True)
    source_hash = models.CharField(max_length=64, blank=True)
    review_needed = models.BooleanField('来源变化待复核', default=False)
    sort_order = models.PositiveIntegerField(default=0)
    anchor_index = models.PositiveIntegerField('课文中 Python 代码块序号', default=0)
    current_version = models.ForeignKey('ExerciseVersion', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['sort_order', 'id']
        verbose_name = '填空题'
        verbose_name_plural = '填空题'

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            import uuid
            self.slug = stable_slug(str(uuid.uuid4()), self.title)
        super().save(*args, **kwargs)


class Blank(models.Model):
    KIND_CHOICES = [('identifier', '标识符'), ('keyword', '关键字'), ('expression', '表达式')]
    exercise = models.ForeignKey(Exercise, on_delete=models.CASCADE, related_name='blanks')
    key = models.SlugField('空位名', max_length=50)
    kind = models.CharField('类型', max_length=20, choices=KIND_CHOICES, default='expression')
    hint = models.CharField('提示', max_length=200, blank=True)
    default_value = models.CharField('初始值', max_length=200, blank=True)
    max_length = models.PositiveIntegerField('最大长度', default=200)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['exercise', 'key'], name='unique_exercise_blank')]
        ordering = ['sort_order', 'id']

    def definition(self):
        return {name: getattr(self, name) for name in ('key', 'kind', 'hint', 'default_value', 'max_length')}

    def clean(self):
        if not 1 <= self.max_length <= 2000:
            raise ValidationError('空位长度必须在 1 到 2000 个字符之间。')
        if self.key and not self.key.replace('-', '_').isidentifier():
            raise ValidationError('空位名必须是 Python 标识符。')


class TestCase(models.Model):
    MODE_CHOICES = [('script', '标准输入/输出'), ('function', '函数返回值'), ('trusted', '可信测试脚本'), ('syntax', '语法检查')]
    exercise = models.ForeignKey(Exercise, on_delete=models.CASCADE, related_name='test_cases')
    mode = models.CharField('模式', max_length=20, choices=MODE_CHOICES, default='script')
    stdin = models.TextField('标准输入', blank=True)
    expected_stdout = models.TextField('预期输出（精确比较，含末尾换行）', blank=True)
    function_name = models.CharField('函数名', max_length=100, blank=True)
    args = models.JSONField('位置参数', default=list, blank=True)
    kwargs = models.JSONField('关键字参数', default=dict, blank=True)
    expected_value = models.JSONField('预期返回值', null=True, blank=True)
    test_script = models.TextField('可信测试脚本（assert）', blank=True, help_text='代码中的定义放在 student 模块中；不会向学习者返回脚本、输出或 traceback。')
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'id']
        verbose_name = '隐藏测试'
        verbose_name_plural = '隐藏测试'

    def definition(self):
        return {name: getattr(self, name) for name in ('mode', 'stdin', 'expected_stdout', 'function_name', 'args', 'kwargs', 'expected_value', 'test_script')}

    def clean(self):
        if len(self.stdin) > 65536 or len(self.expected_stdout) > 65536 or len(self.test_script) > 65536:
            raise ValidationError('单个隐藏测试内容不得超过 64 KB。')
        if len(str(self.args)) + len(str(self.kwargs)) > 65536:
            raise ValidationError('函数测试参数不得超过 64 KB。')
        if self.mode == 'function' and (not self.function_name.isidentifier() or not isinstance(self.args, list) or not isinstance(self.kwargs, dict)):
            raise ValidationError('函数题需要合法函数名、列表 args 和对象 kwargs。')
        if self.mode == 'trusted':
            try:
                ast.parse(self.test_script)
            except SyntaxError as exc:
                raise ValidationError('测试脚本存在语法错误。') from exc
            if not self.test_script.strip():
                raise ValidationError('请提供可信测试脚本。')


class ExerciseVersion(models.Model):
    exercise = models.ForeignKey(Exercise, on_delete=models.CASCADE, related_name='versions')
    version = models.PositiveIntegerField()
    snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['exercise', 'version'], name='unique_exercise_version')]

    def __str__(self):
        return f'{self.exercise} · v{self.version}'

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError('已发布版本不可修改，请重新发布题目。')
        super().save(*args, **kwargs)


class Submission(models.Model):
    STATUS_CHOICES = [(s, label) for s, label in [
        ('queued', '排队中'), ('running', '运行中'), ('passed', '通过'), ('failed', '未通过'),
        ('syntax_error', '语法错误'), ('runtime_error', '运行错误'), ('timeout', '超时'),
        ('output_limit', '输出过大'), ('unsupported', '暂不支持'), ('runner_error', '运行服务错误')]]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='submissions')
    exercise = models.ForeignKey(Exercise, on_delete=models.PROTECT, related_name='submissions')
    exercise_version = models.ForeignKey(ExerciseVersion, on_delete=models.PROTECT)
    answers = models.JSONField(default=dict)
    code = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='queued', db_index=True)
    passed_count = models.PositiveIntegerField(default=0)
    total_count = models.PositiveIntegerField(default=0)
    diagnostics = models.JSONField(default=list, blank=True)
    stdout = models.TextField(blank=True)
    stderr = models.TextField(blank=True)
    is_preview = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-id']


class Progress(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='progress')
    exercise = models.ForeignKey(Exercise, on_delete=models.CASCADE)
    completed = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'exercise'], name='unique_user_exercise_progress')]


def validate_answer(blank, value):
    if not isinstance(value, str) or len(value) > blank['max_length'] or any(c in value for c in '\n\r\x00'):
        raise ValueError(f"{blank['key']} 需要填写不超过 {blank['max_length']} 字的单行代码。")
    value = value.strip()
    if not value:
        raise ValueError(f"请填写空位 {blank['key']}。")
    if blank['kind'] == 'identifier' and (not value.isidentifier() or keyword.iskeyword(value)):
        raise ValueError(f"{blank['key']} 必须是合法标识符。")
    if blank['kind'] == 'keyword' and not keyword.iskeyword(value):
        raise ValueError(f"{blank['key']} 必须是 Python 关键字。")
    if blank['kind'] == 'expression':
        try:
            ast.parse(value, mode='eval')
        except SyntaxError as exc:
            raise ValueError(f"{blank['key']} 必须是单个合法表达式。") from exc
    return value


def stable_slug(source_path, title):
    base = slugify(title, allow_unicode=True) or 'lesson'
    digest = hashlib.sha256(source_path.encode('utf-8')).hexdigest()[:10]
    return f'{base[:90]}-{digest}'
