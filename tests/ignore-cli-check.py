#!/usr/bin/env python3
"""Ignore CLI edits commented groups safely without an editor or test run."""
from concurrent.futures import ThreadPoolExecutor
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / 'bin' / 'kit-test'
loader = importlib.machinery.SourceFileLoader('ignore_cli_test', str(TOOL))
graph = importlib.util.module_from_spec(importlib.util.spec_from_loader('ignore_cli_test', loader))
loader.exec_module(graph)

with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    (root / 'ProjectSettings').mkdir()
    (root / 'ProjectSettings/ProjectVersion.txt').write_text('m_EditorVersion: 6000.0.0f1\n')
    board = root / 'board.json'
    board.write_text('{"pid":1,"phase":"running"}')
    env = dict(os.environ, UT_STATUS_FILE=str(board), UT_HISTORY_FILE=str(root / 'history'),
               UT_UNITY=str(root / 'nonexistent-editor'))
    path = root / '.kit-test-ignore'
    def run(*args, cwd=root):
        return subprocess.run([sys.executable, str(TOOL), 'ignore', *args], cwd=cwd, env=env,
                              capture_output=True, text=True, encoding='utf-8', timeout=10)
    killed = subprocess.run([sys.executable, str(TOOL), 'kill', '--json'], cwd=root, env=env,
                            capture_output=True, text=True, encoding='utf-8', timeout=10)
    assert killed.returncode == json.loads(killed.stdout)['exit_code'] == 0
    assert json.loads(killed.stdout)['action'] == 'kill' and json.loads(killed.stdout)['status'] == 'idle'
    assert not (root / 'Library').exists()
    discovery = run('--json')
    data = json.loads(discovery.stdout)
    assert discovery.returncode == data['exit_code'] == 0 and data['action'] == 'ignore'
    assert not path.exists()
    literal = 'N.Fixture.Case("quoted \\ path")'
    reason = '  причина "quoted" \\ path  '
    added = run(literal, '--reason', reason, '--json')
    data = json.loads(added.stdout)
    assert added.returncode == data['exit_code'] == 0 and data['arguments'] == [literal, '--reason', reason]
    assert literal in path.read_text() and reason in path.read_text()
    listing = json.loads(run('--json').stdout)
    assert literal in listing['output'] and reason in listing['output']
    assert listing['entries'] == [{'name': literal, 'reasons': [reason]}]
    assert data['operation'] == 'add' and data['changed'] == 1
    before = path.read_bytes()
    bad = run('--reason', 'orphan', '--json')
    assert bad.returncode == json.loads(bad.stdout)['exit_code'] == 1 and path.read_bytes() == before
    path.unlink()
    for index, token in enumerate(['--json', '--plan', '--help', '-h']):
        name = f'N.Literal{index}'
        result = run(name, '-r', token)
        assert result.returncode == 0, (token, result.stdout, result.stderr)
        assert f'# {token}\n{name}\n' in path.read_text()
        changed = run(name, '--set-reason', token, '--json')
        payload = json.loads(changed.stdout)
        assert changed.returncode == payload['exit_code'] == 0
        assert next(e for e in payload['entries'] if e['name'] == name)['reasons'] == [token]
    # The separator makes option-looking names literal, not help or plan flags.
    result = run('--', '--help')
    assert result.returncode == 0 and '--help' in graph.read_ignored_names(str(root))
    assert run('--help').returncode == 0
    assert run('--plan').returncode != 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: run(f'N.JsonConcurrent{i}', '-r', f'reason {i}', '--json'), range(8)))
    for i, result in enumerate(results):
        payload = json.loads(result.stdout)
        assert result.returncode == 0 and payload['changed'] == 1
        assert {'name': f'N.JsonConcurrent{i}', 'reasons': [f'reason {i}']} in payload['entries']
    path.unlink()
    shown = run()
    assert shown.returncode == 0 and 'No ignored tests' in shown.stdout and not path.exists()
    assert run('N.Fx.One', '--reason', 'issue #123: flaky').returncode == 0
    assert path.read_text() == '# issue #123: flaky\nN.Fx.One\n'
    assert run('N.Fx.Two', 'N.Fx.Case(1, 2)', '-r', 'общая причина').returncode == 0
    assert path.read_text().endswith('# общая причина\nN.Fx.Two\nN.Fx.Case(1, 2)\n')
    pattern = graph.ignored_tests(str(root))
    assert graph.re.search(pattern, 'N.Fx.Case(1, 2)')
    assert not graph.re.search(pattern, 'N.Fx.Case(3, 4)')
    before = path.read_bytes()
    assert run('N.Fx.One', 'N.Fx.One', '-r', 'replacement reason').returncode == 0
    assert path.read_bytes() == before
    assert run('N.Fx.One', 'N.Fx.Three', '-r', 'new group').returncode == 0
    assert path.read_text().endswith('# new group\nN.Fx.Three\n')
    assert 'replacement reason' not in path.read_text()
    assert run().stdout == path.read_text()
    for args in [('N.Fx.Bad;Other',), ('#comment',), (' N.Fx.Bad',), ('',), ('N.Fx.Bad\nN.Other',),
                 ('N.Fx.Bad\x1b[31m',), ('N.Fx.Bad\u2028N.Other',), ('N.Fx.Bad', '-r', 'bad\nreason'),
                 ('N.Fx.Bad', '-r', ''), ('N.Fx.Bad', '-r', '\x1b[31m'), ('-r', 'no tests'), ('--unknown',)]:
        before = path.read_bytes()
        result = run(*args)
        assert result.returncode == 1, (args, result.stdout, result.stderr)
        assert path.read_bytes() == before, args
    # Existing user content is not normalized or rewritten.
    for before in [b'\xef\xbb\xbf# old\r\nN.Old\r\n', b'# old\nN.Old', b'# old\nN.Old\n']:
        path.write_bytes(before)
        assert run('N.New', '-r', 'next reason').returncode == 0
        assert path.read_bytes().startswith(before)
        assert path.read_bytes().count(b'\xef\xbb\xbf') == before.count(b'\xef\xbb\xbf')
        if b'\r\n' in before:
            assert path.read_bytes().endswith(b'# next reason\r\nN.New\r\n')
    for before in [b'# invalid UTF-8\n\xff', b'N.Invalid;Other\n']:
        path.write_bytes(before)
        assert run('N.New').returncode == 1 and path.read_bytes() == before
    path.write_bytes(b'# original\nN.Original\n')
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: run(f'N.Concurrent.T{i}', '-r', f'reason {i}'), range(8)))
    assert all(result.returncode == 0 for result in results)
    contents = path.read_text()
    for i in range(8):
        assert contents.count(f'# reason {i}\nN.Concurrent.T{i}\n') == 1
    # Removing one member keeps its group's reason; removing its last member removes that reason.
    original = b'\xef\xbb\xbf# standalone note\r\n\r\n# group reason\r\nN.A\r\nN.B\r\n\r\n# next reason\r\nN.C\r\n'
    path.write_bytes(original)
    path.chmod(0o640)
    assert run('N.A', 'N.C', '--set-reason', 'new common reason').returncode == 0
    changed = path.read_bytes()
    assert changed.startswith(b'\xef\xbb\xbf# standalone note\r\n\r\n# group reason\r\nN.B\r\n')
    assert b'# next reason' not in changed
    assert changed.endswith(b'# new common reason\r\nN.A\r\nN.C\r\n')
    if os.name != 'nt':
        assert path.stat().st_mode & 0o777 == 0o640
    assert run('N.A', 'N.C', '--set-reason', 'new common reason').returncode == 0
    assert path.read_bytes() == changed, 'repeating a reason change must be byte-idempotent'
    before = path.read_bytes()
    assert run('N.A', 'N.Missing', '--set-reason', 'no partial update').returncode == 1
    assert path.read_bytes() == before
    assert run('--remove', 'N.B', 'N.Missing').returncode == 0
    contents = path.read_text(encoding='utf-8-sig')
    assert 'N.B' not in contents and '# group reason' not in contents
    assert '# standalone note' in contents and '# new common reason' in contents
    assert run('--remove', 'N.A').returncode == 0
    assert '# new common reason' in path.read_text(encoding='utf-8-sig')
    assert run('--remove', 'N.C').returncode == 0
    assert '# new common reason' not in path.read_text(encoding='utf-8-sig')
    assert graph.ignored_tests(str(root)) == ''
    before = path.read_bytes()
    assert run('--remove', 'N.C').returncode == 0 and path.read_bytes() == before
    path.unlink()
    assert run('--remove', 'N.Absent').returncode == 0 and not path.exists()
    assert run('N.Absent', '--set-reason', 'why').returncode == 1 and not path.exists()
    path.write_bytes(b'# first\nN.Duplicate\nN.Keep\n# second\nN.Duplicate\n')
    assert run('--remove', 'N.Duplicate').returncode == 0
    assert path.read_bytes() == b'# first\nN.Keep\n'
    # Exact entry deletion cannot override a broader fixture entry.
    path.write_bytes(b'N.Fixture\nN.Fixture.Test\n')
    assert run('--remove', 'N.Fixture.Test').returncode == 0
    assert graph.re.search(graph.ignored_tests(str(root)), 'N.Fixture.Test')
    for args in [('--remove',), ('--remove', 'N.Fixture', '-r', 'bad combination'),
                 ('N.Fixture', '--set-reason', 'bad\nreason'), ('N.Fixture', '--set-reason', ''),
                 ('N.Fixture', '--set-reason', 'new', '-r', 'old')]:
        before = path.read_bytes()
        result = run(*args)
        assert result.returncode == 1, (args, result.stdout, result.stderr)
        assert path.read_bytes() == before
    # Add, remove and reason updates share one lock across atomic replacements.
    path.write_text('# removals\n' + ''.join(f'N.Remove.T{i}\n' for i in range(6)) +
                    '\n# old reasons\n' + ''.join(f'N.Reason.T{i}\n' for i in range(6)))
    calls = [('N.Add.T' + str(i), '-r', 'added ' + str(i)) for i in range(6)]
    calls += [('--remove', 'N.Remove.T' + str(i)) for i in range(6)]
    calls += [('N.Reason.T' + str(i), '--set-reason', 'changed ' + str(i)) for i in range(6)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda args: run(*args), calls))
    assert all(result.returncode == 0 for result in results), [(r.stdout, r.stderr) for r in results]
    contents = path.read_text()
    assert 'N.Remove.' not in contents
    for i in range(6):
        assert contents.count(f'# added {i}\nN.Add.T{i}\n') == 1
        assert contents.count(f'# changed {i}\nN.Reason.T{i}\n') == 1
    # A partial temporary-file write or failed replace cannot damage the old file or leave temp files.
    before = path.read_bytes()
    temporary_file = graph.tempfile.NamedTemporaryFile
    class ShortWrite:
        def __init__(self, *args, **kwargs):
            self.stream = temporary_file(*args, **kwargs)
        def __enter__(self): return self
        def __exit__(self, *args): self.stream.close()
        def __getattr__(self, name): return getattr(self.stream, name)
        def write(self, block): return self.stream.write(block[:3])
    previous = os.getcwd()
    try:
        os.chdir(root)
        for failure in [patch.object(graph.tempfile, 'NamedTemporaryFile', side_effect=ShortWrite),
                        patch.object(graph.os, 'replace', side_effect=OSError('replacement failed'))]:
            with failure:
                try:
                    graph.edit_ignores(['N.Interrupted'])
                    raise AssertionError('failed write should not succeed')
                except SystemExit:
                    pass
            assert path.read_bytes() == before
            assert not list(root.glob('.kit-test-ignore-*'))
    finally:
        os.chdir(previous)
    if os.name != 'nt':
        target = root / 'shared-ignores'
        path.rename(target)
        path.symlink_to(target)
        assert run('N.Symlink', '-r', 'shared file').returncode == 0
        assert path.is_symlink() and 'N.Symlink' in target.read_text()
        assert run('--remove', 'N.Symlink').returncode == 0 and path.is_symlink()
    assert board.read_text() == '{"pid":1,"phase":"running"}'
    assert not (root / 'history').exists() and not (root / 'Library').exists()
    outside = root / 'outside'
    outside.mkdir()
    assert run('N.Other', cwd=outside).returncode == 1
    assert not (outside / '.kit-test-ignore').exists()
