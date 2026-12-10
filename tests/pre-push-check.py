#!/usr/bin/env python3
"""The Git gate runs every native check and propagates any failure."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as tmp:
    repo=Path(tmp)
    (repo/'githooks').mkdir();(repo/'tests').mkdir()
    shutil.copy2(root/'githooks/pre-push',repo/'githooks/pre-push')
    shutil.copy2(root/'tests/run.py',repo/'tests/run.py')
    for name,code in [('a',1),('b',2),('c',0)]:
        (repo/f'tests/{name}-check.py').write_text(f"from pathlib import Path\nimport sys\nPath({str(repo/name)!r}).touch()\nprint('{name}-OUTPUT')\nsys.exit({code})\n",encoding='utf-8')
    result=subprocess.run([sys.executable,str(repo/'githooks/pre-push')],capture_output=True,text=True)
    assert result.returncode==1 and all((repo/name).exists() for name in 'abc'),(result.stdout,result.stderr)
    assert 'a-OUTPUT' in result.stdout and 'b-OUTPUT' in result.stdout
    assert 'c-OUTPUT' not in result.stdout
    for name in 'abc':
        (repo/f'tests/{name}-check.py').write_text('print("success")\n',encoding='utf-8')
    result=subprocess.run([sys.executable,str(repo/'githooks/pre-push')],capture_output=True,text=True)
    assert result.returncode==0 and '0 failed' in result.stdout,(result.stdout,result.stderr)
    assert 'success' not in result.stdout
    for path in (repo/'tests').glob('*-check.py'):path.unlink()
    result=subprocess.run([sys.executable,str(repo/'githooks/pre-push')],capture_output=True,text=True,encoding='utf-8')
    assert result.returncode==1 and 'no self-checks' in result.stdout
print('✓ pre-push runs all checks and rejects failures or empty suites')
