#!/usr/bin/env python3
"""Reference normalization through the real CLI in a scratch Git branch; no Unity/compiler."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'bin/kit-asm'
GUIDS = {name: str(index) * 32 for index, name in enumerate(('A', 'B', 'C', 'Pkg', 'Empty', 'New'), 1)}


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))


def git(*args):
    return subprocess.run(['git', *args], capture_output=True, text=True, check=True)


def cli(*args, code=0):
    env = dict(os.environ, KIT_BASE='main', UT_MIRROR=str(Path('absent-mirror').resolve()),
               UT_UNITY=str(Path('absent-editor').resolve()), PYTHONDONTWRITEBYTECODE='1')
    result = subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env=env)
    assert result.returncode == code, (args, result.returncode, result.stdout, result.stderr)
    assert 'Traceback' not in result.stderr, result.stderr
    return result.stdout + result.stderr


def asm(folder, name, refs=(), script=True, meta=True):
    path = f'{folder}/{name}.asmdef'
    write(path, json.dumps({'name': name, 'references': list(refs)}))
    if meta:
        write(path + '.meta', f'fileFormatVersion: 2\nguid: {GUIDS[name]}\n')
    if script:
        write(f'{folder}/Code.cs', f'class {name} {{ }}')
    return Path(path)


with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
    git('init', '-q', '-b', 'main')
    a = asm('Assets/A', 'A', ['B', f'GUID:{GUIDS["Pkg"]}', 'B'])
    b = asm('Assets/A/Nested', 'B')
    c = asm('Assets/Unrelated', 'C', ['B'])
    empty = asm('Assets/Empty', 'Empty', ['B'], script=False)
    pkg = asm('Library/PackageCache/com.example@1', 'Pkg', script=False)
    write('.gitignore', 'Library/\n')
    write('Assets/Shared/Shared.asmref', '{"reference":"A"}')
    write('Assets/Shared/Code.cs', 'class Shared { }')
    git('add', '.')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'base')
    git('switch', '-qc', 'feature')
    original = (b'\xef\xbb\xbf{\r\n  "name": "A",\r\n  "note": "references [B]",\r\n'
                b'  "nested": {"references": ["B"]},\r\n  "references" : [ "B", "GUID:'
                + GUIDS['Pkg'].encode() + b'", "B" ],\r\n  "precompiledReferences": ["B.dll"]\r\n}\r\n')
    a.write_bytes(original)
    # Committed, unstaged, untracked and deletion-only changes all contribute to branch scope.
    git('add', str(a))
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'change A')
    write('Assets/A/Nested/Code.cs', 'class B { int changed; }')
    empty.with_suffix('.asmdef.meta').write_text(f'guid: {GUIDS["Empty"]}\nchanged: yes\n')
    new = asm('Packages/com.example.embedded', 'New', ['B'], script=False)
    before = {path: path.read_bytes() for path in (a, b, c, empty, new, pkg)}
    preview = cli('normalize-refs', 'guid')
    assert 'would normalize 4 references in 3 files' in preview, preview
    assert {p: p.read_bytes() for p in before} == before
    data = json.loads(cli('normalize-refs', 'guid', '--json'))
    assert data['schema_version'] == 1 and not data['applied'] and data['count'] == 4
    assert next(f for f in data['files'] if f['path'] == a.as_posix())['references'] == [
        {'old': 'B', 'new': f'GUID:{GUIDS["B"]}'}, {'old': 'B', 'new': f'GUID:{GUIDS["B"]}'}]
    assert {p: p.read_bytes() for p in before} == before
    result = cli('normalize-refs', 'guid', '--apply', '--base=main')
    assert 'normalized 4 references in 3 files' in result, result
    assert a.read_bytes() == original.replace(
        b'"references" : [ "B",', b'"references" : [ "GUID:' + GUIDS['B'].encode() + b'",').replace(
        GUIDS['Pkg'].encode() + b'", "B" ]', GUIDS['Pkg'].encode() + b'", "GUID:' + GUIDS['B'].encode() + b'" ]')
    assert c.read_bytes() == before[c] and pkg.read_bytes() == before[pkg]
    assert json.loads(new.read_text())['references'] == [f'GUID:{GUIDS["B"]}']
    assert 'normalized 0 references in 0 files' in cli('normalize-refs', 'guid', '--apply')
    result = cli('normalize-refs', 'string', '--apply')
    assert 'normalized 5 references in 3 files' in result, result
    assert json.loads(a.read_bytes())['references'] == ['B', 'Pkg', 'B']
    assert c.read_bytes() == before[c] and pkg.read_bytes() == before[pkg]
    assert 'normalized 0 references in 0 files' in cli('normalize-refs', 'string', '--apply')

    # Nested assembly changes do not select the parent; an asmref source selects its target.
    git('reset', '--hard', 'main')
    new.unlink(); Path(str(new) + '.meta').unlink()
    write('Assets/A/Nested/Code.cs', 'class B { int changed; }')
    assert 'would normalize 0 references in 0 files' in cli('normalize-refs', 'guid')
    write('Assets/Shared/Code.cs', 'class Shared { int changed; }')
    assert 'would normalize 2 references in 1 file' in cli('normalize-refs', 'guid')
    git('reset', '--hard', 'main')
    Path('Assets/A/Code.cs').unlink()
    assert 'would normalize 2 references in 1 file' in cli('normalize-refs', 'guid')
    git('reset', '--hard', 'main')
    git('mv', 'Assets/A/Code.cs', 'Assets/A/Nested/Moved.cs')
    assert 'would normalize 2 references in 1 file' in cli('normalize-refs', 'guid')

    # Validate all selected files before writing even when earlier files are convertible.
    def blocked(ref, expected, *, meta=True):
        a.write_bytes(original)
        empty.write_text(json.dumps({'name': 'Empty', 'references': [ref]}))
        if not meta:
            Path(str(b) + '.meta').unlink()
        saved = a.read_bytes(), empty.read_bytes()
        assert expected in cli('normalize-refs', 'guid', '--apply', code=1)
        assert (a.read_bytes(), empty.read_bytes()) == saved
        if not meta:
            write(str(b) + '.meta', f'guid: {GUIDS["B"]}')

    blocked('Missing', 'unresolved reference Missing')
    blocked('GUID:unknown', 'unresolved reference GUID:unknown')
    for invalid in (None, 'B', [None], [42]):
        empty.write_text(json.dumps({'name': 'Empty', 'references': invalid}))
        saved = a.read_bytes()
        assert 'invalid references' in cli('normalize-refs', 'guid', '--apply', code=1)
        assert a.read_bytes() == saved
    blocked('B', 'no .asmdef.meta GUID for B', meta=False)
    duplicate = asm('Library/PackageCache/com.other@2', 'B', script=False)
    blocked('B', 'ambiguous reference')
    duplicate.unlink(); Path(str(duplicate) + '.meta').unlink()
    # Duplicate GUIDs are rejected even when both names are otherwise unique.
    write(str(c) + '.meta', f'guid: {GUIDS["B"]}')
    blocked('B', 'ambiguous reference')
    write(str(c) + '.meta', f'guid: {GUIDS["C"]}')
    empty.write_text(json.dumps({'name': 'Empty', 'references': []}))
    pkg.unlink(); Path(str(pkg) + '.meta').unlink()
    blocked('B', 'unresolved reference GUID:')
    for args in ((), ('wrong',), ('string', 'guid'), ('string', '--only', 'B'), ('guid', '--bad')):
        cli('normalize-refs', *args, code=1)
    assert 'no merge-base' in cli('normalize-refs', 'guid', '--base', 'missing-base', code=1)

# A failed write or interruption restores all edited files through main's existing rollback path.
loader = importlib.machinery.SourceFileLoader('normalize_check', str(TOOL))
tool = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(tool)
with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
    a = asm('Assets/A', 'A', ['B'])
    b = asm('Assets/B', 'B')
    empty = asm('Assets/Empty', 'Empty', ['B'], script=False)
    baseline = {path: path.read_bytes() for path in (a, empty)}
    real_write = tool.write_edit
    for failure in (OSError('write failed'), KeyboardInterrupt()):
        calls = []
        def fail_second(path, raw, text):
            real_write(path, raw, text)
            calls.append(path)
            if len(calls) == 2:
                raise failure
        with patch.object(tool, 'branch_changes', return_value=([a.as_posix(), empty.as_posix()], 'base main')), \
             patch.object(tool, 'foreign_asmdefs', return_value=[]), \
             patch.object(tool, 'write_edit', side_effect=fail_second), \
             contextlib.redirect_stdout(io.StringIO()):
            try:
                tool.main(['normalize-refs', 'guid', '--apply'])
                raise AssertionError('failure accepted')
            except (SystemExit, KeyboardInterrupt):
                pass
        assert {p: p.read_bytes() for p in baseline} == baseline
        assert not tool.EDITED

print('✓ normalize-refs CLI: branch scope, both formats, packages, bytes, no-op, preflight failures, rollback')
