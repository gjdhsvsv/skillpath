"""Restricted execution and test-based grading for SkillPath 2.0 code items.

Course-local isolation only: AST allowlist, a fresh `python -I -S` subprocess,
timeout, output truncation and an audit hook. Not a production sandbox.
"""

import ast
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

FORBIDDEN_IMPORTS = {
    'os', 'sys', 'subprocess', 'socket', 'shutil', 'pathlib', 'importlib', 'builtins',
    'ctypes', 'multiprocessing', 'threading', 'pickle', 'marshal', 'signal', 'fcntl',
    'pty', 'resource', 'glob', 'io', 'code', 'codeop', 'runpy', 'inspect', 'gc',
}
FORBIDDEN_CALLS = {
    'open', 'eval', 'exec', 'compile', '__import__', 'getattr', 'setattr', 'delattr',
    'globals', 'locals', 'vars', 'input', 'breakpoint', 'memoryview', 'type',
}
DEFAULT_TIMEOUT = 2.0
DEFAULT_OUTPUT = 8192


class Blocked(ValueError):
    """Raised when submitted code fails the static allowlist."""


def check_source(code):
    """Return a reason string if code is forbidden, otherwise None."""
    if not isinstance(code, str) or len(code) > 20000:
        return 'code must be text up to 20000 characters'
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None  # syntax errors are reported by the runner, not as blocked
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split('.')[0] in FORBIDDEN_IMPORTS:
                    return f'forbidden import: {alias.name}'
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split('.')[0] in FORBIDDEN_IMPORTS:
                return f'forbidden import: {node.module}'
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
                return f'forbidden call: {node.func.id}'
            if isinstance(node.func, ast.Attribute) and node.func.attr.startswith('__'):
                return 'forbidden dunder attribute'
        elif isinstance(node, ast.Attribute) and node.attr.startswith('__'):
            return 'forbidden dunder attribute'
        elif isinstance(node, ast.Name) and node.id.startswith('__') and node.id not in {'__name__'}:
            return f'forbidden name: {node.id}'
    return None


@dataclass
class RunResult:
    status: str
    tests: list = field(default_factory=list)
    stdout: str = ''
    stderr: str = ''
    duration_ms: int = 0
    detail: str = ''


def _normalize(value):
    """Compare by Python value when possible so 'x' and x match the same."""
    text = str(value).strip()
    try:
        return repr(ast.literal_eval(text))
    except (ValueError, SyntaxError):
        return repr(text)


