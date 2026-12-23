#!/usr/bin/env python3
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import tempfile

TOOL=Path(__file__).resolve().parent.parent/'bin/kit-csproj'
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    def run(*args):
        return subprocess.run([sys.executable,str(TOOL),*args],cwd=root,capture_output=True,text=True,encoding='utf-8')
    def write(path,text=''):
        target=root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text,encoding='utf-8')
    def csproj(name,*files):
        text='<Project>\r\n  <ItemGroup>\r\n'+''.join(f'    <Compile Include="{file}" />\r\n' for file in files)+f'    <None Include="Assets/{name}.asmdef" />\r\n  </ItemGroup>\r\n</Project>\r\n'
        (root/f'{name}.csproj').write_bytes(b'\xef\xbb\xbf'+text.encode())
    def compiles(name):
        return sorted(re.findall('Compile Include="([^"]*)"',(root/f'{name}.csproj').read_text(encoding='utf-8-sig')))
    subprocess.run(['git','init','-q',tmp],check=True)
    write('Assets/A/A.asmdef','{"name":"A"}');write('Assets/A/B/B.asmdef','{"name":"Company.B"}')
    for file in ['Assets/A/x.cs','Assets/A/B/y.cs','Assets/A/Samples~/z.cs','Assets/loose.cs']:
        write(file)
    subprocess.run(['git','add','-A'],cwd=root,check=True)
    write('Assets/A/new.cs')
    write('.gitignore', 'Assets/A/new.cs\n')
    csproj('A','Assets/A/x.cs','Assets/A/gone.cs','Assets/A/B/y.cs','Library/PackageCache/ext.cs','../external.cs')
    csproj('Company.B','Assets/A/B/old.cs')
    before = {p.name: p.read_bytes() for p in root.glob('*.csproj')}
    preview = run('--dry-run', '--json')
    data = json.loads(preview.stdout)
    assert preview.returncode == 0 and data['schema_version'] == 1
    assert data['projects'][0] == {'name': 'A', 'added': ['Assets/A/new.cs'], 'removed': ['Assets/A/B/y.cs', 'Assets/A/gone.cs'], 'skipped': None}
    assert {p.name: p.read_bytes() for p in root.glob('*.csproj')} == before
    assert run('--json').returncode != 0
    assert run('B').returncode==0
    assert compiles('Company.B')==['Assets/A/B/y.cs']
    assert compiles('A')==['../external.cs','Assets/A/B/y.cs','Assets/A/gone.cs','Assets/A/x.cs','Library/PackageCache/ext.cs']
    result=run();assert result.returncode==0,result.stderr
    assert compiles('A')==['../external.cs','Assets/A/new.cs','Assets/A/x.cs','Library/PackageCache/ext.cs']
    assert result.stdout.splitlines()[-1]=='✓ Sync projects · 1 updated · 1 up to date'
    data=(root/'A.csproj').read_bytes();assert data.startswith(b'\xef\xbb\xbf') and data.count(b'\r\n')==9 and b'None' in data
    write('Assets/C/C.asmdef','{"name":"C"}')
    before = {p.name: p.read_bytes() for p in root.glob('*.csproj')}
    preview = run('--dry-run', '--json')
    assert preview.returncode == 1 and next(p for p in json.loads(preview.stdout)['projects'] if p['name'] == 'C')['skipped'] == 'no csproj, needs Unity'
    assert {p.name: p.read_bytes() for p in root.glob('*.csproj')} == before
    assert run().returncode==1
    assert run('Nope').returncode==1
    project = root/'A.csproj'
    saved = project.read_bytes()
    project.unlink()
    project.mkdir()
    failed = run('--dry-run', '--json', 'A')
    assert failed.returncode == 1 and json.loads(failed.stdout)['error']
    project.rmdir()
    project.write_bytes(saved)
    failed = run('--dry-run', '--json', 'Nope')
    assert failed.returncode == 1 and 'no asmdef' in json.loads(failed.stdout)['error']
    write('Assets/A/conflict.asmref', '{"reference":"A"}')
    failed = run('--dry-run', '--json')
    assert failed.returncode == 1 and 'ambiguous asm ownership' in json.loads(failed.stdout)['error']
    (root/'Assets/A/conflict.asmref').unlink()
    write('Assets/A/A.asmdef.meta', 'guid: duplicate\n')
    write('Assets/A/B/B.asmdef.meta', 'guid: duplicate\n')
    failed = run('--dry-run', '--json')
    assert failed.returncode == 1 and 'duplicate asm GUID' in json.loads(failed.stdout)['error']
    (root/'Assets/A/B/B.asmdef.meta').unlink()
    write('Assets/A/A.asmdef', '{bad')
    failed = run('--dry-run', '--json')
    assert failed.returncode == 1 and json.loads(failed.stdout)['error']
    write('Assets/A/A.asmdef', '{"name":"A"}')
    write('Assets/A/Ünï.cs');assert run('A').returncode==0
    assert 'Assets/A/Ünï.cs' in compiles('A')
    write('Assets/A/A&B.cs')
    # A literal quote cannot be a Windows filename.
    xml_name='C&D.cs' if os.name=='nt' else 'C&"D.cs'
    write('Assets/A/'+xml_name)
    csproj('A','Assets/A/x.cs','Assets/A/new.cs','Assets/A/Ünï.cs','Assets/A/A&amp;B.cs')
    assert run('A').returncode==0
    before=(root/'A.csproj').read_bytes();assert run('A').returncode==0 and (root/'A.csproj').read_bytes()==before
    escaped_name='C&amp;D.cs' if os.name=='nt' else 'C&amp;&quot;D.cs'
    assert compiles('A')==['Assets/A/A&amp;B.cs','Assets/A/'+escaped_name,'Assets/A/new.cs','Assets/A/x.cs','Assets/A/Ünï.cs']
    # Keep the original blank separator and encoding when inserting several files.
    original = b'<Project>\n  <ItemGroup>\n\n    <Compile Include="Assets/A/x.cs" />\n  </ItemGroup>\n</Project>\n'
    (root/'A.csproj').write_bytes(original)
    assert run('A').returncode == 0
    updated = (root/'A.csproj').read_bytes()
    assert updated.startswith(b'<Project>') and updated.count(b'\n\n') == 1

    # A filtered sync still resolves other projects, including GUID references.
    write('Assets/A/B/B.asmdef.meta', 'guid: b\n')
    write('Assets/A/A.asmdef','{"name":"A","references":["GUID:b","GUID:package","External"]}')
    guid = '{53121e35-622a-0041-855e-5295900ccb23}'
    write('Company.B.csproj', f'<Project>\n  <PropertyGroup><ProjectGuid>{guid}</ProjectGuid></PropertyGroup>\n</Project>\n')
    csproj('A','Assets/A/x.cs')
    external = b'    <ProjectReference Include="External.csproj" />\r\n'
    stale = b'    <ProjectReference Include="C.csproj" />\r\n'
    csproj('C','Assets/C/z.cs')
    before = project.read_bytes().replace(b'  </ItemGroup>',external+stale+b'  </ItemGroup>')
    project.write_bytes(before)
    preview = run('--dry-run','--json','A')
    change = json.loads(preview.stdout)['projects'][0]
    assert change['references_added'] == ['Company.B'] and change['references_removed'] == ['C']
    assert project.read_bytes() == before
    assert run('A').returncode == 0
    updated = project.read_bytes()
    assert external in updated and stale not in updated and b'Assets/A/new.cs' in updated
    assert f'<Project>{guid}</Project>\r\n      <Name>Company.B</Name>'.encode() in updated
    assert updated.startswith(b'\xef\xbb\xbf') and b'\n' not in updated.replace(b'\r\n',b'')
    write('Assets/A/A.asmdef','{"name":"A","references":["Company.B"]}')
    assert run('A').returncode == 0 and project.read_bytes() == updated
    write('Assets/A/A.asmdef','{"name":"A","references":[]}')
    assert run('A').returncode == 0 and b'Company.B' not in project.read_bytes()
    assert external in project.read_bytes()
    write('Assets/A/A.asmdef','{"name":"A","references":["Company.B"]}')
    project.write_bytes(original)
    assert run('A').returncode == 0 and b'Company.B.csproj' in project.read_bytes()
    project.write_bytes(original.replace(b'    <Compile Include="Assets/A/x.cs" />\n',external))
    assert run('A').returncode == 0 and b'Company.B.csproj' in project.read_bytes()
    assert 'Assets/A/x.cs' in compiles('A') and external in project.read_bytes()
    (root/'Company.B.csproj').unlink()
    project.write_bytes(original)
    assert run('A').returncode == 1 and project.read_bytes() == original
print('✓ csproj ownership, Unicode/XML, BOM/CRLF and idempotent updates')
