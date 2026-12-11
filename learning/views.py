import json
import re
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Count, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .content import FENCE_PATTERN, GROUPS, render_markdown
from .models import Exercise, Lesson, Progress, Submission
from .services import PLACEHOLDER, queue_submission


def healthz(request):
    """轻量健康检查，供宝塔/Docker 判断 Web 和数据库是否可用。"""
    try:
        connection.ensure_connection()
    except Exception:
        return JsonResponse({'status': 'unhealthy'}, status=503)
    return JsonResponse({'status': 'ok'})


def lesson_list(request):
    lessons = Lesson.objects.filter(is_published=True).annotate(published_count=Count('exercises', filter=Q(exercises__status='published', exercises__current_version__isnull=False))).order_by('sort_order', 'source_path')
    query, group = request.GET.get('q', '').strip(), request.GET.get('group', '')
    if query:
        lessons = lessons.filter(Q(title__icontains=query) | Q(body_markdown__icontains=query))
    if group in GROUPS:
        lessons = lessons.filter(group=group)
    page = Paginator(lessons, 18).get_page(request.GET.get('page'))
    complete = set()
    if request.user.is_authenticated:
        complete = set(Progress.objects.filter(user=request.user, completed=True).values_list('exercise_id', flat=True))
    cards = []
    for lesson in page:
        ids = set(lesson.exercises.filter(status='published', current_version__isnull=False).values_list('id', flat=True))
        done = len(ids & complete)
        cards.append({'lesson': lesson, 'done': done, 'percent': round(done / len(ids) * 100) if ids else 0})
    return render(request, 'learning/lesson_list.html', {
        'cards': cards, 'page': page, 'groups': GROUPS, 'selected_group': group, 'query': query,
        'lesson_count': Lesson.objects.filter(is_published=True).count(),
        'exercise_count': Exercise.objects.filter(status='published', current_version__isnull=False, lesson__is_published=True).count(),
        'completed_count': len(complete),
    })


def code_parts(snapshot, answers=None):
    definitions = {item['key']: item for item in snapshot['blanks']}
    parts, cursor = [], 0
    for match in PLACEHOLDER.finditer(snapshot['starter_code']):
        parts.append({'text': snapshot['starter_code'][cursor:match.start()]})
        blank = dict(definitions[match.group(1)])
        blank['value'] = (answers or {}).get(blank['key'], blank.get('default_value', ''))
        parts.append({'blank': blank})
        cursor = match.end()
    parts.append({'text': snapshot['starter_code'][cursor:]})
    return parts


def exercise_card(exercise, *, preview=False):
    snapshot = exercise.current_version.snapshot if exercise.current_version and not preview else {
        'prompt': exercise.prompt,
        'starter_code': exercise.starter_code, 'blanks': [b.definition() for b in exercise.blanks.all()],
    }
    try:
        parts = code_parts(snapshot)
    except KeyError:
        parts = [{'text': '模板与空位不匹配，请先在后台修正。'}]
    initial_code = PLACEHOLDER.sub('...', snapshot['starter_code'])
    prompt = snapshot.get('prompt') or exercise.prompt or ''
    if not prompt or prompt.startswith('补齐高亮空位。'):
        prompt = f'请编写完整 Python 程序完成“{exercise.title}”任务。结合下方提示和课程内容实现，再运行检测验证。'
    syntax_only = bool(snapshot.get('tests')) and not snapshot.get('blanks') and all(test.get('mode') == 'syntax' for test in snapshot['tests'])
    input_description = snapshot.get('input_description') or ('本模块不执行程序输入，仅检查 Python 语法。' if syntax_only else '程序从标准输入读取数据，具体输入内容请参考下方示例。')
    output_description = snapshot.get('output_description') or ('本模块只检查语法，不比较程序输出。' if syntax_only else '输出必须与要求完全一致，包括大小写、标点、空格和换行；不要输出额外提示文字。')
    examples = snapshot.get('examples') or []
    return {
        'exercise': exercise, 'parts': parts, 'code': initial_code,
        'prompt': prompt,
        'hints': [blank for blank in snapshot.get('blanks', []) if blank.get('hint')],
        'has_expression_hint': any(blank.get('kind') == 'expression' for blank in snapshot.get('blanks', [])),
        'input_description': input_description, 'output_description': output_description, 'examples': examples,
        'syntax_only': syntax_only,
        'preview': preview,
    }


def lesson_detail(request, slug):
    lesson = get_object_or_404(Lesson, slug=slug, is_published=True)
    exercises = list(lesson.exercises.filter(status='published', current_version__isnull=False).select_related('current_version').prefetch_related('blanks'))
    by_anchor = defaultdict(list)
    for exercise in exercises:
        by_anchor[exercise.anchor_index].append(exercise_card(exercise))
    sections, cursor = [], 0
    for index, match in enumerate(FENCE_PATTERN.finditer(lesson.body_markdown), 1):
        sections.append({'html': render_markdown(lesson.body_markdown[cursor:match.end()], lesson.source_path), 'cards': by_anchor.pop(index, [])})
        cursor = match.end()
    sections.append({'html': render_markdown(lesson.body_markdown[cursor:], lesson.source_path), 'cards': [card for cards in by_anchor.values() for card in cards]})
    navigation = Lesson.objects.filter(is_published=True, group=lesson.group)
    complete = set()
    history = []
    if request.user.is_authenticated:
        complete = set(Progress.objects.filter(user=request.user, completed=True, exercise__lesson=lesson).values_list('exercise_id', flat=True))
        history = Submission.objects.filter(user=request.user, exercise__lesson=lesson, is_preview=False).select_related('exercise')[:5]
    return render(request, 'learning/lesson_detail.html', {
        'lesson': lesson, 'sections': sections, 'navigation': navigation, 'exercise_total': len(exercises),
        'completed': len(complete), 'completed_ids': complete, 'history': history,
        'percent': round(len(complete) / len(exercises) * 100) if exercises else 0,
    })