def run_item(item, code, *, timeout=DEFAULT_TIMEOUT, max_output=DEFAULT_OUTPUT):
    """Run learner code for one item; return RunResult.

    For code items: every hidden test must pass for status 'pass'.
    """
    reason = check_source(code)
    if reason:
        return RunResult('blocked', detail=reason)
    if item['kind'] == 'predict_output':
        return RunResult('runtime_error', detail='not a code item')
    tests = list(item['visible_tests']) + list(item['hidden_tests'])
    cases = [{'input': t['input'], 'expected': t['expected']} for t in tests]
    runner = (
        'import json, sys, io\n'
        '_real_out = sys.stdout\n'
        'sys.stdout = io.StringIO()\n'
        'def _hook(event, args):\n'
        '    if event in ("open", "socket.connect", "socket.bind", "socket.getaddrinfo",\n'
        '                 "subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn",\n'
        '                 "os.fork", "os.remove", "os.rename", "os.mkdir"):\n'
        '        raise PermissionError("blocked: " + event)\n'
        'LEARNER_SOURCE = ' + repr(code) + '\n'
        'payload = json.loads(sys.stdin.read() or "{}")\n'
        'sys.addaudithook(_hook)\n'
        'namespace = {}\n'
        'try:\n'
        '    exec(compile(LEARNER_SOURCE, "<learner>", "exec"), namespace)\n'
        'except SyntaxError as error:\n'
        '    _real_out.write("SYNTAX:" + type(error).__name__ + ":" + str(error).replace("\\n", " ") + "\\n")\n'
        '    raise SystemExit(0)\n'
        'except Exception as error:\n'
        '    _real_out.write("RUNTIME:" + type(error).__name__ + ":" + str(error).replace("\\n", " ") + "\\n")\n'
        '    raise SystemExit(0)\n'
        'results = []\n'
        'for case in payload.get("cases", []):\n'
        '    try:\n'
        '        value = eval(case["input"], namespace)\n'
        '        actual = repr(value)\n'
        '    except Exception as error:\n'
        '        actual = "ERROR: " + type(error).__name__\n'
        '    results.append({"input": case["input"], "expected": case["expected"], "actual": actual})\n'
        '_real_out.write("RESULT:" + json.dumps(results) + "\\n")\n'
    )
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='skillpath-sbx-') as workdir:
        script = Path(workdir) / 'solution.py'
        script.write_text(runner, encoding='utf-8')
        env = {'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        try:
            proc = subprocess.run(
                [sys.executable, '-I', '-S', str(script)],
                input=json.dumps({'cases': cases}), capture_output=True, text=True,
                timeout=timeout, cwd=workdir, env=env,
            )
        except subprocess.TimeoutExpired:
            return RunResult('timeout', duration_ms=int((time.perf_counter() - started) * 1000),
                             detail=f'exceeded {timeout}s')
        except OSError as error:
            return RunResult('runtime_error', detail=str(error))
    duration = int((time.perf_counter() - started) * 1000)
    stdout = (proc.stdout or '')[:max_output]
    stderr = (proc.stderr or '')[:max_output]
    if 'SYNTAX:' in stdout:
        return RunResult('syntax_error', stdout=stdout, stderr=stderr, duration_ms=duration,
                         detail=stdout.split('SYNTAX:', 1)[1].strip().splitlines()[0])
    if 'RUNTIME:' in stdout:
        return RunResult('runtime_error', stdout=stdout, stderr=stderr, duration_ms=duration,
                         detail=stdout.split('RUNTIME:', 1)[1].strip().splitlines()[0])
    line = next((row for row in stdout.splitlines() if row.startswith('RESULT:')), None)
    if line is None:
        return RunResult('runtime_error', stdout=stdout, stderr=stderr, duration_ms=duration,
                         detail='no result line')
    try:
        rows = json.loads(line[len('RESULT:'):])
    except ValueError:
        return RunResult('runtime_error', stdout=stdout, stderr=stderr, duration_ms=duration,
                         detail='invalid result payload')
    if any(str(row['actual']).startswith('ERROR:') for row in rows):
        return RunResult('runtime_error', tests=[], stdout=stdout, stderr=stderr, duration_ms=duration,
                         detail='runtime error while evaluating tests')
    tests_out = []
    for index, row in enumerate(rows):
        expected = _normalize(row['expected'])
        actual = _normalize(row['actual'])
        tests_out.append({
            'input': row['input'], 'expected': expected, 'actual': actual,
            'passed': actual == expected, 'hidden': index >= len(item['visible_tests']),
        })
    hidden = [t for t in tests_out if t['hidden']]
    status = 'pass' if hidden and all(t['passed'] for t in hidden) else 'wrong_answer'
    return RunResult(status, tests=tests_out, stdout=stdout, stderr=stderr, duration_ms=duration)



def explain(item, run):
    """Short deterministic explanation shown right after submission."""
    if run.status == 'pass':
        return None
    if run.status == 'blocked':
        return '代码包含不允许的写法（如导入系统模块、读写文件或访问双下划线属性）。请只使用课程里学过的语法。'
    if run.status == 'syntax_error':
        return '代码有语法错误，暂时无法运行。检查括号、冒号和缩进。'
    if run.status == 'timeout':
        return '代码运行超时（超过 2 秒），可能出现了死循环。'
    if run.status == 'runtime_error':
        return '代码运行时出错，请检查函数名、参数和返回值。'
    failure = next((t for t in run.tests if not t['passed'] and t.get('hidden')), None) or next(
        (t for t in run.tests if not t['passed']), None)
    if failure is None:
        return None
    return f'测试 {failure["input"]} 期望 {failure["expected"]}，实际得到 {failure["actual"]}。'


def grade_code(item, run):
    """Convert a RunResult into a per-question graded record (same shape as pilot_questions.grade)."""
    correct = run.status == 'pass'
    first_failure = next((t for t in run.tests if not t['passed']), None)
    tag = None
    if not correct:
        if run.status == 'blocked':
            tag = 'blocked'
        elif run.status in ('syntax_error', 'runtime_error', 'timeout'):
            tag = run.status
        else:
            actual = (first_failure or {}).get('actual')
            tag = item.get('misconceptions', {}).get(actual) if actual is not None else None
            if tag is None:
                tag = 'unclassified'
    graded = {
        'id': item['id'], 'version': item['version'], 'rubric_version': item['rubric_version'],
        'first_response': None, 'correct': correct, 'error_tag': tag,
        'needs_review': tag in {'unclassified', 'syntax_error', 'runtime_error', 'timeout', 'blocked'},
        'text': item['prompt'], 'expected': None,
        'concept': item['concept'], 'status': run.status, 'explanation': explain(item, run),
        'tests': [{'input': t['input'], 'passed': t['passed'], 'hidden': t['hidden'],
                   **({} if t['passed'] else {'expected': t['expected'], 'actual': t['actual']})}
                  for t in run.tests],
    }
    if tag and tag not in {'unclassified', 'syntax_error', 'runtime_error', 'timeout', 'blocked'}:
        from pilot_questions import ERROR_LABELS
        graded['signal'] = {'id': tag, 'label': ERROR_LABELS.get(tag, tag)}
    return graded
