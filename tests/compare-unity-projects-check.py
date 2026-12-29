#!/usr/bin/env python3
"""Exercise both passes with a tiny Rider export and no editor."""
import json
from pathlib import Path
import runpy
import shutil
import tempfile
from unittest.mock import patch

script = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/compare-unity-projects.py'))
kit = script['kit']


def copy_fixture(path, target, target_is_directory):
    shutil.copytree(target, path)


# Windows users may lack symlink privileges.
with tempfile.TemporaryDirectory() as tmp, patch.object(Path, 'symlink_to', copy_fixture):
    root = Path(tmp)
    dlls = root / 'Library/ScriptAssemblies'
    dlls.mkdir(parents=True)
    refs = ''
    for runner in sorted(kit.TEST_RUNNERS):
        dll = dlls / (runner + '.dll')
        dll.touch()
        (root / (runner + '.csproj')).write_text('obsolete')
        refs += f'<Reference Include="{runner}"><HintPath>{dll.as_posix()}</HintPath></Reference>'
    blocks = configs = ''
    for name in ('First', 'Second'):
        guid = kit.unity_guid(root, name)
        folder = root / 'Assets' / name
        folder.mkdir(parents=True)
        (folder / 'code.cs').touch()
        (folder / 'code.asmdef').write_text(json.dumps(dict(name=name, includePlatforms=['Editor'])))
        blocks += f'Project("{{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}}") = "{name}", "{name}.csproj", "{guid}"\nEndProject\n'
        for key in ('ActiveCfg', 'Build.0'):
            configs += f'\t\t{guid}.Debug|Any CPU.{key} = Debug|Any CPU\n'
        extra = '<None Include="Assets/extra.txt" />' if name == 'First' else ''
        project = root / (name + '.csproj')
        xml = f"""<Project><PropertyGroup><AssemblyName>{name}</AssemblyName>
<ProjectGuid>{guid}</ProjectGuid><TargetFrameworkVersion>v4.7.1</TargetFrameworkVersion>
<AllowUnsafeBlocks>False</AllowUnsafeBlocks><RootNamespace /></PropertyGroup>
<ItemGroup>{refs}<Compile Include="Assets/{name}/code.cs" />
<None Include="Assets/{name}/code.asmdef" />{extra}</ItemGroup></Project>"""
        project.write_text(xml, encoding='utf-8')
    solution = root / (root.name + '.sln')
    text = (blocks + 'Global\n\tGlobalSection(SolutionConfigurationPlatforms) = preSolution\n'
            '\t\tDebug|Any CPU = Debug|Any CPU\n\tEndGlobalSection\n'
            '\tGlobalSection(ProjectConfigurationPlatforms) = postSolution\n' + configs +
            '\tEndGlobalSection\nEndGlobal\n')
    solution.write_bytes(text.replace('\n', '\r\n').encode('utf-8-sig'))
    assert script['compare'](solution) == {'First': ['Assets/extra.txt']}
    assert project.read_text(encoding='utf-8') == xml
    for broken in (xml.replace(refs, ''), xml.replace('False', 'True'), xml.replace('code.cs', 'removed.cs')):
        project.write_text(broken, encoding='utf-8')
        try:
            script['compare'](solution)
        except ValueError as error:
            assert 'kit only' in str(error), error
        else:
            raise AssertionError('accepted a changed project')
    solution.write_text(text.replace('Build.0', 'Build.1'))
    try:
        script['compare'](solution)
    except ValueError as error:
        assert 'configurations differ' in str(error), error
    else:
        raise AssertionError('accepted a changed solution')
