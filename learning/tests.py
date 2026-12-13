import tempfile
from pathlib import Path

from django.test import TestCase

from .content import import_lessons
from .models import Exercise, Lesson, Submission, Progress


class ContentImportTests(TestCase):
    def test_import_preserves_curated_exercise_and_infers_actual_day(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / 'Day01-20'
            folder.mkdir()
            source = folder / '06.循环结构.md'
            fence = chr(96) * 3
            source.write_text(f'## 循环结构\n\n{fence}python\nprint(1)\n{fence}\n', encoding='utf-8')
            import_lessons(root)
            lesson = Lesson.objects.get()
            self.assertEqual(lesson.day_number, 6)
            exercise = Exercise.objects.get()
            exercise.title = '已经校对的题目'
            exercise.save()
            import_lessons(root)
            exercise.refresh_from_db()
            self.assertEqual(exercise.title, '已经校对的题目')
            self.assertEqual(Exercise.objects.count(), 1)

    def test_imports_backend_specialty_lessons_as_a_course_group(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / '后端开发专题'
            folder.mkdir()
            (folder / '01.HTTP.md').write_text('# HTTP 入门\n\n请求从客户端发往服务端。\n', encoding='utf-8')
            imported = import_lessons(root)
            lesson = Lesson.objects.get()
            self.assertEqual(len(imported), 1)
            self.assertEqual(lesson.group, '后端开发专题')
            self.assertIsNone(lesson.day_number)

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from .models import Blank, TestCase as HiddenTest, RuntimeProfile
from .services import publish_exercise, build_code
from .seed import seed_extended_exercises


class PublishingTests(TestCase):
    def setUp(self):
        self.lesson = Lesson.objects.create(title='循环', slug='loop', source_path='Day01-20/06.循环结构.md', body_markdown='## 循环')
        self.exercise = Exercise.objects.create(lesson=self.lesson, title='求和', starter_code='print({{value}})', runtime_profile=RuntimeProfile.objects.create(name='Python'))
        Blank.objects.create(exercise=self.exercise, key='value', kind='expression', hint='填写参与计算的 Python 表达式。')
        HiddenTest.objects.create(exercise=self.exercise, expected_stdout='3\n')
        self.exercise.solution_answers = {'value': '1+2'}
        self.exercise.save()

    def test_published_snapshot_survives_later_edits(self):
        version = publish_exercise(self.exercise)
        self.exercise.starter_code = 'print(0)'
        self.exercise.save()
        self.assertEqual(build_code(version.snapshot, {'value': '1+2'}), 'print(1+2)')
        self.assertEqual(version.snapshot['tests'][0]['expected_stdout'], '3\n')

    def test_expression_cannot_inject_a_second_statement(self):
        version = publish_exercise(self.exercise)
        with self.assertRaises(ValueError):
            build_code(version.snapshot, {'value': '1); print(999); print(1'})

    def test_exercise_cannot_be_published_without_hints(self):
        self.exercise.blanks.update(hint='')
        with self.assertRaisesMessage(ValidationError, '请为每个代码空位填写清晰提示'):
            publish_exercise(self.exercise)

    def test_full_code_syntax_exercise_can_be_published_without_blanks(self):
        self.exercise.blanks.all().delete()
        self.exercise.starter_code = 'print(1)'
        self.exercise.test_cases.update(mode='syntax', expected_stdout='')
        self.exercise.solution_answers = {}
        self.exercise.save(update_fields=['starter_code', 'solution_answers'])
        version = publish_exercise(self.exercise)
        self.assertEqual(version.snapshot['blanks'], [])
        self.assertEqual(version.snapshot['tests'][0]['mode'], 'syntax')


class ExtendedExerciseSeedTests(TestCase):
    def test_seeds_one_syntax_module_per_later_lesson(self):
        lesson = Lesson.objects.create(
            title='文件读写', slug='files', source_path='Day21-30/21.文件读写.md',
            body_markdown='## 文件读写', day_number=21, group='Day21-30',
        )
        Exercise.objects.create(
            lesson=lesson, title='原始示例', source_reference='Day21-30/21.文件读写.md#block-1',
            starter_code='print(1)', source_code='print(1)',
            runtime_profile=RuntimeProfile.objects.create(name='Python'),
        )
        self.assertEqual(seed_extended_exercises(), 1)
        self.assertEqual(seed_extended_exercises(), 0)
        exercise = Exercise.objects.get(lesson=lesson)
        self.assertEqual(exercise.status, 'published')
        self.assertEqual(exercise.current_version.snapshot['tests'][0]['mode'], 'syntax')

import sys
from .runner import bounded_process


class OutputBoundaryTests(TestCase):
    def test_stops_large_output_without_buffering_all_of_it(self):
        result = bounded_process([sys.executable, '-c', "while True: print('x'*8192, flush=True)"], output_limit=1024)
        self.assertEqual(result.limit, 'output_limit')
        self.assertLessEqual(len(result.stdout) + len(result.stderr), 1024)

    def test_deadline_stops_hung_process(self):
        result = bounded_process([sys.executable, '-c', 'while True: pass'], timeout=0.1)
        self.assertEqual(result.limit, 'timeout')

import json
import os
from unittest import skipUnless
from unittest.mock import patch
from django.urls import reverse
from django.test import override_settings
from .runner import RunResult, run_code
from .services import claim_submission, finish_submission, queue_submission
from .content import render_markdown


class LearningFlowTests(PublishingTests):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user(username='learner', password='test-only-Password-831!')
        publish_exercise(self.exercise)
        self.exercise.refresh_from_db()

    def test_anonymous_can_read_but_must_login_to_run(self):
        response = self.client.get(reverse('lesson-detail', args=[self.lesson.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'expected_stdout')
        self.assertNotContains(response, '参考填空答案')
        self.assertEqual(self.client.post(reverse('run-exercise', args=[self.exercise.pk]), {'value': '1+2'}).status_code, 302)

    def test_run_claim_result_and_progress_survive_page_reload(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('run-exercise', args=[self.exercise.pk]), data=json.dumps({'answers': {'value': '1+2'}}), content_type='application/json')
        self.assertEqual(response.status_code, 202)
        submission = claim_submission()
        self.assertEqual(submission.status, 'running')
        self.assertIsNone(claim_submission())
        finish_submission(submission, RunResult('passed', 1, 1))
        response = self.client.get(reverse('submission-detail', args=[submission.pk]))
        self.assertEqual(response.json()['status'], 'passed')
        page = self.client.get(reverse('progress'))
        self.assertContains(page, '求和')
        self.assertContains(page, '1 / 1 已完成')
        # Another user cannot read this submission, even when authenticated.
        other = get_user_model().objects.create_user(username='other')
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('submission-detail', args=[submission.pk])).status_code, 404)

    def test_invalid_htmx_answer_is_rendered_in_place_without_execution(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('run-exercise', args=[self.exercise.pk]), {'value': '1;print(2)'}, HTTP_HX_REQUEST='true')
        self.assertContains(response, '必须是单个合法表达式')
        self.assertEqual(Submission.objects.count(), 0)

    def test_exercise_shows_instructions_and_hints_without_opening_a_details_panel(self):
        self.exercise.prompt = '补齐高亮空位。程序将使用多组输入检查结果，注意边界情况。'
        self.exercise.input_description = '输入两个整数。'
        self.exercise.output_description = '输出它们的和，并保留末尾换行。'
        self.exercise.examples = [{'input': '1 2\n', 'output': '3\n'}]
        self.exercise.save()
        self.exercise.blanks.update(hint='在表达式中把 1 和 2 相加。')
        publish_exercise(self.exercise)
        self.client.force_login(self.user)
        response = self.client.get(reverse('lesson-detail', args=[self.lesson.slug]))
        self.assertContains(response, '请编写完整 Python 程序完成“求和”任务。')
        self.assertContains(response, '在表达式中把 1 和 2 相加。')
        self.assertContains(response, '字符串文本请加引号')
        self.assertNotContains(response, '<details', html=False)
        self.assertContains(response, 'name="code"')
        self.assertContains(response, '全屏编辑')
        self.assertContains(response, '输入说明')
        self.assertContains(response, '输出说明')
        self.assertContains(response, '1 2')
        self.assertContains(response, '3')

    def test_learner_can_submit_a_fully_edited_program(self):
        self.client.force_login(self.user)
        code = 'print(20 + 22)\n'
        response = self.client.post(reverse('run-exercise', args=[self.exercise.pk]), {'code': code}, HTTP_HX_REQUEST='true')
        self.assertEqual(response.status_code, 200)
        submission = Submission.objects.get(user=self.user, exercise=self.exercise)
        self.assertEqual(submission.code, code)
        self.assertContains(response, '排队中')

    def test_polling_result_targets_itself_so_the_form_can_be_submitted_again(self):
        self.client.force_login(self.user)
        self.assertContains(
            self.client.post(reverse('run-exercise', args=[self.exercise.pk]), {'code': 'print(1)'}, HTTP_HX_REQUEST='true'),
            'hx-target="this"', html=False,
        )

    def test_preview_does_not_mark_progress(self):
        staff = get_user_model().objects.create_user(username='editor', is_staff=True)
        submission = queue_submission(staff, self.exercise, {'value': '3'}, preview=True)
        claimed = claim_submission()
        finish_submission(claimed, RunResult('passed', 1, 1))
        self.assertFalse(Progress.objects.filter(user=staff).exists())

    def test_login_signup_and_csrf_safe_logout(self):
        self.assertEqual(self.client.get(reverse('signup')).status_code, 200)
        response = self.client.post(reverse('signup'), {'username': 'new-person', 'password1': 'LearnPython-3482!', 'password2': 'LearnPython-3482!'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get(reverse('logout')).status_code, 405)
        self.assertEqual(self.client.post(reverse('logout')).status_code, 302)

    def test_reading_and_resources_reject_path_traversal(self):
        self.assertEqual(self.client.get('/resources/../manage.py').status_code, 404)
        self.assertEqual(self.client.get('/resources/.env').status_code, 404)
        response = self.client.get(reverse('lesson-list'))
        self.assertContains(response, '从这里继续')

    def test_progress_page_and_preview_templates_render(self):
        self.user.is_staff = True
        self.user.save()
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('preview-exercise', args=[self.exercise.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('progress')).status_code, 200)


class ContentSafetyTests(TestCase):
    def test_health_endpoint_checks_database_connection(self):
        response = self.client.get('/healthz/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})

    @patch('learning.views.connection.ensure_connection', side_effect=RuntimeError('database unavailable'))
    def test_health_endpoint_reports_database_failure(self, ensure_connection):
        response = self.client.get('/healthz/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'unhealthy'})

    def test_relative_assets_resolve_and_raw_html_cannot_execute(self):
        rendered = render_markdown('<img src="res/example.png" onerror="alert(1)">\n\n<script>alert(2)</script>\n\n[下一课](07.循环.md)', 'Day01-20/06.循环.md')
        self.assertIn('/resources/Day01-20/res/example.png', rendered)
        self.assertIn('/source/Day01-20/', rendered)
        self.assertNotIn('onerror', rendered)
        self.assertNotIn('<script', rendered)


class RunnerPrivacyTests(TestCase):
    def test_syntax_check_does_not_start_a_container(self):
        with patch('learning.runner.execute_container') as execute:
            result = run_code('print(1)', {'runtime': {}, 'tests': [{'mode': 'syntax'}]})
        self.assertEqual(result.status, 'passed')
        self.assertEqual(result.passed_count, 1)
        execute.assert_not_called()

    def test_syntax_check_reports_invalid_code(self):
        result = run_code('if:', {'runtime': {}, 'tests': [{'mode': 'syntax'}]})
        self.assertEqual(result.status, 'syntax_error')
        self.assertEqual(result.passed_count, 0)

    @patch('learning.runner.execute_container')
    def test_hidden_output_and_expected_values_are_not_returned(self, execute):
        execute.return_value = (RunResult('passed', stdout='private-input\n'), None)
        result = run_code('print(input())', {'runtime': {}, 'tests': [{'mode': 'script', 'expected_stdout': 'private-expected\n'}]})
        self.assertEqual(result.status, 'failed')
        self.assertNotIn('private', json.dumps(result.__dict__))

    @patch('learning.runner.execute_container')
    def test_timeout_status_is_preserved(self, execute):
        execute.return_value = (RunResult('timeout', diagnostics=[{'message': '程序运行超时。'}]), None)
        result = run_code('while True: pass', {'runtime': {}, 'tests': [{'mode': 'script', 'expected_stdout': ''}]})
        self.assertEqual(result.status, 'timeout')


@skipUnless(os.environ.get('RUN_DOCKER_TESTS') == '1', 'Set RUN_DOCKER_TESTS=1 to run real Docker integration tests')
class DockerIntegrationTests(TestCase):
    runtime = {'docker_image': 'python:3.13-slim', 'timeout_seconds': 5, 'memory_limit': '256m', 'output_limit': 4096, 'python_version': '3.13'}

    def check(self, code, case, expected_status, runtime=None):
        result = run_code(code, {'runtime': runtime or self.runtime, 'tests': [case]})
        self.assertEqual(result.status, expected_status, result.diagnostics)
        return result

    def test_script_input_output_and_wrong_answer(self):
        case = {'mode': 'script', 'stdin': '4\n', 'expected_stdout': '8\n'}
        self.check('print(int(input()) * 2)', case, 'passed')
        self.check('print(0)', case, 'failed')

    def test_function_and_trusted_script(self):
        self.check('def add(a,b): return a+b', {'mode': 'function', 'function_name': 'add', 'args': [2, 3], 'kwargs': {}, 'expected_value': 5}, 'passed')
        self.check('class Dog:\n    sound = "汪"', {'mode': 'trusted', 'test_script': 'assert student.Dog.sound == "汪"'}, 'passed')

    def test_timeout_output_limit_and_cleanup(self):
        runtime = {**self.runtime, 'timeout_seconds': 1}
        self.check('while True: pass', {'mode': 'script', 'expected_stdout': ''}, 'timeout', runtime)
        self.check('while True: print("x"*8192)', {'mode': 'script', 'expected_stdout': ''}, 'output_limit')

    def test_non_root_network_and_filesystem_isolation(self):
        code = 'import os, socket\nassert os.getuid() != 0\ntry:\n open("/etc/study-write", "w")\n raise AssertionError("writable")\nexcept PermissionError: pass\nexcept OSError: pass\ntry:\n socket.create_connection(("1.1.1.1",80), timeout=.2)\n raise AssertionError("network")\nexcept OSError: pass\nprint("isolated")'
        self.check(code, {'mode': 'script', 'expected_stdout': 'isolated\n'}, 'passed')

    def test_all_seeded_reference_answers(self):
        from .seed import EXAMPLES
        for day, title, template, blanks, cases in EXAMPLES:
            snapshot = {'starter_code': template, 'blanks': [{'key': key, 'kind': kind, 'max_length': 200} for key, kind, _, _ in blanks]}
            code = build_code(snapshot, {key: answer for key, _, _, answer in blanks})
            tests = [{'mode': 'script', 'stdin': stdin, 'expected_stdout': stdout} for stdin, stdout in cases]
            result = run_code(code, {'runtime': self.runtime, 'tests': tests})
            self.assertEqual(result.status, 'passed', (title, result.diagnostics))
