#!/usr/bin/env python3
"""Compile conditional references through the check preview and its cached fix."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
from unittest.mock import patch

if not shutil.which("dotnet"):
    print("skipped: Player reference checks need the .NET SDK")
    raise SystemExit()

asm = runpy.run_path(str(Path(__file__).resolve().parents[1] / "bin/kit-asm"))["check"].__globals__
version, csc, _ = asm["sdk_roslyn"]()
packs = Path(csc).parents[4] / "packs/Microsoft.NETCore.App.Ref"
runtime = max(packs.glob("*/ref/net*/System.Runtime.dll"), key=lambda p: tuple(map(int, p.parents[2].name.split("-")[0].split("."))))
flags = ["-target:library", "-nostdlib", f'-r:"{runtime}"']

with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    name = "Subject"
    libs = {
        "Specific": "namespace Methods { public static class Specific { public static int Pick(this string s) => 1; } }",
        "Fallback": "namespace Methods { public static class Fallback { public static int Pick(this object s) => 2; } }",
        "PlayerOnly": "public class PlayerOnly {}",
        "First": "namespace Shared { public class First {} }",
        "Second": "namespace Shared { public class Second {} }",
        "Unused": "public class Unused {}",
    }
    source = Path("Assets/Subject/Subject.cs")
    source.parent.mkdir(parents=True)
    source.write_text("""using Methods;
using Shared;
public class Subject {
#if UNITY_WEBGL
    public PlayerOnly Value;
    public int Pick() => "".Pick();
#endif
}
""")
    asmdef = source.with_suffix(".asmdef")
    definition = {"name": name, "references": list(libs)}
    asmdef.write_text(json.dumps(definition, indent=2))
    info = {name: {"dir": str(source.parent), "path": str(asmdef), "d": definition}}
    dags = Path("Library/Bee/artifacts")
    editor = dags / "100EDbg.dag"
    asm.update(BASE=root, REPO=root, DAG=str(editor), TMP=root, DOTNET="dotnet", CSC=csc,
               OURS={name: str(source.parent)}, DEPS={name: set(libs)})
    for lib, code in libs.items():
        lib_source = Path(lib + ".cs")
        lib_source.write_text(code)
        ok, output = asm["compile_run"](lib, parts=(flags, [str(lib_source)]), output=str(Path(root, lib + ".dll")))
        assert ok, output

    def profile(directory, define):
        directory.mkdir(parents=True)
        references = []
        for lib in libs:
            ref = directory / (lib + ".ref.dll")
            shutil.copyfile(lib + ".dll", ref)
            references.append(f'-r:"{ref.as_posix()}"')
        rsp = directory / (name + ".rsp")
        rsp.write_text("\n".join([*flags, "  # Unity copied this comment from csc.rsp",
                                  f"-define:{define}", *references, f'"{source.as_posix()}"']))
        return rsp

    profile(editor, "UNITY_EDITOR")
    probe = asm["check_profile_removals"]
    assert probe(name, ["Unused"]) == ([], ["Unused"])
    player = profile(dags / "200P.dag", "UNITY_STANDALONE_OSX")
    key = asm["input_snapshot"]([name], profiles=True)
    web = profile(dags / "300P.dag", "UNITY_WEBGL")
    assert asm["input_snapshot"]([name], profiles=True) != key
    secondary = web.with_suffix(".rsp2")
    secondary.write_text("# Unity reserved this file for extra arguments\n")
    # The fallback overload still compiles if Specific disappears. Only the Player DLL changes.
    parts = asm["profile_parts"](str(web), name)
    without_specific = [line for line in parts[0] if parts[2].get(line) != "Specific"]
    assert asm["compile_run"](name, parts=(without_specific, parts[1]))[0]
    secondary.write_text("-define:EXTRA_ARGUMENT\n")
    assert asm["profile_parts"](str(web), name) is None
    secondary.unlink()

    # An absent HDRP package contributes no reference; a missing installed or ordinary dependency still fails.
    subprocess.run(["git", "init", "-q"], check=True)
    Path("Packages").mkdir()
    for file in ("manifest.json", "packages-lock.json"):
        Path("Packages", file).write_text('{"dependencies": {}}')
    with patch.dict(asm["DEPS"], {name: {*libs, "Unity.RenderPipelines.HighDefinition.Runtime"}}):
        assert asm["profile_parts"](str(web), name)
        Path("Packages/packages-lock.json").write_text(
            '{"dependencies": {"com.unity.render-pipelines.high-definition": {"version": "17.0.0"}}}')
        assert asm["profile_parts"](str(web), name) is None
    with patch.dict(asm["DEPS"], {name: {*libs, "MissingRequired"}}):
        assert asm["profile_parts"](str(web), name) is None

    with patch.dict(asm, setup=lambda: None, load=lambda: (info, {}),
                    branch_changes=lambda _: ([str(source)], "test base"), touched=lambda *_: ([name], {str(source)}),
                    sdk_roslyn=lambda: (version, csc, []), unity_version=lambda: "fixture", template_note=lambda: "",
                    rebuild=lambda _: None, scan_usings=lambda *_: ([], {}), plan_remaining_usings=lambda *_: {},
                    candidates=lambda *_: ({}, {name: list(libs)}), missing_refs=lambda *_: {},
                    rsp_lines=lambda _, drop=(): ([line for line in parts_editor[0] if parts_editor[2].get(line) not in drop], parts_editor[1]),
                    verify_edits=lambda _: True):
        parts_editor = asm["profile_parts"](str(editor / (name + ".rsp")), name)
        def command(apply, expected):
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    asm["check"](apply)
                except SystemExit as stop:
                    assert stop.code == expected, stop.code
                else:
                    raise AssertionError("missing exit status")
            return dict(asm["JSON_RESULT"])
        preview = command(False, 1)
        assert preview["unused"] == {name: ["Fallback", "First", "Unused"]}, preview
        assert json.loads(asmdef.read_text()) == definition
        assert command(True, 0)["cached"]
        assert json.loads(asmdef.read_text())["references"] == ["Specific", "PlayerOnly", "Second"]
    web.write_text(web.read_text() + '\n-r:"missing.dll"')
    assert probe(name, ["Unused"]) == ([], ["Unused"])
    web.write_text(web.read_text().replace('-r:"missing.dll"', '-define:INVALID'))
    source.write_text(source.read_text() + "\n#if INVALID\n#error broken Player baseline\n#endif\n")
    assert probe(name, ["Unused"]) == ([], ["Unused"])
    held = {}
    with patch.dict(asm, missing_refs=lambda *_: {name: ["Unknown"]}):
        assert not asm["checked_missing_refs"](info, {}, [name], held) and held == {name: ["Unknown"]}

print("✓ Editor and Player DLLs, overload binding, missing profiles, failed baseline and cached fix")
