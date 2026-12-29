#!/usr/bin/env python3
"""Project-independent assembly discovery and csproj ownership; no Unity or shell needed."""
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

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader('generic_csproj_check', str(ROOT / 'bin/kit-csproj'))
csproj = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(csproj)

with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
    subprocess.run(['git', 'init', '-q'], check=True)
    files = {
        'Assets/Runtime/R.asmdef': json.dumps({'name': 'Acme.Runtime'}),
        'Assets/Runtime/R.asmdef.meta': 'guid: runtime',
        'Assets/Runtime/R.cs': 'class R { }',
        'Assets/Runtime/Nested/N.asmdef': json.dumps({'name': 'Other.Runtime'}),
        'Assets/Runtime/Nested/N.cs': 'class N { }',
        'Assets/Routed/Routed.asmref': json.dumps({'reference': 'GUID:runtime'}),
        'Assets/Routed/Extra.cs': 'class Extra { }',
        'Assets/Runtime/Unresolved/U.asmref': json.dumps({'reference': 'Missing.Runtime'}),
        'Assets/Runtime/Unresolved/Ignored.cs': 'class NotRuntime { }',
        'Packages/com.example.embedded/Tests/T.asmdef': json.dumps({'name': 'Example.Tests'}),
        'Packages/com.example.embedded/Tests/T.cs': 'class T { }',
    }
    for path, text in files.items():
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding='utf-8')
    owned, refs, _ = csproj.project_inputs(tmp)
    assert owned == {
        'Acme.Runtime': {'Assets/Runtime/R.cs', 'Assets/Routed/Extra.cs'},
        'Other.Runtime': {'Assets/Runtime/Nested/N.cs'},
        'Example.Tests': {'Packages/com.example.embedded/Tests/T.cs'},
    }, owned
    Path('Acme.Runtime.csproj').write_bytes(b'\xef\xbb\xbf<Project>\r\n  <Compile Include="Assets\\Runtime\\R.cs" />\r\n</Project>\r\n')
    result = csproj.sync(tmp, 'Acme.Runtime', owned['Acme.Runtime'], refs, False, {})
    assert result['added'] == ['Assets/Routed/Extra.cs'] and not result['removed'], result
    text = Path('Acme.Runtime.csproj').read_bytes()
    assert b'Assets\\Runtime\\R.cs' in text and b'Assets/Routed/Extra.cs' in text, text
    assert text.startswith(b'\xef\xbb\xbf') and text.count(b'\r\n') == 4, text
    assert not csproj.sync(tmp, 'Acme.Runtime', owned['Acme.Runtime'], refs, False, {})['added']
    try:
        csproj.main(['Runtime'])
        raise AssertionError('ambiguous suffix accepted')
    except SystemExit as stop:
        assert 'ambiguous asm Runtime: Acme.Runtime, Other.Runtime' in str(stop.code), stop
    with contextlib.redirect_stdout(io.StringIO()):
        assert csproj.main(['Acme.Runtime']) == 0
    Path('Packages/com.example.embedded/Tests/T.asmdef').write_text('{"name":"Acme.Runtime"}', encoding='utf-8')
    try:
        csproj.project_inputs(tmp)
        raise AssertionError('duplicate assembly name accepted')
    except SystemExit as stop:
        assert 'duplicate asm name' in str(stop.code), stop

print('✓ generic project discovery, suffix validation, asmref ownership and native csproj paths')
