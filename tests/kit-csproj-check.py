#!/usr/bin/env python3
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

TOOL=Path(__file__).resolve().parent.parent/'bin/kit-csproj'
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    def run(*args):
        return subprocess.run([sys.executable,str(TOOL),*args],cwd=root,capture_output=True,text=True,encoding='utf-8')
    def write(path,text=''):
        target=root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text,encoding='utf-8')
    def csproj(name,*files):
        text=f'<Project><PropertyGroup><AssemblyName>{name}</AssemblyName><TargetFrameworkVersion>v4.7.1</TargetFrameworkVersion></PropertyGroup>\r\n  <ItemGroup>\r\n'+''.join(f'    <Compile Include="{file}" />\r\n' for file in files)+f'    <None Include="Assets/{name}.asmdef" />\r\n  </ItemGroup>\r\n</Project>\r\n'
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
    assert preview.returncode == 0 and next(p for p in json.loads(preview.stdout)['projects'] if p['name'] == 'C')['created']
    assert {p.name: p.read_bytes() for p in root.glob('*.csproj')} == before
    assert run().returncode==0 and compiles('C') == []
    write('Assets/C/First.cs')
    assert run('C').returncode==0 and compiles('C') == ['Assets/C/First.cs']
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
    # A filtered run plans the transitive closure of missing projects before writing the consumer.
    write('Assets/A/B/B.asmdef', json.dumps(dict(name='Company.B', references=['GUID:new', 'GUID:pkg'],
                                               rootNamespace='Company.B', allowUnsafeCode=True)))
    write('Assets/New/New.asmdef', '{"name":"New"}')
    write('Assets/New/New.asmdef.meta', 'guid: new')
    write('Assets/New/A&B.cs')
    write('Assets/New/csc.rsp', '-nullable:enable')
    write('Assets/C/csc.rsp', '-nullable:enable\n')
    write('Assets/Other/Other.asmdef', '{"name":"Other"}')
    write('Library/PackageCache/com.example/Pkg.asmdef', '{"name":"Pkg"}')
    write('Library/PackageCache/com.example/Pkg.asmdef.meta', 'guid: pkg')
    write('Library/ScriptAssemblies/Pkg.dll')
    template = """<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
  <PropertyGroup>
    <AssemblyName>C</AssemblyName>
    <TargetFrameworkVersion>v4.7.1</TargetFrameworkVersion>
    <ProjectGuid>{53121e35-622a-0041-855e-5295900ccb23}</ProjectGuid>
    <OutputPath>Temp/Bin/Debug/C/</OutputPath>
    <DefineConstants>UNITY_EDITOR</DefineConstants>
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="Assets/C/z.cs" />
    <None Include="Assets/C/C.asmdef" />
    <ProjectReference Include="Stale.csproj" />
    <Reference Include="UnityEngine" />
    <Reference Include="Stale"><HintPath>Library/ScriptAssemblies/Stale.dll</HintPath></Reference>
  </ItemGroup>
</Project>"""
    # Each new assembly needs a donor with matching compiler options.
    write('C.csproj', template.replace('</PropertyGroup>', '<Nullable>enable</Nullable></PropertyGroup>')
          .replace(guid, '{93a2e321-7a05-402a-bc01-3ec78f21c94e}'))
    project.write_bytes(template.replace('>C<','>A<').replace('/C/','/A/').encode())
    sln = root/'Demo.sln'
    content = f"""Microsoft Visual Studio Solution File, Format Version 12.00
Project("{{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}}") = "A", "A.csproj", "{guid}"
EndProject
Global
    GlobalSection(SolutionConfigurationPlatforms) = preSolution
        Debug|Any CPU = Debug|Any CPU
        Release|Any CPU = Release|Any CPU
    EndGlobalSection
    GlobalSection(ProjectConfigurationPlatforms) = postSolution
        {guid}.Debug|Any CPU.ActiveCfg = Debug|Any CPU
    EndGlobalSection
    GlobalSection(SolutionProperties) = preSolution
        HideSolutionNode = FALSE
    EndGlobalSection
EndGlobal
"""
    sln.write_bytes(content.replace('\n','\r\n').encode('utf-8-sig'))
    def snapshot():
        return {p.name:p.read_bytes() for p in root.iterdir() if p.is_file()}
    # A single incompatible dependency blocks the entire plan, including the solution and consumer.
    for key, value in [('includePlatforms', ['Editor']), ('excludePlatforms', ['Android']),
                       ('noEngineReferences', True), ('overrideReferences', True),
                       ('precompiledReferences', ['Custom.dll']), ('defineConstraints', ['UNITY_INCLUDE_TESTS']),
                       ('optionalUnityReferences', ['TestAssemblies']),
                       ('versionDefines', [dict(name='com.example', expression='1', define='TEST')])]:
        write('Assets/New/New.asmdef', json.dumps({'name':'New', key:value}))
        before = snapshot()
        failed = run('--dry-run', '--json', 'A')
        error = json.loads(failed.stdout)['error']
        assert failed.returncode == 1 and 'no compatible template for New' in error and key in error, error
        assert run('A').returncode == 1 and snapshot() == before
    write('Assets/New/New.asmdef', '{"name":"New"}')
    write('Assets/New/csc.rsp', '-nullable:disable')
    assert 'csc.rsp' in run('A').stderr and snapshot() == before
    write('Assets/New/csc.rsp', '-nullable:enable')
    write('Assets/C/csc.rsp', '')
    assert 'ambiguous templates' in run('Company.B').stderr and snapshot() == before
    write('Assets/C/csc.rsp', '-nullable:enable')
    donor = root/'C.csproj'
    saved = donor.read_bytes()
    for item in (b'<Analyzer Include="missing.dll" />',
                 b'<Reference Include="Unknown"><HintPath>missing.dll</HintPath></Reference>'):
        donor.write_bytes(saved.replace(b'</ItemGroup>', item+b'</ItemGroup>'))
        before = snapshot()
        assert 'missing.dll' in run('A').stderr and snapshot() == before
    donor.write_bytes(saved)
    before = snapshot()
    preview = run('--dry-run','--json','A')
    assert preview.returncode == 0, preview
    plan = json.loads(preview.stdout)
    assert plan['solution_added'] == ['Company.B', 'New'] and snapshot() == before
    assert [p['name'] for p in plan['projects'] if p.get('created')] == plan['solution_added']
    result = run('A')
    assert result.returncode == 0 and '2 created' in result.stdout, result
    assert not (root/'Other.csproj').exists()
    data = sln.read_bytes()
    assert data.startswith(b'\xef\xbb\xbf') and b'\n' not in data.replace(b'\r\n', b'')
    assert b'HideSolutionNode = FALSE' in data
    for name, parent in [('Company.B','A'), ('New','Company.B')]:
        xml = ET.parse(root/(name+'.csproj'))
        assert xml.findtext('.//{*}AssemblyName') == name
        assert xml.findtext('.//{*}OutputPath') == f'Temp/Bin/Debug/{name}/'
        assert xml.findtext('.//{*}DefineConstants') == 'UNITY_EDITOR'
        assert b'Stale' not in (root/(name+'.csproj')).read_bytes()
        project_id = xml.findtext('.//{*}ProjectGuid')
        assert project_id != guid and data.count(project_id.encode()) == 5
        assert f'{project_id}.Release|Any CPU.Build.0 = Release|Any CPU'.encode() in data
        parent_xml = ET.parse(root/(parent+'.csproj'))
        assert parent_xml.findtext(f'.//{{*}}ProjectReference[@Include="{name}.csproj"]/{{*}}Project') == project_id
    b = ET.parse(root/'Company.B.csproj')
    assert b.findtext('.//{*}AllowUnsafeBlocks') == 'True' and b.findtext('.//{*}RootNamespace') == 'Company.B'
    assert b.findtext('.//{*}Reference[@Include="Pkg"]/{*}HintPath') == 'Library/ScriptAssemblies/Pkg.dll'
    assert ET.parse(root/'New.csproj').findtext('.//{*}Nullable') == 'enable'
    assert b.findtext('.//{*}Nullable') is None
    assert compiles('New') == ['Assets/New/A&amp;B.cs'] and b'Assets/New/csc.rsp' in (root/'New.csproj').read_bytes()
    after = snapshot()
    assert run('A').returncode == 0 and after == snapshot()
    (root/'New.csproj').unlink()
    assert run('New').returncode == 0 and sln.read_bytes() == data
    assert ET.parse(root/'New.csproj').findtext('.//{*}ProjectGuid') == project_id
    # Re-register an existing project without recreating it or needing a pre-existing mapping section.
    write('Demo.sln', re.sub(r'    GlobalSection\(ProjectConfigurationPlatforms\).*?EndGlobalSection', '', content, flags=re.S))
    saved = (root/'New.csproj').read_bytes()
    assert run('New').returncode == 0 and (root/'New.csproj').read_bytes() == saved
    assert sln.read_text().count(project_id) == 5 and sln.read_text().count('GlobalSection(ProjectConfigurationPlatforms)') == 1
    write('Other.sln', content)
    before = snapshot()
    assert run('Other').returncode == 1 and before == snapshot()
    (root/'Other.sln').unlink()
    write('Demo.sln', 'invalid')
    before = snapshot()
    assert run('Other').returncode == 1 and before == snapshot()
    # Only package projects in the selected solution may replace a DLL.
    engine, editor = 'UnityEngine.TestRunner', 'UnityEditor.TestRunner'
    write('Assets/Editor/Editor.asmdef', json.dumps(dict(name='Editor', includePlatforms=['Editor'])))
    write('Editor.csproj', template.replace('>C<', '>Editor<'))
    write('Library/PackageCache/com.example/Runner.asmdef', json.dumps(dict(name=engine)))
    write('Library/PackageCache/com.example/Runner.asmdef.meta', 'guid: engine')
    for runner in (engine, editor):
        write(runner+'.csproj', template.replace('>C<', '>'+runner+'<'))
    write('Demo.sln', content)
    write('Assets/Other/Other.asmdef', json.dumps(dict(name='Other', includePlatforms=['Editor'])))
    before = snapshot()
    assert 'missing package assembly' in run('Other').stderr and snapshot() == before
    for runner in (engine, editor):
        write('Library/ScriptAssemblies/'+runner+'.dll')
    assert run('Other').returncode == 0
    generated = root/'Other.csproj'
    xml = ET.parse(generated)
    assert not xml.findall('.//{*}ProjectReference')
    assert {item.text for item in xml.findall('.//{*}HintPath')} == {
        'Library/ScriptAssemblies/'+runner+'.dll' for runner in (engine, editor)}
    assert run('Other').returncode == 0
    generated.unlink()
    write('Assets/Other/Other.asmdef', json.dumps(dict(name='Other', includePlatforms=['Editor'],
                                                     references=['GUID:engine'])))
    assert run('Other').returncode == 0
    assert engine+'.dll' in generated.read_text() and editor not in generated.read_text()
    generated.unlink()
    write('Demo.sln', content.replace('"A", "A.csproj"', f'"{engine}", "{engine}.csproj"'))
    assert run('Other').returncode == 0
    assert engine+'.csproj' in generated.read_text() and engine+'.dll' not in generated.read_text()
    generated.unlink()
    (root/'Demo.sln').unlink()
    assert run('Other').returncode == 0 and engine+'.dll' in generated.read_text()
    # A default Unity project has no .asmdef to establish compatibility.
    for file in root.glob('*.csproj'):
        file.unlink()
    write('Assembly-CSharp.csproj', template.replace('>C<','>Assembly-CSharp<'))
    write('Demo.sln', content)
    before = snapshot()
    assert 'no compatible template' in run('Other').stderr and snapshot() == before
print('✓ strict template checks, project creation, ownership, transitive references, solution configurations and idempotence')