with tempfile.TemporaryDirectory() as folder:
    main, linked = Path(folder) / 'main', Path(folder) / 'linked'
    def git(*args, cwd=main):
        return subprocess.check_output(['git', *args], cwd=cwd, text=True).strip()

    main.mkdir()
    git('init', '-q', '--template=')
    (main / 'ProjectSettings').mkdir()
    (main / 'ProjectSettings/ProjectVersion.txt').write_text('m_EditorVersion: 6000.0.0f1\n')
    git('add', 'ProjectSettings')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.org', 'commit', '-qm', 'project', '--no-gpg-sign')
    git('worktree', 'add', '-q', '--detach', str(linked))
    shared = main / '.git/info/kit-test-ignore'
    assert run('--json', cwd=linked).returncode == 0 and not shared.exists()
    assert run('N.Shared', '-r', 'known issue', cwd=linked).returncode == 0
    assert shared.read_text() == '# known issue\nN.Shared\n'
    assert run(cwd=main).stdout == shared.read_text()
    assert run('N.Shared', '--set-reason', 'new reason', cwd=main).returncode == 0
    assert run(cwd=linked).stdout == '# new reason\nN.Shared\n'
    assert graph.read_ignored_names(linked) == ['N.Shared']
    assert run('--remove', 'N.Shared', cwd=linked).returncode == 0
    assert graph.read_ignored_names(main) == []
    for checkout in (main, linked):
        assert not (checkout / '.kit-test-ignore').exists()
        assert not git('status', '--porcelain', cwd=checkout)

print('✓ ignore CLI: individual/group reasons, dedup, display, validation, byte preservation, concurrent add/remove/reason updates, atomic-write failures; no editor/run-board changes')
