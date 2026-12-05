"""Build an append-only pytest proposal and verify it on two private checkout copies."""
from __future__ import annotations

import ast
import difflib
import hashlib
import json
import keyword
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import symtable
import tempfile
import time
from pathlib import Path, PurePosixPath


_LIMIT = 32_768
_EXCLUDE = {'.git', '.venv', 'venv', '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache', 'node_modules'}
_GENERATED = re.compile(
    r'^\+def (test_rdl_[a-z0-9_]+)\(\):\n'
    r'\+    result = ([A-Za-z_]\w*)\((-?0x[\da-f]+), (True|False)\)\n'
    r'\+    assert result is None or result is True$', re.MULTILINE | re.ASCII,
)


def _target(root: Path, file: str) -> Path:
    root = Path(root).absolute()
    if root.resolve() != root or not root.is_dir():
        raise ValueError('Root must be an existing directory without symbolic links.')
    if not isinstance(file, str) or not file.isprintable() or any(c in file for c in '\\"'):
        raise ValueError('Invalid relative Python file path.')
    path = PurePosixPath(file)
    if path.is_absolute() or path.as_posix() != file or '..' in path.parts or path.suffix != '.py':
        raise ValueError('Expected a relative Python module path without traversal.')
    if set(path.parts) & _EXCLUDE:
        raise ValueError('The selected module is inside a repository metadata or cache directory.')
    target = root / file
    if target.resolve() != target or not target.is_file():
        raise ValueError('The test module must be an existing regular file without symbolic links.')
    return target


def _helper(tree: ast.Module, name: str) -> None:
    if not isinstance(name, str) or not name.isascii() or not name.isidentifier() or keyword.iskeyword(name):
        raise ValueError('The check callable must be a Python identifier.')
    matches = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
    if len(matches) != 1:
        raise ValueError(f'Expected one synchronous module-level definition of {name}.')
    args = matches[0].args
    positional = len(args.posonlyargs) + len(args.args)
    if (positional - len(args.defaults) > 2 or (positional < 2 and args.vararg is None)
            or any(value is None for value in args.kw_defaults)):
        raise ValueError(f'{name} must accept (value, accepted) as two positional arguments.')
    # Unexecuted generators can appear to succeed while skipping the helper body.
    if any(isinstance(node, (ast.Yield, ast.YieldFrom)) for node in ast.walk(matches[0])):
        raise ValueError('Generator functions cannot be check callables.')


def _block(name: str, helper: str, value: int, accepted: bool) -> str:
    return (f'def {name}():\n    result = {helper}({hex(value)}, {accepted})\n'
            '    assert result is None or result is True\n')


def _append(original: str, blocks: list[str]) -> str:
    newline = '\r\n' if '\r\n' in original else '\n'
    separator = '\n\n' if original.endswith('\n') else '\n\n\n'
    return original + (separator + '\n\n'.join(blocks)).replace('\n', newline)


def _blob(text: str) -> str:
    data = text.encode('utf-8')
    return hashlib.sha1(b'blob ' + str(len(data)).encode('ascii') + b'\0' + data, usedforsecurity=False).hexdigest()


