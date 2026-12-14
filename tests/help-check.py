#!/usr/bin/env python3
"""Help is contextual, non-mutating, available outside a project, and readable without ANSI."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
import kit_help

with tempfile.TemporaryDirectory() as folder:
    cwd = Path(folder)
    board = cwd / 'board.json'
    board.write_text('{"pid":1,"phase":"running"}')
    env = dict(os.environ, UT_STATUS_FILE=str(board), UT_HISTORY_FILE=str(cwd / 'history.jsonl'),
               UT_SRC=str(cwd / 'missing-project'), UT_UNITY=str(cwd / 'missing-editor'))
    baseline = {p.name: p.read_bytes() for p in cwd.iterdir()}
    for tool in kit_help.ROOTS:
        result = subprocess.run([sys.executable, str(ROOT / 'bin' / tool), '--capabilities'], cwd=cwd,
                                env=env, capture_output=True, text=True, timeout=10)
        assert result.returncode == 0 and not result.stderr, (tool, result.stdout, result.stderr)
        data = json.loads(result.stdout)
        assert data['schema_version'] == 1 and data['tool'] == tool
        assert data['usage'] and data['sections']['exit_codes'] and data['prerequisites']
        assert data['discovery']['side_effects'] == 'none'
        for flag in ('-h', '--help', '--help-all'):
            result = subprocess.run([sys.executable, str(ROOT / 'bin' / tool), flag], cwd=cwd,
                                    env=env, capture_output=True, text=True, timeout=10)
            assert result.returncode == 0, (tool, flag, result.stdout, result.stderr)
            assert tool in result.stdout and 'HELP\n' in result.stdout
            assert '\x1b[' not in result.stdout and not result.stderr, (tool, result.stderr)
    for tool, topics in kit_help.TOPICS.items():
        for topic in topics:
            for flag in ('-h', '--help'):
                result = subprocess.run([sys.executable, str(ROOT / 'bin' / tool), topic, flag], cwd=cwd,
                                        env=env, capture_output=True, text=True, timeout=10)
                assert result.returncode == 0, (tool, topic, result.stdout, result.stderr)
                assert result.stdout.startswith(f'{tool} {topic} —'), (tool, topic, result.stdout)
                assert 'USAGE\n' in result.stdout and not result.stderr
    assert {p.name: p.read_bytes() for p in cwd.iterdir()} == baseline, 'help mutated the working directory/board'
    # Replacement operands may literally be help flags, or the filename itself may be "help".
    target = cwd / 'help'
    target.write_text('before')
    for old, new in [('before', '-h'), ('-h', '--help'), ('--help', '--capabilities'),
                     ('--capabilities', 'after')]:
        result = subprocess.run([sys.executable, str(ROOT / 'bin' / 'kit-sub'), 'help', old, new],
                                cwd=cwd, capture_output=True, text=True, timeout=10)
        assert result.returncode == 0 and target.read_text() == new, (old, new, result.stdout, result.stderr)
    for tool, args in [('kit-asm', ['help', 'compile']), ('kit-unity', ['editmode', 'log', '-h']),
                       ('kit-csproj', ['SomeAssembly', '-h']), ('kit-sub', ['--all', '-h'])]:
        result = subprocess.run([sys.executable, str(ROOT / 'bin' / tool), *args], cwd=cwd,
                                capture_output=True, text=True, timeout=10)
        assert result.returncode == 0 and tool in result.stdout, (tool, args, result.stderr)

class Terminal(io.StringIO):
    def isatty(self):
        return True

for tool in kit_help.ROOTS:
    plain = kit_help.render(tool, color=False)
    colored = kit_help.render(tool, color=True)
    assert re.sub(r'\x1b\[[0-9;]*m', '', colored) == plain
    assert '\x1b[36m' in colored
    assert max(map(len, plain.splitlines())) <= 100, tool
with patch.dict(os.environ, {'TERM': 'xterm-256color'}, clear=True), contextlib.redirect_stdout(Terminal()):
    if os.name == 'nt':
        assert '\x1b[' not in kit_help.render('kit-test')
        os.environ['WT_SESSION'] = 'test-session'
    assert '\x1b[' in kit_help.render('kit-test')
    with patch.dict(os.environ, {'NO_COLOR': ''}):
        assert '\x1b[' not in kit_help.render('kit-test')
    with patch.dict(os.environ, {'TERM': 'dumb'}):
        assert '\x1b[' not in kit_help.render('kit-test')
for command in ('check', 'fix', 'compile', 'normalize-refs', 'refs', 'usings', 'engine', 'core', 'reset'):
    assert f'  \x1b[36m\x1b[1m{command}\x1b[0m ' in kit_help.render('kit-asm', color=True), command
assert '\x1b[33m  !' in kit_help.render('kit-test', color=True)
print('✓ grouped/contextual help for six tools; help does not execute commands; TTY/NO_COLOR; literal replacement operands')