def source_redirect(request, source_path):
    lesson = get_object_or_404(Lesson, source_path=source_path, is_published=True)
    return redirect('lesson-detail', slug=lesson.slug)


def resource(request, resource_path):
    root = Path(settings.CURRICULUM_ROOT).resolve()
    path = (root / resource_path).resolve()
    allowed_suffixes = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg', '.ico', '.pdf'}
    if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in allowed_suffixes:
        raise Http404
    response = FileResponse(path.open('rb'))
    response['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def signup(request):
    if not settings.ALLOW_REGISTRATION:
        raise Http404
    if request.user.is_authenticated:
        return redirect('lesson-list')
    form = UserCreationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect('lesson-list')
    return render(request, 'registration/signup.html', {'form': form})


def _submission_input(request):
    if request.content_type == 'application/json':
        try:
            data = json.loads(request.body)
            if not isinstance(data, dict):
                raise ValueError
            if 'code' in data:
                return {}, data['code']
            return data.get('answers'), None
        except (ValueError, UnicodeDecodeError):
            raise ValueError('请提交有效的 JSON。')
    if 'code' in request.POST:
        return {}, request.POST.get('code')
    return {key: request.POST.getlist(key)[-1] for key in request.POST if key != 'csrfmiddlewaretoken'}, None


def _error(request, message, status=400):
    payload = {'status': 'validation_error', 'diagnostics': [{'type': 'validation', 'message': str(message)}]}
    if request.headers.get('HX-Request'):
        return render(request, 'learning/submission_result.html', {'result': payload, 'pending': False}, status=200)
    return JsonResponse(payload, status=status)


@login_required
@require_POST
def run_exercise(request, exercise_id):
    exercise = get_object_or_404(Exercise.objects.select_related('current_version'), pk=exercise_id, status='published', current_version__isnull=False, lesson__is_published=True)
    if Submission.objects.filter(user=request.user, status__in=['queued', 'running']).count() >= 3:
        return _error(request, '最多同时运行 3 个任务，请等待已有任务完成。', 429)
    try:
        answers, code = _submission_input(request)
        submission = queue_submission(request.user, exercise, answers, code=code)
    except (ValueError, ValidationError) as exc:
        return _error(request, str(exc))
    return submission_detail(request, submission.pk, created=True)


def submission_payload(submission):
    return {
        'submission_id': submission.pk, 'status': submission.status, 'status_label': submission.get_status_display(),
        'passed': submission.passed_count, 'total': submission.total_count, 'diagnostics': submission.diagnostics,
        'stdout': submission.stdout, 'stderr': submission.stderr,
    }


@login_required
def submission_detail(request, submission_id, created=False):
    submission = get_object_or_404(Submission, pk=submission_id, user=request.user)
    payload = submission_payload(submission)
    pending = submission.status in {'queued', 'running'}
    if request.headers.get('HX-Request'):
        return render(request, 'learning/submission_result.html', {'result': payload, 'submission': submission, 'pending': pending})
    if request.headers.get('Accept', '').startswith('text/html'):
        return render(request, 'learning/submission_detail.html', {'result': payload, 'submission': submission, 'pending': pending, 'parts': code_parts(submission.exercise_version.snapshot, submission.answers)})
    return JsonResponse(payload, status=202 if pending else 200)


@login_required
def progress_page(request):
    rows = []
    complete_ids = set(Progress.objects.filter(user=request.user, completed=True).values_list('exercise_id', flat=True))
    for lesson in Lesson.objects.filter(is_published=True).prefetch_related('exercises'):
        exercises = [e for e in lesson.exercises.all() if e.status == 'published' and e.current_version_id]
        if exercises:
            count = sum(e.pk in complete_ids for e in exercises)
            rows.append({'lesson': lesson, 'done': count, 'total': len(exercises), 'percent': round(count / len(exercises) * 100)})
    history = Paginator(Submission.objects.filter(user=request.user, is_preview=False).select_related('exercise'), 15).get_page(request.GET.get('page'))
    return render(request, 'learning/progress.html', {'rows': rows, 'history': history, 'completed_count': len(complete_ids)})


@user_passes_test(lambda u: u.is_active and u.is_staff)
def preview_exercise(request, exercise_id):
    exercise = get_object_or_404(Exercise.objects.prefetch_related('blanks'), pk=exercise_id)
    if request.method == 'POST':
        try:
            answers, code = _submission_input(request)
            submission = queue_submission(request.user, exercise, answers, code=code, preview=True)
            return submission_detail(request, submission.pk, created=True)
        except (ValidationError, ValueError) as exc:
            return _error(request, str(exc))
    return render(request, 'learning/preview.html', {'card': exercise_card(exercise, preview=True)})
