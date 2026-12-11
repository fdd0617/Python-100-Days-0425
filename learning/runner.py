"""Docker-only execution. Web processes never call this module's executor."""
import json
import ast
import logging
import os
import selectors
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass


@dataclass
class RunResult:
    status: str
    passed_count: int = 0
    total_count: int = 0
    diagnostics: list = None
    stdout: str = ''
    stderr: str = ''

    def __post_init__(self):
        if self.diagnostics is None:
            self.diagnostics = []


@dataclass
class ProcessResult:
    returncode: int
    stdout: str
    stderr: str
    limit: str = ''


def bounded_process(command, stdin='', timeout=5, output_limit=65536):
    """Drain both pipes concurrently, stop before buffering unbounded guest output."""
    stdout, stderr = bytearray(), bytearray()
    started = time.monotonic()
    with tempfile.TemporaryFile() as input_file:
        input_file.write(stdin.encode('utf-8'))
        input_file.seek(0)
        with subprocess.Popen(command, stdin=input_file, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            limit = ''
            with selectors.DefaultSelector() as selector:
                for stream, target in [(process.stdout, stdout), (process.stderr, stderr)]:
                    os.set_blocking(stream.fileno(), False)
                    selector.register(stream, selectors.EVENT_READ, target)
                while selector.get_map():
                    remaining = timeout - (time.monotonic() - started)
                    if remaining <= 0:
                        limit = 'timeout'
                        break
                    for key, _ in selector.select(min(remaining, 0.1)):
                        data = os.read(key.fileobj.fileno(), 8192)
                        if not data:
                            selector.unregister(key.fileobj)
                            continue
                        capacity = output_limit - len(stdout) - len(stderr)
                        key.data.extend(data[:max(0, capacity)])
                        if len(data) > capacity:
                            limit = 'output_limit'
                            break
                    if limit:
                        break
            if limit:
                process.kill()
            try:
                process.wait(timeout=max(0.1, timeout - (time.monotonic() - started)))
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                limit = 'timeout'
            return ProcessResult(process.returncode, stdout.decode('utf-8', errors='replace'), stderr.decode('utf-8', errors='replace'), limit)


def _control(command, **kwargs):
    # Only Docker control-plane output, never guest program output.
    return subprocess.run(command, capture_output=True, timeout=30, **kwargs)


def execute_container(code, case, runtime):
    name = 'study-run-' + uuid.uuid4().hex
    token = 'RESULT_' + uuid.uuid4().hex
    mode = case['mode']
    import base64
    bootstrap_lines = [
        'import base64,json,os,sys',
        "source=base64.b64decode(os.environ['STUDENT_B64']).decode('utf-8')",
        "namespace={'__name__':'__main__','__file__':'<solution>'}",
        "exec(compile(source,'<solution>','exec'),namespace)",
    ]
    environment = ['-e', 'STUDENT_B64=' + base64.b64encode(code.encode()).decode()]
    if mode == 'function':
        payload = json.dumps({'name': case['function_name'], 'args': case['args'], 'kwargs': case['kwargs']}, ensure_ascii=True)
        bootstrap_lines += [
            "call=json.loads(os.environ['CASE_CALL'])",
            "result=namespace[call['name']](*call['args'],**call['kwargs'])",
            f"print(chr(10)+{token!r}+json.dumps(result,ensure_ascii=True,allow_nan=False))",
        ]
        environment += ['-e', 'CASE_CALL=' + payload]
    elif mode == 'trusted':
        bootstrap_lines = [
            'import base64,os,sys',
            "source=base64.b64decode(os.environ['STUDENT_B64']).decode('utf-8')",
            'from types import SimpleNamespace',
            "namespace={'__name__':'student','__file__':'<solution>'}",
            "exec(compile(source,'<solution>','exec'),namespace)",
            "student=SimpleNamespace(**namespace)",
            "exec(compile(os.environ['TEST_SCRIPT'],'<trusted-tests>','exec'),{'student':student})",
            f'print({token!r})',
        ]
        environment += ['-e', 'TEST_SCRIPT=' + case['test_script']]
    bootstrap = chr(10).join(bootstrap_lines) + chr(10)
    command = [
        'docker', 'run', '--rm', '--name', name, '--interactive', '--network=none', '--read-only',
        '--user', '65534:65534', '--cap-drop=ALL', '--security-opt=no-new-privileges',
        '--log-driver', 'none', '--pids-limit', '32', '--memory', runtime['memory_limit'], '--memory-swap', runtime['memory_limit'],
        '--cpus', '1', '--ulimit', 'nofile=64:64', '--ulimit', 'core=0:0',
        '--tmpfs', '/tmp:rw,noexec,nosuid,size=16m', *environment,
        runtime['docker_image'], 'python', '-I', '-B', '-c', bootstrap,
    ]
    try:
        result = bounded_process(command, case.get('stdin', ''), runtime['timeout_seconds'], runtime['output_limit'])
        if result.limit:
            label = '程序运行超时。' if result.limit == 'timeout' else '程序输出超过限制。'
            return RunResult(result.limit, diagnostics=[{'type': result.limit, 'message': label}]), None
        if result.returncode:
            if result.returncode in {125, 126, 127} and ('docker:' in result.stderr or 'permission denied' in result.stderr.lower()):
                logging.getLogger(__name__).error('Docker runner failed (rc=%s): %s', result.returncode, result.stderr[-2000:])
                return RunResult('runner_error', diagnostics=[{'type': 'runner_error', 'message': '运行环境不可用，请联系管理员检查 Docker 服务和镜像。'}]), None
            kind = 'syntax_error' if 'SyntaxError' in result.stderr else 'runtime_error'
            logging.getLogger(__name__).warning('Guest process exited with status %s.', result.returncode)
            return RunResult(kind, diagnostics=[{'type': kind, 'message': '代码存在语法错误。' if kind == 'syntax_error' else '程序运行出错，请检查边界条件和输入处理。'}]), None
        if mode == 'function':
            _, separator, encoded = result.stdout.rpartition(chr(10) + token)
            if not separator:
                return RunResult('runtime_error', diagnostics=[{'type': 'runtime_error', 'message': '未获得函数返回值。'}]), None
            try:
                value = json.loads(encoded)
            except (ValueError, RecursionError):
                return RunResult('runtime_error', diagnostics=[{'type': 'runtime_error', 'message': '返回值无法转换为 JSON。'}]), None
            return RunResult('passed'), value
        if mode == 'trusted':
            return RunResult('passed' if result.stdout.rstrip().endswith(token) else 'failed'), None
        return RunResult('passed', stdout=result.stdout), None
    except (OSError, subprocess.TimeoutExpired):
        logging.getLogger(__name__).exception('Docker runner unavailable')
        return RunResult('runner_error', diagnostics=[{'type': 'runner_error', 'message': '无法连接运行服务，请联系管理员。'}]), None
    finally:
        try:
            _control(['docker', 'rm', '--force', name])
        except (OSError, subprocess.TimeoutExpired):
            logging.getLogger(__name__).exception('Failed to clean runner container %s', name)


def run_code(code, snapshot):
    cases = snapshot.get('tests', [])
    if not cases:
        return RunResult('unsupported', diagnostics=[{'type': 'unsupported', 'message': '尚未配置运行测试。'}])
    passed, diagnostics, failure_status = 0, [], 'failed'
    for index, case in enumerate(cases, 1):
        if case['mode'] == 'syntax':
            try:
                ast.parse(code)
            except SyntaxError as exc:
                failure_status = 'syntax_error'
                diagnostics.append({'type': 'syntax_error', 'case': index, 'message': f'测试 {index}：第 {exc.lineno} 行：{exc.msg}'})
            else:
                passed += 1
            continue
        result, value = execute_container(code, case, snapshot['runtime'])
        correct = result.status == 'passed'
        if case['mode'] == 'script':
            correct = correct and result.stdout.replace('\r\n', '\n') == case['expected_stdout'].replace('\r\n', '\n')
        elif case['mode'] == 'function':
            correct = correct and value == case['expected_value']
        if correct:
            passed += 1
        else:
            if result.status != 'passed':
                failure_status = result.status
            message = result.diagnostics[0]['message'] if result.diagnostics else '该隐藏测试未通过。'
            diagnostics.append({'type': result.status if result.status != 'passed' else 'test_failure', 'case': index, 'message': f'测试 {index}：{message}'})
            if result.status in {'timeout', 'output_limit', 'runner_error'}:
                break
    # Output from hidden cases is intentionally private. Errors are translated above.
    return RunResult('passed' if passed == len(cases) else failure_status, passed, len(cases), diagnostics)
