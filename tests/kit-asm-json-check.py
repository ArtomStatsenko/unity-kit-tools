#!/usr/bin/env python3
"""Machine output stays parseable and reports actual results without Unity."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import tempfile

script = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bin', 'kit-asm'))
loader = importlib.machinery.SourceFileLoader('asm_json', script)
asm = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(asm)

with tempfile.TemporaryDirectory() as tmp:
    for args, status in [(['reset', '--json'], 0), (['reset', '--json', '--bad'], 1)]:
        result = subprocess.run([os.sys.executable, script, *args], cwd=tmp, capture_output=True, text=True)
        payload = json.loads(result.stdout)
        assert result.returncode == payload['exit_code'] == status
        assert payload['action'] == 'reset'
    assert payload['error']

asm.setup = lambda: None
asm.load = lambda: ({}, {})
asm.branch_changes = lambda base: ([], 'test')
asm.touched = lambda changed, info: ([], [])
asm.LAST_BASE = 'base'
with contextlib.redirect_stdout(io.StringIO()):
    asm.JSON_RESULT.clear()
    asm.check(False)
    assert asm.JSON_RESULT['assemblies'] == [] and asm.JSON_RESULT['base'] == 'base'
    asm.JSON_RESULT.clear()
    asm.compile_branch()
    assert asm.JSON_RESULT['compiled'] == [] and asm.JSON_RESULT['errors'] == []
asm.load = lambda: ({'A': {'d': {'noEngineReferences': True, 'references': ['B']}}}, {})
asm.cached_unused = lambda: {}
with contextlib.redirect_stdout(io.StringIO()):
    asm.JSON_RESULT.clear()
    try:
        asm.core([])
    except SystemExit as stop:
        assert stop.code == 1
    assert asm.JSON_RESULT['blocked'] == {'A': {'B': ()}}

# Exercise real file edits, with compiler scanning controlled to avoid requiring Unity.
with tempfile.TemporaryDirectory() as tmp:
    source = os.path.join(tmp, 'A.cs')
    original = 'using Unused;\nclass A {}\n'
    info = {'A': {'dir': tmp, 'path': os.path.join(tmp, 'A.asmdef'), 'd': {'references': []}}}
    asm.load = lambda: (info, {})
    asm.touched = lambda changed, info: (['A'], [source])
    asm.sdk_roslyn = lambda: ('test', '', [])
    asm.unity_version = lambda: 'test'
    asm.template_note = lambda: ''
    asm.input_snapshot = lambda names, **kwargs: {}
    asm.read_cache = lambda: {}
    asm.rebuild = lambda names, strict=False, diagnostics=None: ([], [], [], [], []) if strict else None
    asm.scan_usings = lambda *args: ([('A', source, 1)], {})
    asm.scan = lambda *args: ({}, {}, {})
    asm.missing_refs = lambda *args: {}
    for verified in (True, False):
        with open(source, 'w') as stream:
            stream.write(original)
        def verify(paths):
            if verified:
                asm.EDITED.clear()
            else:
                asm.restore_edits()
            return verified
        asm.verify_edits = verify
        asm.JSON_RESULT.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                asm.main(['fix', '--json'])
            except SystemExit as stop:
                assert stop.code == (0 if verified else 1)
        with open(source) as stream:
            assert stream.read() == ('class A {}\n' if verified else original)
        assert asm.JSON_RESULT['edited'] == ([source] if verified else [])
        assert asm.JSON_RESULT['verified'] is verified
    with open(source, 'w') as stream:
        stream.write(original)
    try:
        asm.main(['fix', '--json', '--apply'])
    except SystemExit as stop:
        assert 'unknown flag' in str(stop.code)
    else:
        raise AssertionError('invalid option accepted')
    with open(source) as stream:
        assert stream.read() == original

for args in (['refs', '--json', '--only', '--apply'], ['fix', '--json', '--base', '--apply']):
    try:
        asm.main(args)
    except SystemExit as stop:
        assert 'needs a' in str(stop.code)
    else:
        raise AssertionError('missing option value accepted')
print('✓ kit-asm JSON self-check')

# Compile the actual edited files with the installed .NET SDK; Unity's compiler is not involved.
import shutil
if shutil.which('dotnet'):
    with tempfile.TemporaryDirectory() as tmp:
        project = os.path.join(tmp, 'Fixture.csproj')
        source = os.path.join(tmp, 'Fixture.cs')
        with open(project, 'w') as stream:
            stream.write('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>')
        with open(os.path.join(tmp, 'NuGet.Config'), 'w') as stream:
            stream.write('<configuration><packageSources><clear /></packageSources></configuration>')
        info = {'A': {'dir': tmp, 'path': project, 'd': {'references': []}}}
        asm.load = lambda: (info, {})
        asm.touched = lambda changed, info: (['A'], [source])
        def verify_dotnet(paths):
            result = subprocess.run(['dotnet', 'build', project, '--nologo'], capture_output=True, text=True)
            if result.returncode:
                asm.restore_edits()
                return False
            asm.EDITED.clear()
            return True
        asm.verify_edits = verify_dotnet
        for code, expected in [('class Fixture {}', 0), ('class Fixture { syntax error }', 1)]:
            original = 'using System.Text;\n' + code + '\n'
            with open(source, 'w') as stream:
                stream.write(original)
            asm.JSON_RESULT.clear()
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    asm.main(['fix', '--json'])
                except SystemExit as stop:
                    assert stop.code == expected
            with open(source) as stream:
                assert stream.read() == (code + '\n' if expected == 0 else original)
            assert asm.JSON_RESULT['verified'] is (expected == 0)
    print('✓ kit-asm .NET edit verification')

asm.load = lambda: ({'A': {'dir': 'A'}}, {})
asm.touched = lambda changed, info: (['A'], [])
asm.dependents = lambda targets: targets
asm.scripts = lambda directory: ['A.cs']
asm.run_all = lambda *args, **kwargs: [(None, '')]
asm.JSON_RESULT.clear()
with contextlib.redirect_stdout(io.StringIO()):
    try:
        asm.compile_branch()
    except SystemExit as stop:
        assert stop.code == 1
assert asm.JSON_RESULT['status'] == 'incomplete' and asm.JSON_RESULT['no_response'] == ['A']
for args in (['refs', '--json', '--only=--json'], ['fix', '--json', '--base=--json'], ['refs', '--json', '--only=,']):
    try:
        asm.main(args)
    except SystemExit:
        pass
    else:
        raise AssertionError('invalid option value accepted')

with tempfile.TemporaryDirectory() as tmp:
    for args in (["core"], ["compile"], ["check"], ["reset", "--bad"]):
        def invoke(*flags):
            return subprocess.run([os.sys.executable, script, *args, *flags], cwd=tmp,
                                  capture_output=True, encoding="utf-8", timeout=10)

        plain = invoke("--json")
        streamed = invoke("--json", "--progress=jsonl")
        assert plain.returncode == streamed.returncode
        assert json.loads(plain.stdout) == json.loads(streamed.stdout)
        events = [json.loads(line) for line in streamed.stderr.splitlines()]
        assert events[0]["event"] == "started" and events[-1]["event"] == "finished"
        assert events[-1]["exit_code"] == streamed.returncode
        assert any(e.get("phase") == f"kit-asm {args[0]}" for e in events)
        assert "\x1b" not in streamed.stdout + streamed.stderr
        if args == ["check"]:
            logs = [e["message"] for e in events if e["event"] == "log"]
            assert logs[-3:-1] == ["Check result", "✗ Check failed"] and logs[-1].startswith("Total · ")
            assert json.loads(streamed.stdout)["error"]
