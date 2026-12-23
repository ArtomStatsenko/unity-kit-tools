"""Build a source-only Roslyn view of the assemblies used by EditMode tests."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def analyze(projects, changes):
    """Use the installed SDK's compiler libraries, without packages or project build targets."""
    with tempfile.TemporaryDirectory(prefix="kit-types-") as folder:
        root = Path(folder)
        shutil.copyfile(Path(__file__).with_name("TypeSelection.cs"), root / "TypeSelection.cs")
        (root / "Types.csproj").write_text('''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net$(NETCoreSdkVersion.Split('.')[0]).0</TargetFramework>
    <OutputType>Exe</OutputType>
    <ServerGarbageCollection>true</ServerGarbageCollection>
    <NuGetAudit>false</NuGetAudit>
  </PropertyGroup>
  <ItemGroup>
    <Reference Include="Microsoft.CodeAnalysis" HintPath="$(MSBuildSDKsPath)/../Roslyn/bincore/Microsoft.CodeAnalysis.dll" />
    <Reference Include="Microsoft.CodeAnalysis.CSharp" HintPath="$(MSBuildSDKsPath)/../Roslyn/bincore/Microsoft.CodeAnalysis.CSharp.dll" />
  </ItemGroup>
</Project>
''', encoding="utf-8")
        subprocess.run(["dotnet", "build", "-o", "out", "-v:q", "--nologo"], cwd=root, check=True,
                       capture_output=True, timeout=60)
        result = subprocess.run(["dotnet", "out/Types.dll"], cwd=root, check=True,
                                input=json.dumps({"Projects": projects, "Changes": changes}),
                                capture_output=True, text=True, encoding="utf-8", timeout=120)
        return json.loads(result.stdout)


def selection_key(prune, projects, changes):
    """A plan followed by a run can reuse binding only for the same source and reference graph."""
    inputs = {path for project in projects.values() for kind in ("Files", "References") for path in project[kind]}
    inputs.update([__file__, Path(__file__).with_name("TypeSelection.cs")])
    sdk = subprocess.check_output(["dotnet", "--version"], cwd=tempfile.gettempdir(), stderr=subprocess.PIPE, timeout=10)
    key = hashlib.sha256(sdk)
    key.update(json.dumps([projects, changes], sort_keys=True).encode())
    for path in sorted(map(str, inputs)):
        sha = prune.file_sha(path)
        if not sha:
            raise ValueError("missing source or metadata")
        key.update(sha.encode())
    return key.hexdigest()


def pick(prune, candidates, changed, catalog, cache):
    projects = {}
    changes = {}
    files = {os.path.abspath(path): path for path in changed if path.endswith(".cs")}
    fixtures = {name: [] for name in candidates}
    for fixture, entry in catalog.items():
        if entry["asm"] in fixtures:
            fixtures[entry["asm"]].append(fixture)

    def include(name):
        if name in projects:
            if projects[name] is None:
                raise ValueError("cyclic assembly references")
            return
        projects[name] = None
        parts = prune.rsp_lines(name)
        if parts is None:
            raise ValueError(f"missing compiler options for {name}")
        flags, sources = parts
        dependencies = sorted(dep for dep in prune.DEPS[name] & prune.OURS.keys() if prune.scripts(prune.OURS[dep]))
        for dep in dependencies:
            include(dep)
        references, defines = [], []
        for flag in flags:
            if flag.startswith(("-define:", "-d:")):
                defines.extend(re.split("[;,]", flag.partition(":")[2].strip('"')))
            elif flag.startswith(("-r:", "-reference:")):
                path = flag.partition(":")[2].strip('"')
                if os.path.basename(path).removesuffix(".ref.dll") not in dependencies:
                    references.append(os.path.join(prune.BASE, path))
        projects[name] = dict(Files=sources, References=references, Defines=defines,
                              Dependencies=dependencies, Fixtures=fixtures.get(name))
        for path in sources:
            if path in files:
                changes[path] = prune.base_text(prune.LAST_BASE, files[path]).lstrip("\ufeff")

    for name in candidates:
        include(name)
    if not changes:
        raise ValueError("no changed type sources")
    key = selection_key(prune, projects, changes)
    try:
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if isinstance(saved, dict) and saved.get("key") == key and isinstance(saved.get("matches"), dict):
            return saved["matches"]
    except (OSError, ValueError):
        pass
    matches = analyze(projects, changes)
    if selection_key(prune, projects, changes) != key:
        raise ValueError("type inputs changed during analysis")
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache.parent) as folder:
            pending = Path(folder, "selection.json")
            pending.write_text(json.dumps(dict(key=key, matches=matches)), encoding="utf-8")
            os.replace(pending, cache)
    except OSError:
        pass  # Read-only cache: the freshly computed selection is still usable.
    return matches
