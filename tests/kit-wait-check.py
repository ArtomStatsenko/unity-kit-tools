#!/usr/bin/env python3
from concurrent.futures import ThreadPoolExecutor
import contextlib
import importlib.machinery
import importlib.util
import io
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

TOOL=Path(__file__).resolve().parent.parent/'bin/kit-wait'
START='Starting: /editor/bee_backend --ipc\n'
OK='*** Tundra build success (3.44 seconds), 6 items updated\n'
BAD='*** Tundra build failed (9.64 seconds), 327 items updated\n'
cases=[
    ('clean',START+OK,0,'✓ compiled clean'),
    ('large tail',START+OK+'x'*1000000,0,'✓ compiled clean'),
    ('errors',START+'A.cs(1,2): error CS1061: no\n'+BAD+'A.cs(1,2): error CS1061: no\n',1,'✗ 1 error CS'),
    ('no location',START+BAD+"error CS2001: Source file 'x' could not be found.\n",1,'✗ 1 error CS'),
    ('no error',START+BAD,1,'✗ the build failed'),
    ('newer success',START+'error CS1061: no\n'+BAD+START+OK,0,'✓ compiled clean'),
    ('not our compile',OK,5,'✗ no compile started'),
    ('additional run',START+'Tundra requires additional run\n'+START+OK,0,'✓ compiled clean'),
    ('quoted success',START+'message: "Tundra build success"\n',5,'✗ a compile started'),
    ('quoted failure',START+'message: "Tundra build failed"\n',5,'✗ a compile started'),
    ('quoted failure then success',START+'message: "Tundra build failed"\n'+OK,0,'✓ compiled clean'),
    ('elapsed suffix',START+'*** Tundra build success (23.19 seconds - 0:00:23), 100 items updated, 200 evaluated\n',0,'✓ compiled clean'),
    ('item summary',START+'*** Tundra build success. 100 items\n',0,'✓ compiled clean'),
    ('punctuated item summary',START+'*** Tundra build success. 100 items.\n',0,'✓ compiled clean'),
    ('whitespace failure',START+'  *** Tundra build failed (9.64 seconds), 327 items updated \t\n',1,'✗ the build failed'),
]
with tempfile.TemporaryDirectory() as tmp:
    def check(case):
        name,text,code,prefix=case
        log=Path(tmp)/name;log.write_text(text,encoding='utf-8')
        result=subprocess.run([sys.executable,str(TOOL),'--from','0','--timeout','1'],env=dict(os.environ,UT_EDITOR_LOG=str(log)),capture_output=True,text=True,encoding='utf-8')
        assert result.returncode==code and result.stdout.splitlines()[-2].startswith(prefix) and result.stdout.splitlines()[-1].startswith("Total · "),(name,result.stdout,result.stderr)
    with ThreadPoolExecutor() as pool:
        list(pool.map(check,cases))
    for name, text, code, outcome in [
        ('ok', START+OK, 0, 'success'),
        ('bad', START+'error CS1000: failed\n'+BAD, 1, 'compile_errors'),
        ('failed', START+BAD, 1, 'build_failed'),
        ('idle', '', 5, 'timeout'),
        ('prefix', START+'*** Tundra build success was expected\n', 5, 'timeout'),
        ('quoted-failure-success', START+'"Tundra build failed"\n'+OK, 0, 'success'),
        ('whitespace-failure', START+'  Tundra build failed \t\n', 1, 'build_failed'),
    ]:
        path = Path(tmp)/('json-'+name); path.write_text(text, encoding='utf-8')
        result = subprocess.run([sys.executable,str(TOOL),'--json','--from','0','--timeout','0'], env=dict(os.environ,UT_EDITOR_LOG=str(path)), capture_output=True,text=True)
        data = json.loads(result.stdout)
        assert result.returncode == code and data['outcome'] == outcome and data['path'] == str(path.resolve()) and data['schema_version'] == 1
        if name == 'bad': assert data['error_count'] == 1 and len(data['errors']) == 1
    log=Path(tmp)/'live';log.write_bytes(b'')
    env=dict(os.environ,UT_EDITOR_LOG=str(log),TMPDIR=tmp,TEMP=tmp,TMP=tmp)
    ready=Path(tmp)/'waiting-ready'
    harness=Path(tmp)/'wait-harness.py'
    harness.write_text(
        "import importlib.machinery, importlib.util, sys\nfrom pathlib import Path\n"
        + f"loader=importlib.machinery.SourceFileLoader('wait_check', {str(TOOL)!r})\n"
        + "module=importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))\nloader.exec_module(module)\n"
        + f"module.platform.focus_editor=lambda: Path({str(ready)!r}).write_text('ready') or True\n"
        + "sys.exit(module.main(['--focus','--timeout','3']))\n", encoding='utf-8')
    process=subprocess.Popen([sys.executable,str(harness)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8')
    try:
        deadline=time.monotonic()+10
        while not ready.exists() and process.poll() is None and time.monotonic()<deadline:
            time.sleep(0.02)
        assert ready.exists(), 'Waiter did not reach its post-offset focus hook'
        with log.open('a',encoding='utf-8') as stream: stream.write(OK)
        output,error=process.communicate(timeout=5)
        assert process.returncode==0 and '✓ compiled clean' in output,(output,error)
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate()
    mark=subprocess.run([sys.executable,str(TOOL),'mark'],env=env,capture_output=True,text=True)
    assert mark.returncode==0 and 'marked at byte' in mark.stdout
    mark_json=subprocess.run([sys.executable,str(TOOL),'mark','--json'],env=env,capture_output=True,text=True)
    assert mark_json.returncode == 0 and json.loads(mark_json.stdout)['outcome'] == 'marked'
    log.write_bytes(b'x' * 300 + b'\n')
    subprocess.run([sys.executable, str(TOOL), 'mark'], env=env, check=True, capture_output=True)
    log.write_text(START + 'log data\n' * 100 + OK, encoding='utf-8')
    result = subprocess.run([sys.executable, str(TOOL), '--timeout', '0', '--json'], env=env, capture_output=True, text=True)
    assert result.returncode == 0 and json.loads(result.stdout)['outcome'] == 'success', result.stdout
    # A mark belongs to the selected path and file identity, so an existing compile in another
    # log or a replacement file cannot be mistaken for the marked session.
    other = Path(tmp) / 'other-log'
    log.write_bytes(b'')
    assert subprocess.run([sys.executable,str(TOOL),'mark'],env=env,capture_output=True).returncode == 0
    other.write_text(START + OK, encoding='utf-8')
    other_env = dict(env, UT_EDITOR_LOG=str(other))
    result=subprocess.run([sys.executable,str(TOOL),'--timeout','0'],env=other_env,capture_output=True,text=True,encoding='utf-8')
    assert result.returncode==5 and 'no compile started' in result.stdout,(result.stdout,result.stderr)
    replacement = log.with_name('larger-replacement')
    replacement.write_text(START + OK, encoding='utf-8')
    os.replace(replacement, log)
    result=subprocess.run([sys.executable,str(TOOL),'--timeout','0'],env=env,capture_output=True,text=True,encoding='utf-8')
    assert result.returncode==0 and '✓ compiled clean' in result.stdout,(result.stdout,result.stderr)
    missing = Path(tmp) / 'missing-log'
    missing_env = dict(env, UT_EDITOR_LOG=str(missing))
    result=subprocess.run([sys.executable,str(TOOL),'mark'],env=missing_env,capture_output=True,text=True,encoding='utf-8')
    assert result.returncode==0 and 'marked at byte 0' in result.stdout,(result.stdout,result.stderr)
    missing.write_text(START + OK, encoding='utf-8')
    result=subprocess.run([sys.executable,str(TOOL),'--timeout','0'],env=missing_env,capture_output=True,text=True,encoding='utf-8')
    assert result.returncode==0 and '✓ compiled clean' in result.stdout,(result.stdout,result.stderr)
    # A truncated/rotated log resets the prior offset.
    log.write_text(START+OK,encoding='utf-8')
    result=subprocess.run([sys.executable,str(TOOL),'--from','999999','--timeout','0'],env=env,capture_output=True,text=True,encoding='utf-8')
    assert result.returncode==0,result.stdout
    # Rotation/truncation during the settle reread must not erase a completed failure.
    loader = importlib.machinery.SourceFileLoader('wait_settle_check', str(TOOL))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    saved = Path(tmp) / 'atomic.mark'
    saved.write_text('{"offset":1}', encoding='utf-8')
    original_read = Path.read_text
    def publish_next(path, *args, **kwargs):
        saved.write_text('{"offset":2}', encoding='utf-8')
        return original_read(path, *args, **kwargs)
    with patch.object(Path, 'read_text', publish_next):
        assert module.consume_mark(saved)['offset'] == 1
    assert module.consume_mark(saved)['offset'] == 2
    log.write_text(START + 'ordinary log line\n' * 4000 + 'Tundra build succ', encoding='utf-8')
    reader = module.CompileLog(0, module.file_identity(log.stat()), True)
    with patch.object(reader, 'line', wraps=reader.line) as calls:
        assert not reader.poll(log)
        assert not reader.poll(log) and calls.call_count == 4002
        with log.open('ab') as stream:
            stream.write(b'ess')
        assert reader.poll(log) and calls.call_count == 4003
        with log.open('ab') as stream:
            stream.write(b'\nA.cs(1,2): error CS1000: late error\n')
        assert 'late error' in reader.poll(log) and calls.call_count == 4005
    # A copytruncate followed by immediate growth can preserve the inode and exceed the cursor.
    log.write_text(START + 'pending\n', encoding='utf-8')
    reader = module.CompileLog(0, module.file_identity(log.stat()), True)
    assert not reader.poll(log)
    log.write_text(START + OK + 'unrelated\n' * 20, encoding='utf-8')
    assert reader.poll(log)
    for mutation in ('truncate', 'rotate'):
        for label, text, expected, verdict in (
            ('compiler error', START + 'A.cs(1,2): error CS1000: failed\n' + BAD, 1, '✗ 1 error CS'),
            ('failed build', START + BAD, 1, '✗ the build failed'),
            ('clean build', START + OK, 0, '✓ compiled clean'),
        ):
            log.write_text(text, encoding='utf-8')
            def settle(seconds):
                assert seconds == 0.2
                if mutation == 'rotate':
                    replacement = log.with_name('replacement')
                    replacement.write_text('', encoding='utf-8')
                    os.replace(replacement, log)
                else:
                    log.write_text('', encoding='utf-8')
            output = io.StringIO()
            with patch.dict(os.environ, UT_EDITOR_LOG=str(log)), patch.object(module.time, 'sleep', side_effect=settle) as sleep, contextlib.redirect_stdout(output):
                code = module.main(['--from', '0', '--timeout', '0'])
            assert sleep.call_count == 1
            assert code == expected and output.getvalue().splitlines()[-2].startswith(verdict) and output.getvalue().splitlines()[-1].startswith("Total · "), (mutation, label, code, output.getvalue())

    for bare in ('success', 'failed'):
        for completion in (False, True):
            log.write_text(START + 'Tundra build ' + bare, encoding='utf-8')
            def settle_append(seconds):
                assert seconds == 0.2
                assert sleep.call_count <= 3
                with log.open('a', encoding='utf-8') as stream:
                    if sleep.call_count == 1:
                        stream.write(' was expected\n')
                    elif sleep.call_count == 2 and completion:
                        stream.write(OK)
            output = io.StringIO()
            with patch.dict(os.environ, UT_EDITOR_LOG=str(log)), patch.object(module.time, 'sleep', side_effect=settle_append) as sleep, patch.object(module.time, 'monotonic', return_value=0), contextlib.redirect_stdout(output):
                code = module.main(['--from', '0', '--timeout', '1' if completion else '0'])
            assert code == (0 if completion else 5), (bare, completion, code, output.getvalue())
            assert ('✓ compiled clean' if completion else '✗ a compile started but did not finish') in output.getvalue()
            assert sleep.call_count == (3 if completion else 1)

    for bare, expected in (('success', 0), ('failed', 1)):
        log.write_text(START + 'Tundra build ' + bare, encoding='utf-8')
        with patch.dict(os.environ, UT_EDITOR_LOG=str(log)), patch.object(module.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()):
            assert module.main(['--from', '0', '--timeout', '0']) == expected

    log.write_text('', encoding='utf-8')
    clock = iter([0, 0, 1, 60, 61, 121, 122])

    def poll_sleep(_):
        log.write_text(START, encoding='utf-8')

    output, updates = io.StringIO(), io.StringIO()
    with patch.dict(os.environ, UT_EDITOR_LOG=str(log)), patch.object(module.time, 'monotonic', side_effect=clock), patch.object(module.time, 'sleep', side_effect=poll_sleep), contextlib.redirect_stdout(output), contextlib.redirect_stderr(updates):
        code = module.main(['--from', '0', '--timeout', '122'])
    assert code == 5 and '✗ a compile started but did not finish' in output.getvalue()
    assert updates.getvalue().splitlines() == [
        'kit-wait · waiting for compile · 0s',
        'kit-wait · compiling · 1s',
        'kit-wait · compiling · 61s',
        'kit-wait · compiling · 121s',
    ]

    for args in [('--timeout', 'invalid'), ('--from', '-1'), ('--unknown',)]:
        invalid=subprocess.run([sys.executable,str(TOOL),'--timeout','0',*args],env=env,capture_output=True,text=True,encoding='utf-8',timeout=5)
        assert invalid.returncode==1 and 'error:' in invalid.stderr,(args,invalid.returncode,invalid.stdout,invalid.stderr)
        invalid=subprocess.run([sys.executable,str(TOOL),'--json',*args],env=env,capture_output=True,text=True,timeout=5)
        assert invalid.returncode == 1 and json.loads(invalid.stdout)['outcome'] == 'invalid_arguments'
print('✓ compiler log verdicts, duplicates, rotation, explicit marks and bounded timeout')
