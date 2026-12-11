import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from learning.runner import RunResult, run_code
from learning.services import claim_submission, finish_submission, recover_stale_submissions


class Command(BaseCommand):
    help = '启动独立 Docker 判题 worker（Web 服务不需要 Docker socket）。'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='处理一条任务后退出')

    def handle(self, *args, **options):
        self.stdout.write('判题 worker 已启动。Ctrl+C 停止。')
        try:
            while True:
                close_old_connections()
                recover_stale_submissions()
                submission = claim_submission()
                if submission:
                    try:
                        result = run_code(submission.code, submission.exercise_version.snapshot)
                    except Exception:
                        logging.getLogger(__name__).exception('Submission %s failed', submission.pk)
                        result = RunResult('runner_error', diagnostics=[{'type': 'runner_error', 'message': '运行任务异常，请重新提交。'}])
                    finish_submission(submission, result)
                    self.stdout.write(f'任务 {submission.pk}: {result.status}')
                if options['once']:
                    return
                if not submission:
                    time.sleep(1)
        except KeyboardInterrupt:
            self.stdout.write('worker 已停止。')
