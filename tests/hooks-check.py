#!/usr/bin/env python3
from pathlib import Path
from contextlib import closing
import json
import hashlib
import importlib.util
import os
import subprocess
import sqlite3
import time
import sys
import tempfile

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root/'hooks'))
spec = importlib.util.spec_from_file_location('csharpier_edit', root/'hooks'/'csharpier-on-edit.py')
edit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edit)
assert edit.shell_files(r'"C:\tools\kit-sub.cmd" "C:\work dir\File.cs" a b', windows=True) == [r'C:\work dir\File.cs']
assert edit.shell_files(r'kit-sub --dry-run C:\work\File.cs a b', windows=True) == []

def hook(name, data, env=None):
    command = [sys.executable, env['HOOK_WRAPPER'], str(root/'hooks'/name)] if env and name == 'csharpier-on-stop.py' and 'HOOK_WRAPPER' in env else [sys.executable, str(root/'hooks'/name)]
    result = subprocess.run(command, input=json.dumps(data), capture_output=True,
                            text=True, env=env)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout.strip() else {}

def data(cmd, cwd):
    return dict(tool_name='Bash', session_id='test', cwd=str(cwd), tool_input=dict(command=cmd))

with tempfile.TemporaryDirectory() as tmp:
    repo = Path(tmp)
    subprocess.run(['git','init','-q','-b','main',tmp],check=True)
    assert hook('check-branch-name.py', data('gh pr create --fill',repo)) == {}
    env=dict(os.environ,KIT_BRANCH_PATTERN=r'(feat|fix)/.+')
    assert hook('check-branch-name.py',data('gh pr create --fill',repo),env)['hookSpecificOutput']['permissionDecision']=='deny'
    assert 'additionalContext' in hook('check-branch-name.py',data('git push',repo),env)['hookSpecificOutput']
    assert 'additionalContext' in hook('check-branch-name.py',data('git push; echo done',repo),env)['hookSpecificOutput']
    assert hook('check-branch-name.py',data('git push origin HEAD:fix/x',repo),env)=={}
    assert hook('check-branch-name.py',data('gh pr create --repo a/b',repo),env)=={}
    assert hook('check-branch-name.py',data('gh pr create; echo done',repo),env)['hookSpecificOutput']['permissionDecision']=='deny'
    subprocess.run(['git','checkout','-qb','fix/example'],cwd=repo,check=True)
    assert hook('check-branch-name.py',data('gh pr create',repo),env)=={}
    for command in ['kit-unity Foo | tail -3','UT_SRC=/x kit-test A 2>&1 | grep ok','kit-test A; echo ${PIPESTATUS[0]}','kit-test; kit-test | tail -1']:
        assert hook('warn-test-wrap.py',data(command,repo))
    for command in ['cat bin/kit-test | head','python tests/kit-test-check.py | tail','kit-test A']:
        assert hook('warn-test-wrap.py',data(command,repo))=={}
    sys.path.insert(0,str(root/'hooks'))
    from _common import session_file
    user = str(os.getuid()) if hasattr(os, 'getuid') else hashlib.sha256(str(Path.home()).encode()).hexdigest()[:16]
    event=dict(tool_name='Edit',session_id='../../malicious/name',cwd=tmp,tool_input=dict(file_path='A.cs'))
    env = dict(os.environ, TMPDIR=tmp)
    # The hook processes use an isolated queue in TMPDIR.
    def rows():
        import hashlib
        token = hashlib.sha256(event['session_id'].encode()).hexdigest()[:24]
        path = repo / f'kit-csharpier-user-{user}' / f'{token}.sqlite'
        if not path.exists():
            return []
        with closing(sqlite3.connect(path)) as db:
            return db.execute('SELECT path FROM edits ORDER BY path').fetchall()
    hook('csharpier-on-stop.py',event,env)
    private = repo / f'kit-csharpier-user-{user}'
    assert not private.exists()
    hook('csharpier-on-edit.py',event,env)
    if os.name != 'nt':
        assert private.stat().st_mode & 0o077 == 0
    assert rows()==[(str(repo/'A.cs'),)]
    event.update(tool_name='Bash',tool_input=dict(command='kit-sub --all --dry-run --json "Two File.cs" a b'))
    hook('csharpier-on-edit.py',event,env)
    assert rows()==[(str(repo/'A.cs'),)]
    odd = repo / ('Line break.cs' if os.name == 'nt' else 'Line\nbreak.cs')
    odd.write_text('class A {}')
    event.update(tool_name='Edit',tool_input=dict(file_path=str(odd)))
    hook('csharpier-on-edit.py',event,env)
    assert (str(odd),) in rows()
    processes=[]
    for i in range(16):
        edited=dict(event, tool_input=dict(file_path=f'parallel-{i}.cs'))
        process=subprocess.Popen([sys.executable,str(root/'hooks'/'csharpier-on-edit.py')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        process.stdin.write(json.dumps(edited)); process.stdin.close()
        processes.append(process)
    assert all(process.wait(timeout=10)==0 for process in processes)
    assert all((str(repo/f'parallel-{i}.cs'),) in rows() for i in range(16))
    # Replace only the formatter call inside the hook process, using Python on every OS.
    wrapper = repo/'hook-wrapper.py'
    wrapper.write_text('''import json, os, runpy, subprocess, sys, time
from pathlib import Path
def fake(args, cwd=None, **kwargs):
    with open(os.environ["CALLS"], "a", encoding="utf-8") as stream:
        stream.write(json.dumps(str(Path(cwd).resolve())) + "\\n")
    Path(os.environ["STARTED"]).touch()
    while Path(os.environ["WAIT"]).exists(): time.sleep(.05)
    return subprocess.CompletedProcess(args, int(os.environ.get("FAIL", "0")))
subprocess.run = fake
sys.path.insert(0, str(Path(sys.argv[1]).parent))
runpy.run_path(sys.argv[1], run_name="__main__")
''')
    env.update(HOOK_WRAPPER=str(wrapper), CALLS=str(repo/'calls'), STARTED=str(repo/'started'), WAIT=str(repo/'wait'), FAIL='1')
    hook('csharpier-on-stop.py',event,env)
    assert (str(repo/'A.cs'),) not in rows()
    assert (str(odd),) in rows()
    env['FAIL']='0'
    (repo/'started').unlink()
    (repo/'wait').touch()
    stop=subprocess.Popen([sys.executable,str(wrapper),str(root/'hooks'/'csharpier-on-stop.py')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    stop.stdin.write(json.dumps(event)); stop.stdin.close()
    for _ in range(200):
        if (repo/'started').exists(): break
        time.sleep(.01)
    assert (repo/'started').exists()
    hook('csharpier-on-edit.py',event,env)
    hook('csharpier-on-stop.py',event,env)  # A second Stop cannot format the same snapshot.
    (repo/'wait').unlink()
    assert stop.wait(timeout=10)==0
    assert (str(odd),) in rows()
    hook('csharpier-on-stop.py',event,env)
    assert (str(odd),) not in rows()
    # Each project gets its own formatter invocation and working directory.
    for name in ('one','two'):
        project=repo/name
        (project/'.config').mkdir(parents=True)
        (project/'.config'/'dotnet-tools.json').write_text('{}')
        file=project/'File.cs'; file.write_text('class A {}')
        event['tool_input']['file_path']=str(file)
        hook('csharpier-on-edit.py',event,env)
    hook('csharpier-on-stop.py',event,env)
    calls=[json.loads(line) for line in (repo/'calls').read_text().splitlines()]
    assert str((repo/'one').resolve()) in calls and str((repo/'two').resolve()) in calls
if os.name != 'nt':
  with tempfile.TemporaryDirectory() as hostile:
      base=Path(hostile)
      outside=base/'outside'; outside.mkdir()
      (base/f'kit-csharpier-user-{user}').symlink_to(outside, target_is_directory=True)
      env=dict(os.environ, TMPDIR=hostile)
      event=dict(tool_name='Edit', session_id='hostile', cwd=hostile, tool_input=dict(file_path='A.cs'))
      result=subprocess.run([sys.executable,str(root/'hooks'/'csharpier-on-edit.py')],input=json.dumps(event),capture_output=True,text=True,env=env)
      assert result.returncode != 0 and not list(outside.iterdir())
print('✓ native hooks: opt-in branch policy, wrapper detection, C# edits and session paths')
