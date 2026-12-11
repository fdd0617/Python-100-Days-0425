import ast
import re
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from .models import Exercise, ExerciseVersion, Progress, Submission, validate_answer

PLACEHOLDER = re.compile(r'{{([a-zA-Z0-9_-]+)}}')


def build_code(snapshot, answers):
    if len(snapshot['starter_code'].encode('utf-8')) > 65536:
        raise ValueError('题目代码模板不得超过 64 KB。')
    if not isinstance(answers, dict):
        raise ValueError('answers 必须是空位名到代码文本的对象。')
    definitions = {blank['key']: blank for blank in snapshot['blanks']}
    if set(answers) != set(definitions):
        raise ValueError('请填写所有空位，不要提交额外字段。')
    values = {key: validate_answer(blank, answers[key]) for key, blank in definitions.items()}
    return PLACEHOLDER.sub(lambda match: values[match.group(1)], snapshot['starter_code'])


def create_version(exercise):
    blanks = [blank.definition() for blank in exercise.blanks.all()]
    keys = [blank['key'] for blank in blanks]
    placeholders = set(PLACEHOLDER.findall(exercise.starter_code))
    if blanks and placeholders != set(keys):
        raise ValidationError('代码模板中的 {{空位名}} 必须与下方空位配置一致，至少一个空位。')
    if not blanks and placeholders:
        raise ValidationError('代码模板包含未配置的空位，请先补充空位配置。')
    if any(not blank['hint'].strip() for blank in blanks):
        raise ValidationError('请为每个代码空位填写清晰提示后再发布。')
    tests = list(exercise.test_cases.all())
    if not tests or len(tests) > 20:
        raise ValidationError('请配置 1–20 个隐藏测试。')
    if not exercise.runtime_profile or not exercise.runtime_profile.enabled:
        raise ValidationError('请选择已启用的运行环境。')
    exercise.runtime_profile.full_clean()
    for test in tests:
        test.full_clean()
    if not blanks and any(test.mode != 'syntax' for test in tests):
        raise ValidationError('完整代码练习只能使用语法检查，输入输出题请配置代码空位。')
    runtime = exercise.runtime_profile
    snapshot = {
        'prompt': exercise.prompt,
        'input_description': exercise.input_description,
        'output_description': exercise.output_description,
        'examples': exercise.examples,
        'starter_code': exercise.starter_code, 'blanks': blanks,
        'tests': [test.definition() for test in tests],
        'runtime': {key: getattr(runtime, key) for key in ('docker_image', 'python_version', 'timeout_seconds', 'memory_limit', 'output_limit')},
    }
    try:
        code = build_code(snapshot, exercise.solution_answers)
        ast.parse(code)
    except (ValueError, SyntaxError) as exc:
        raise ValidationError(f'参考填空答案无效：{exc}') from exc
    latest = exercise.versions.aggregate(value=Max('version'))['value'] or 0
    return ExerciseVersion.objects.create(exercise=exercise, version=latest + 1, snapshot=snapshot)


@transaction.atomic
def publish_exercise(exercise):
    exercise = Exercise.objects.select_for_update().get(pk=exercise.pk)
    version = create_version(exercise)
    exercise.current_version, exercise.status = version, 'published'
    exercise.save(update_fields=['current_version', 'status', 'updated_at'])
    return version


def queue_submission(user, exercise, answers=None, *, code=None, preview=False):
    with transaction.atomic():
        if preview:
            exercise = Exercise.objects.select_for_update().get(pk=exercise.pk)
            version = create_version(exercise)
        else:
            version = exercise.current_version
            if exercise.status != 'published' or not version:
                raise ValueError('题目尚未发布。')
        if code is None:
            code = build_code(version.snapshot, answers)
        elif not isinstance(code, str) or not code.strip() or len(code.encode('utf-8')) > 65536:
            raise ValueError('请填写代码，且代码不得超过 64 KB。')
        answers = answers or {}
        submission = Submission(user=user, exercise=exercise, exercise_version=version, answers=answers, code=code, is_preview=preview)
        try:
            ast.parse(code)
        except SyntaxError as exc:
            submission.status = 'syntax_error'
            submission.diagnostics = [{'type': 'syntax_error', 'message': f'第 {exc.lineno} 行：{exc.msg}'}]
            submission.finished_at = timezone.now()
        submission.save()
        return submission


def claim_submission():
    # Conditional UPDATE claims exactly one item even with multiple worker processes.
    for candidate in Submission.objects.filter(status='queued').order_by('id').values_list('id', flat=True)[:20]:
        changed = Submission.objects.filter(pk=candidate, status='queued').update(status='running', started_at=timezone.now())
        if changed:
            return Submission.objects.select_related('exercise_version', 'exercise').get(pk=candidate)
    return None


def finish_submission(submission, result):
    from .runner import RunResult
    if not isinstance(result, RunResult):
        raise TypeError('Invalid runner result')
    with transaction.atomic():
        changed = Submission.objects.filter(pk=submission.pk, status='running').update(
            status=result.status, passed_count=result.passed_count, total_count=result.total_count,
            diagnostics=result.diagnostics, stdout=result.stdout, stderr=result.stderr, finished_at=timezone.now(),
        )
        if changed and result.status == 'passed' and not submission.is_preview:
            Progress.objects.update_or_create(user=submission.user, exercise=submission.exercise, defaults={'completed': True})


def recover_stale_submissions():
    # 20 cases * 30s + Docker control overhead; a crashed worker must not leave tasks running forever.
    return Submission.objects.filter(status='running', started_at__lt=timezone.now() - timedelta(minutes=20)).update(
        status='runner_error', diagnostics=[{'type': 'runner_error', 'message': '运行任务中断，请重新提交。'}], finished_at=timezone.now(),
    )
