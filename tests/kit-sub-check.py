#!/usr/bin/env python3
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

TOOL = Path(__file__).resolve().parent.parent / 'bin/kit-sub'
with tempfile.TemporaryDirectory() as tmp:
    cwd = Path(tmp)
    file = cwd / 'f'
    def run(*args):
        return subprocess.run([sys.executable,str(TOOL),*args],cwd=cwd,capture_output=True,text=True,encoding='utf-8')
    def check(before,args,code,after):
        file.write_bytes(before)
        result=run(*args)
        assert result.returncode==code,(args,result.stdout,result.stderr)
        assert file.read_bytes()==after,(args,file.read_bytes(),after)
    check(b'a b\n',['--dry-run','f','a','A','z','Z'],1,b'a b\n')
    file.write_bytes(b'a a\n')
    preview=run('--json','--all','--dry-run','f','a','b','b','c')
    assert preview.returncode == 0 and json.loads(preview.stdout) == {'schema_version': 1, 'tool': 'kit-sub', 'action': 'preview', 'exit_code': 0, 'file': 'f', 'counts': [2, 2], 'total': 4}
    assert file.read_bytes() == b'a a\n'
    check(b'--dry-run\n',['f','--dry-run','changed'],0,b'changed\n')
    assert run('--json','f','a','b').returncode != 0
    for args in [('--dry-run','--json'), ('--dry-run','--json','nope','a','b'), ('--dry-run','--json','f','absent','b'), ('--dry-run','--json','f','a','@missing'), ('--dry-run','--json','.','a','b')]:
        result = run(*args)
        assert result.returncode == 1 and json.loads(result.stdout)['error'] and not result.stderr, (args, result.stdout, result.stderr)
    check(b'one two\n',['f','two','2'],0,b'one 2\n')
    check(b'a a\n',['f','a','b'],1,b'a a\n')
    check(b'a a\n',['--all','f','a','b'],0,b'b b\n')
    check(b'abc\n',['--all','f','','X'],1,b'abc\n')
    check(b'p = @"x";\n',['f','@@"x"','@@"y"'],0,b'p = @"y";\n')
    (cwd/'new').write_bytes(b'new text')
    check(b'old\n',['f','old','@new'],0,b'new text\n')
    assert len((run('f','x','@nope').stdout+run('f','x','@nope').stderr).splitlines())==1
    assert len((run('nope','a','b').stdout+run('nope','a','b').stderr).splitlines())==1
    check(b'\xef\xbb\xbfa\r\nb\r\nc\r\n',['f','a\nb','A\nB'],0,b'\xef\xbb\xbfA\r\nB\r\nc\r\n')
    check(b'one\r\ntwo\nthree\n',['f','three','THREE'],0,b'one\r\ntwo\nTHREE\n')
    check(b'a b c\n',['f','a','A','b','B'],0,b'A B c\n')
    check(b'a b\n',['f','a','x','x','y'],0,b'y b\n')
    check(b'a b\n',['f','a','A','z','Z'],1,b'a b\n')
    check(b'a b\n',['f','a','A','b'],1,b'a b\n')
print('✓ exact replacements, atomic validation, BOM/CRLF and file arguments')