def _diff(file: str, before: str, after: str) -> str:
    header = f'diff --git a/{file} b/{file}\nindex {_blob(before)}..{_blob(after)}\n'
    diff = difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                'a/' + file, 'b/' + file)
    return header + ''.join(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n' for line in diff)


def _source(target: Path) -> tuple[str, ast.Module]:
    if target.stat().st_size > 4_194_304:
        raise ValueError('The selected test module exceeds the 4 MiB adapter limit.')
    raw = target.read_bytes()
    text = raw.decode('utf-8')
    return text, ast.parse(text.removeprefix('\ufeff'), filename=str(target))


def generate_patch(root: Path, file: str, callable_name: str, entity: str, vectors: list[dict]) -> str:
    """Return a deterministic git diff. An empty string means there are no new tests."""
    before, tree = _source(_target(root, file))
    _helper(tree, callable_name)
    if not isinstance(entity, str) or not entity.strip():
        raise ValueError('The entity must be a nonempty register or field name.')
    stem = re.sub('[^a-z0-9]+', '_', entity.lower()).strip('_')[:45] or 'field'
    key = hashlib.sha256(json.dumps([entity, callable_name]).encode('utf-8')).hexdigest()[:16]
    values = {}
    for row in vectors:
        if not isinstance(row, dict) or type(row.get('value')) is not int or type(row.get('accepted')) is not bool:
            raise ValueError('Each vector needs an integer value and a boolean accepted flag.')
        value, accepted = row['value'], row['accepted']
        if value in values and values[value] != accepted:
            raise ValueError(f'Conflicting expectations for {hex(value)}.')
        values[value] = accepted
    blocks = []
    bindings = set(symtable.symtable(before.removeprefix('\ufeff'), file, 'exec').get_identifiers())
    definitions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    for value, accepted in sorted(values.items()):
        suffix = ('neg_' if value < 0 else '') + hex(abs(value))
        name = f'test_rdl_{stem}_{key}_{suffix}'
        block = _block(name, callable_name, value, accepted)
        if name in definitions:
            if ast.dump(definitions[name]) != ast.dump(ast.parse(block).body[0]):
                raise ValueError(f'Existing test has a different body: {name}')
            continue
        if name in bindings:
            raise ValueError(f'Generated name conflicts with a module binding: {name}')
        blocks.append(block)
    return _diff(file, before, _append(before, blocks)) if blocks else ''


def _inspect(file: str, before: str, tree: ast.Module, patch: str) -> tuple[str, list[str]]:
    if not isinstance(patch, str) or not patch or len(patch.encode()) > 4_194_304:
        raise ValueError('Expected a nonempty generated patch of at most 4 MiB.')
    if not patch.startswith(f'diff --git a/{file} b/{file}\nindex {_blob(before)}..'):
        raise ValueError('Patch preimage differs from the selected file or its complete contents.')
    blocks = []
    nodes = []
    bindings = set(symtable.symtable(before.removeprefix('\ufeff'), file, 'exec').get_identifiers())
    helpers = set()
    for match in _GENERATED.finditer(patch.replace('\r\n', '\n')):
        name, helper, literal, accepted = match.groups()
        if helper not in helpers:
            _helper(tree, helper)
            helpers.add(helper)
        if name in bindings:
            raise ValueError('A generated test name already exists.')
        bindings.add(name)
        blocks.append(_block(name, helper, int(literal, 16), accepted == 'True'))
        nodes.append(name)
    after = _append(before, blocks)
    if not nodes or _diff(file, before, after) != patch:
        raise ValueError('Patch must contain only newly appended adapter-generated tests for the selected file.')
    return after, [f'{file}::{name}' for name in nodes]


def _snapshot(source: Path, dest: Path, deadline: float) -> None:
    count = size = 0
    def copy_directory(directory: Path, target: Path) -> None:
        nonlocal count, size
        target.mkdir()
        for item in directory.iterdir():
            if item.name in _EXCLUDE:
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError('Verification timed out while copying the project.')
            info = item.lstat()
            count += 1
            size += info.st_size if stat.S_ISREG(info.st_mode) else 0
            if count > 100_000 or size > 512 * 1024 * 1024:
                raise ValueError('Snapshot exceeds the 100,000-entry or 512 MiB copy limit.')
            if stat.S_ISDIR(info.st_mode):
                copy_directory(item, target / item.name)
            elif stat.S_ISREG(info.st_mode):
                shutil.copy2(item, target / item.name, follow_symlinks=False)
            else:
                raise ValueError(f'Snapshot refuses symbolic links and special files: {item.relative_to(source)}')
    copy_directory(source, dest)


def _command(argv: list[str], cwd: Path, env: dict, deadline: float) -> tuple[int, str]:
    """Drain stdout/stderr while keeping a fixed-size tail. Reap the worker process group."""
    if time.monotonic() >= deadline:
        raise TimeoutError('Verification timed out.')
    output = bytearray()
    truncated = False
    with subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, start_new_session=True) as proc:
        assert proc.stdout is not None
        try:
            with selectors.DefaultSelector() as selector:
                fd = proc.stdout.fileno()
                os.set_blocking(fd, False)
                selector.register(fd, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(f'{argv[0]} timed out.')
                    selector.select(min(.1, remaining))
                    try:
                        chunk = os.read(fd, 65_536)
                    except BlockingIOError:
                        chunk = None
                    if chunk:
                        output.extend(chunk)
                        if len(output) > _LIMIT:
                            truncated = True
                            del output[:-_LIMIT]
                    elif proc.poll() is not None:
                        break
                    elif chunk == b'':
                        proc.wait(timeout=remaining)
                        break
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
    prefix = '[earlier output truncated]\n' if truncated else ''
    return proc.returncode, prefix + output.decode('utf-8', errors='replace')


# Record exact pytest node IDs for passes, collection deselection, skips and failures.
_PLUGIN = '''import json
import os
from pathlib import Path

collected = []
passed = set()
failed = set()
assertion_failures = set()

def pytest_runtest_makereport(item, call):
    if call.when == 'call' and call.excinfo and isinstance(call.excinfo.value, AssertionError):
        assertion_failures.add(item.nodeid)

skipped = set()

def pytest_collection_finish(session):
    collected.extend(item.nodeid for item in session.items)

def pytest_collectreport(report):
    if report.skipped:
        skipped.add(report.nodeid)

def pytest_runtest_logreport(report):
    if report.failed:
        failed.add(report.nodeid)
    elif report.skipped:
        skipped.add(report.nodeid)
    elif report.when == 'call' and report.passed:
        passed.add(report.nodeid)

def pytest_sessionfinish(session, exitstatus):
    payload = dict(collected=collected, passed=sorted(passed - failed - skipped),
                   failed=sorted(failed), skipped=sorted(skipped), assertions=sorted(assertion_failures))
    Path(os.environ['RDL_TESTBRIDGE_RECEIPT']).write_text(json.dumps(payload))
'''


def _pytest(cwd: Path, scratch: Path, stage: str, env: dict, deadline: float) -> dict:
    receipt = scratch / (stage + '.json')
    search = os.pathsep.join([str(scratch), *filter(None, env.get('PYTHONPATH', '').split(os.pathsep))])
    runenv = {**env, 'PYTHONPATH': search, 'RDL_TESTBRIDGE_RECEIPT': str(receipt),
              'PYTHONDONTWRITEBYTECODE': '1'}
    argv = [sys.executable, '-m', 'pytest', '-q', '--tb=short', '-p', 'rdl_testbridge_receipt',
            '-p', 'no:cacheprovider', '--rootdir', str(cwd)]
    rc, output = _command(argv, cwd, runenv, deadline)
    result = dict(returncode=rc, stdout=output, collected=[], passed=[], failed=[], skipped=[])
    if receipt.is_file() and receipt.stat().st_size < 8 * 1024 * 1024:
        result.update(json.loads(receipt.read_text()))
    return result


def verify_patch(root: Path, file: str, patch: str, *, timeout: int = 60, revision_env: dict | None = None) -> dict:
    """Opt-in execution of trusted project tests in scratch; never applies to the caller's tree."""
    report = dict(status='error', returncode=2, stage='preflight', stdout='', baseline=None, after=None, generated_tests=[])
    try:
        if type(timeout) is not int or timeout < 1:
            raise ValueError('Timeout must be a positive number of seconds.')
        deadline = time.monotonic() + timeout
        root = Path(root).absolute()
        target = _target(root, file)
        before, tree = _source(target)
        expected, nodes = _inspect(file, before, tree, patch)
        report['generated_tests'] = nodes
        with tempfile.TemporaryDirectory(prefix='rdl-testbridge-') as name:
            scratch = Path(name)
            if scratch.is_relative_to(root):
                raise ValueError('Set TMPDIR outside the selected project to keep the snapshot separate.')
            base = scratch / 'baseline'
            head = scratch / 'candidate'
            _snapshot(root, base, deadline)
            _snapshot(base, head, deadline)
            if (head / file).read_bytes() != before.encode():
                raise ValueError('Source preimage changed while copying the project.')
            diff = scratch / 'candidate.patch'
            diff.write_bytes(patch.encode())
            env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'ADT_'))}
            env.update(revision_env or {})
            # Relative entries resolve inside each run's copy; keep project modules off the original path.
            imported = [(root / entry).resolve() for entry in env.get('PYTHONPATH', '').split(os.pathsep) if entry]
            env['PYTHONPATH'] = os.pathsep.join(str(path.relative_to(root)) for path in imported if path.is_relative_to(root))
            env['GIT_CEILING_DIRECTORIES'] = str(scratch)
            report['stage'] = 'apply'
            for flags in (['--check'], []):
                rc, output = _command(['git', 'apply', '--whitespace=nowarn', *flags, str(diff)], head, env, deadline)
                if rc:
                    report.update(returncode=rc, stdout=output)
                    return report
            if (head / file).read_bytes() != expected.encode():
                raise ValueError('git apply produced a different postimage.')
            (scratch / 'rdl_testbridge_receipt.py').write_text(_PLUGIN)
            for stage, checkout in [('baseline', base), ('after', head)]:
                report['stage'] = stage
                outcome = _pytest(checkout, scratch, stage, env, deadline)
                report[stage] = outcome
                report.update(returncode=outcome['returncode'], stdout=outcome['stdout'])
                if outcome['returncode'] or outcome['skipped'] or not outcome['passed']:
                    report['status'] = 'failed' if outcome['returncode'] == 1 or outcome['skipped'] else 'error'
                    report['returncode'] = outcome['returncode'] or 2
                    if outcome['skipped']:
                        report['stdout'] += '\nVerification incomplete: skipped tests.'
                    return report
            prior = set(report['baseline']['collected'])
            observed = set(report['after']['passed'])
            if (prior != set(report['baseline']['passed']) or observed != prior | set(nodes)
                    or set(report['after']['collected']) != observed):
                report.update(returncode=2, stdout=report['stdout'] + '\nVerification incomplete: baseline or generated test IDs differ.')
                return report
            report['status'] = 'passed'
    except (TimeoutError, subprocess.TimeoutExpired) as exc:
        report.update(returncode=124, stdout=f'Verification timed out during {report["stage"]}: {exc}')
    except (OSError, ValueError, SyntaxError) as exc:
        report.update(returncode=2, stdout=str(exc))
    return report
