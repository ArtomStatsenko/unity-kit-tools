#!/usr/bin/env python3
"""Self-check for kit-asm, no Unity needed: the .asmdef text surgery and the name filter."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
from unittest.mock import patch

sys.dont_write_bytecode = True
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "kit-asm")
loader = importlib.machinery.SourceFileLoader("kit_asm", path)
prune = importlib.util.module_from_spec(importlib.util.spec_from_loader("kit_asm", loader))
loader.exec_module(prune)

fails = 0


def expect(what, got, want):
    global fails
    if got != want:
        print(f"✗ {what}: got {got!r}, want {want!r}")
        fails = 1


expect("threads: half the cores, or JOBS when it is set",
       prune.JOBS,
       int(os.environ["JOBS"]) if os.environ.get("JOBS") else max(1, (os.cpu_count() or 4) // 2))


# Conditional assemblies still need an Editor removal trial before requesting a manual review.
conditional_refs = {"Views": ["ExtendedState", "MathCore", "RecordSupport", "PlayerOnly"], "Broken": ["Other"]}
with patch.object(prune, "candidates", return_value=({}, conditional_refs)), \
        patch.object(prune, "compile_full", side_effect=lambda n: (n != "Broken", ["baseline error"])), \
        patch.object(prune, "compile_run", side_effect=lambda n, refs: (refs == ["PlayerOnly"], "")), \
        contextlib.redirect_stdout(io.StringIO()):
    result = prune.scan({}, {}, [])
expect("only references removable in Editor need a conditional-branch review", result,
       ({}, {"Broken": "baseline error"}, {"Views": ["PlayerOnly"]}))


def references(text):
    return None if text is None else json.loads(text)["references"]


MULTI = '{\n    "name": "A",\n    "references": [\n        "GUID:aaa",\n        "Company.B",\n        "GUID:ccc"\n    ],\n    "noEngineReferences": true\n}'

expect("middle line", references(prune.strip_refs(MULTI, {"Company.B"})), ["GUID:aaa", "GUID:ccc"])
expect("last line leaves no trailing comma", references(prune.strip_refs(MULTI, {"GUID:ccc"})), ["GUID:aaa", "Company.B"])
expect("all of them", references(prune.strip_refs(MULTI, {"GUID:aaa", "Company.B", "GUID:ccc"})), [])
expect("the rest of the file is untouched", json.loads(prune.strip_refs(MULTI, {"GUID:aaa"}))["noEngineReferences"], True)
crlf = prune.strip_refs(MULTI.replace("\n", "\r\n"), {"GUID:aaa"})
expect("CRLF is kept", (references(crlf), "\r\n" in crlf, "\n" in crlf.replace("\r\n", "")), (["Company.B", "GUID:ccc"], True, False))
expect("one-line array is refused, not half-done",
       prune.strip_refs('{\n    "name": "A",\n    "references": ["GUID:aaa", "GUID:bbb"]\n}', {"GUID:bbb"}), None)

info = {"Company.Saving": {}, "Zenject": {}}
expect("unique suffix resolves without a project prefix", prune.resolve_names(["Saving", "Zenject"], info), ["Company.Saving", "Zenject"])
try:
    prune.resolve_names(["Savng"], info)
    expect("unknown name", "accepted", "refused")
except SystemExit as stop:
    expect("unknown name", str(stop.code), "✗ no such asm: Savng")

for names, assemblies_ in [(["Saving"], {"Company.Saving": {}, "Other.Saving": {}})]:
    try:
        prune.resolve_names(names, assemblies_)
        expect("ambiguous suffix", "accepted", "refused")
    except SystemExit as stop:
        expect("ambiguous suffix names all matches", "ambiguous asm Saving: Company.Saving, Other.Saving" in str(stop.code), True)
expect("exact name wins over a suffix", prune.resolve_names(["Saving"], {"Saving": {}, "Company.Saving": {}}), ["Saving"])
expect("display preserves unrelated namespaces", prune.short("Company.Saving"), "Company.Saving")
try:
    prune.main(["engine", "--shims"])
    expect("project-specific shims flag", "accepted", "refused")
except SystemExit as stop:
    expect("project-specific shims flag is rejected before compilation", "unknown flag" in str(stop.code), True)

expect("csc errors with and without a location",
       prune.csc_errors("Assets/A.cs(3,1): error CS0246: no Foo\nerror CS0006: Metadata file \x27x.dll\x27 could not be found\nA.cs(1,1): warning CS0168: error here\n"),
       ["CS0246: no Foo", "CS0006: Metadata file \x27x.dll\x27 could not be found"])

U = "/Applications/Unity/Hub/Editor/6000.3.20f1/Unity.app/Contents/MacOS/Unity"
expect("the editor opened by the Hub", prune.unity_on("/r/Kit", [f"{U} -projectpath /r/Kit -useHub"]), "editor")
expect("a batch run holds the project", prune.unity_on("/r/Kit", [f"{U} -batchmode -projectPath /r/Kit -quit"]), "batch")
expect("a sibling mirror is not this project", prune.unity_on("/r/Kit", [f"{U} -batchmode -projectPath /r/Kit.tests"]), None)
expect("no Unity at all", prune.unity_on("/r/Kit", ["/bin/zsh", "grep -projectPath /r/Kit"]), None)

expect("Linux Unity executable and quoted project path", prune.unity_on("/work/My Game", ['"/opt/unity/Editor/Unity" -projectPath "/work/My Game"']), "editor")
expect("Windows Unity executable and quoted project path", prune.unity_on("C:/work/My Game", ['"C:\\Program Files\\Unity\\Editor\\Unity.exe" -batchmode -projectPath "C:\\work\\My Game"']), "batch")
expect("Windows project matching ignores filesystem case", prune.unity_on("C:/work/My Game", ['"C:/Unity/Editor/Unity.exe" -projectPath "c:/WORK/my game"']), "editor")
for reference in ('-r:"C:/Unity/Editor/Data/Managed/UnityEngine/UnityEngine.CoreModule.dll"', '-r:"/opt/unity/Editor/Data/Managed/netstandard.dll"'):
    expect("native editor DLL recognized", bool(prune.UNITY_DLL.match(reference)), True)
expect("a project plugin is not an editor DLL", bool(prune.UNITY_DLL.match('-r:"Assets/Plugins/UnityEngine.Copy.dll"')), False)

import tempfile
from pathlib import Path
with tempfile.TemporaryDirectory() as root:
    for rel in ("A.asmdef", "a.cs", "sub/b.cs", "nested/N.asmdef", "nested/n.cs", "nested/deep/d.cs"):
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        open(os.path.join(root, rel), "w").close()
    expect("a package assembly leaves out nested assemblies",
           sorted(os.path.relpath(path, root).replace(os.sep, "/") for path in prune.own_sources(root)), ["a.cs", "sub/b.cs"])

out = "Assets/A.cs(3,1): warning IDE0005: Using directive is unnecessary.\n/r/Kit/Assets/A.cs(3,1): warning IDE0005: again\nAssets/B.cs(1,1): warning CS0168: x\n"
expect("IDE0005 lines, relative and absolute paths, once", prune.ide0005_lines(out, "/r/Kit"), [(os.path.normpath("Assets/A.cs"), 3)])
with tempfile.TemporaryDirectory() as root:
    Path(root, "A.cs").write_text("using A;\n/*/\nusing Commented;\n*/\nusing B;\nusing Keep;\n")
    expect("IDE0005 span covers imports across comments and excludes the next line",
           prune.ide0005_lines("A.cs(1,1,6,1): warning IDE0005: Unnecessary using", root), [("A.cs", 1), ("A.cs", 5)])
out = "A.cs(2,7,4,9): warning CS1591: A\nB.cs(2,7): warning CS1591: B\nwarning CS0001: C\n"
expect("only locations in edited files shift back, preserving columns and warning text",
       prune.normalized_diagnostics(out, {"A.cs": {1, 3}}),
       ["A.cs(4,7,6,9): warning CS1591: A", "B.cs(2,7): warning CS1591: B", "warning CS0001: C"])
source = "using System;\r\nusing Foo;\r\nusing static Bar.Baz;\r\nnamespace N { }\r\n"
expect("lone usings are dropped, CRLF kept", prune.drop_lines(source, {2, 3}), "using System;\r\nnamespace N { }\r\n")
expect("a line that is not a using is refused", prune.drop_lines(source, {4}), None)
# the compiler counts a lone \n in a CRLF file as a line break: line 3 is `using Bar;`, line 4 `class`
mixed = "using A;\r\nusing Foo;\nusing Bar;\r\nclass X { }\r\n"
expect("mixed line breaks: the line the compiler numbers, and only it, is dropped",
       prune.drop_lines(mixed, {3}), "using A;\r\nusing Foo;\nclass X { }\r\n")
expect("mixed line breaks: a line past the end is refused", prune.drop_lines(mixed, {9}), None)
expect("lines as the compiler counts them, the breaks kept",
       prune.split_lines("a\r\nb\nc\rd\u2028e"), [("a", "\r\n"), ("b", "\n"), ("c", "\r"), ("d", "\u2028"), ("e", "")])
expect("an .asmdef with mixed line breaks is edited, the rest kept",
       prune.strip_refs(MULTI.replace("\n", "\r\n", 3), {"Company.B"}),
       MULTI.replace("\n", "\r\n", 3).replace('        "Company.B",\n', ""))
expect("#if: a BOM before it, a lone CR before it, none",
       [prune.has_if("\ufeff#if UNITY_WEBGL\nusing A;\n#endif"), prune.has_if("using A;\r#if X\r#endif\r"),
        prune.has_if("// #if in a comment\nclass C { }")], [True, True, False])
expect("two usings on one line: the one IDE0005 flags would take the other with it, refused",
       prune.drop_lines("using System.Text; using System;\nclass C { Type t; }\n", {1}), None)
expect("an .asmdef whose reference value is also a define constraint is left alone",
       prune.strip_refs('{\n    "references": [\n        "FEATURE"\n    ],\n    "defineConstraints": [\n        "FEATURE"\n    ]\n}', {"FEATURE"}), None)
expect("plurals", [prune.plural(1, "file"), prune.plural(2, "file"), prune.assemblies(1), prune.assemblies(3)],
       ["1 file", "2 files", "1 asm", "3 asm"])

with tempfile.TemporaryDirectory() as root:
    good, bad = os.path.join(root, "G.cs"), os.path.join(root, "B.cs")
    open(good, "wb").write(b"\xef\xbb\xbfusing System;\nusing Foo;\nclass G { }\n")
    open(bad, "w").write("class B { }\n")
    with contextlib.redirect_stdout(io.StringIO()):
        not_edited = prune.apply_usings({good: [2], bad: [1]})
    expect("apply leaves alone a file whose flagged line is not a using", not_edited, [bad])
    expect("apply keeps the BOM", open(good, "rb").read(), b"\xef\xbb\xbfusing System;\nclass G { }\n")
    with contextlib.redirect_stdout(io.StringIO()) as said:
        prune.apply_usings({good: [1]}, hint=False)
    expect("apply says what it removed, one of each", said.getvalue(), "✓ removed 1 using in 1 file\n")
    prune.EDITED.clear()

expect("before Bee starts", prune.bee_progress(0, 0, 12)[0], "refresh   starting Unity · 12s")
expect("Bee step 2361 of 4724 is the middle", prune.bee_progress(2361, 4724, 40),
       ("refresh   2362/4724  50% · 40s", 2))
expect("the last Bee step is 100%, finishing", prune.bee_progress(4723, 4724, 70),
       ("refresh   4724/4724 100% · finishing · 1m10s", 4))

errors = ["Assets/K/A/Foo.cs(3,5): error CS0012: The type X is defined in an assembly that is not referenced.",
          "Assets/K/U/Bar.cs(1,1): error CS0246: no Baz"]
expect("blame: the edited asmdef of a failing assembly and an edited .cs with an error",
       prune.blame(errors, ["Assets/K/A/A.asmdef", "Assets/K/B/B.asmdef", "Assets/K/U/Bar.cs", "Assets/K/U/Ok.cs"],
                   ["Assets/K/A", "Assets/K/B", "Assets/K/U"]),
       ["Assets/K/A/A.asmdef", "Assets/K/U/Bar.cs"])
expect("progress takes the verify label", prune.bee_progress(0, 0, 3, "verify")[0], "verify    starting Unity · 3s")

found = [("UI.Menu", "using R3;")] * 3 + [("Cell", "using R3;"), ("Cell", "using System;"), ("Gizmo", "using Foo;")]
expect("usings summary: top rows, a tail that adds up, the #if files, the hint", prune.usings_summary(found, ["A/B.cs"], top=2), [
    "by directive · 3, the most first", "    4  using R3;", "    1  using System;", "    · 1 more directive, 1 using", "",
    "by asm · 3, the most first", "    3  UI.Menu", "    2  Cell", "    · 1 more asm, 1 using", "",
    "held for profile verification · 1", "    A/B.cs", "",
    "details: kit-asm usings <asm …> · every line: --list"])

expect("using targets", [prune.using_target(d) for d in ("using R3;", "using static R3.Observable;", "using Rx = R3;",
       "global using System.Linq;", "using R3.Triggers;  // why", "class A { }")],
       ["R3", "R3.Observable", "R3", "System.Linq", "R3.Triggers", None])

expect("engine blockers: used types, types an API hands over, the rest", prune.engine_blockers([
    "CS0246: The type or namespace name 'Vector3' could not be found (are you missing a using directive?)",
    "CS0246: The type or namespace name 'Vector3' could not be found (are you missing a using directive?)",
    "CS0234: The type or namespace name 'Debug' does not exist in the namespace 'UnityEngine' (are you missing?)",
    "CS0012: The type 'Vector2' is defined in an assembly that is not referenced. You must add a reference",
    "CS1061: 'Foo' does not contain a definition for 'transform'"]),
    ({"Vector3": 2, "UnityEngine.Debug": 1}, {"Vector2": 1}, 1))

expect("missing references: a GUID no .meta has and an unknown name",
       prune.missing_refs({"A": {"d": {"references": ["GUID:aaa", "GUID:dead", "B", "Gone"]}}}, {"aaa": "X", "bbb": "B"}),
       {"A": ["GUID:dead", "Gone"]})
ours = dict(prune.OURS)
prune.OURS.clear()
prune.OURS.update({"A": "a", "NoMeta": "n"})  # NoMeta: a new asmdef with no .meta yet, loaded without a GUID
expect("missing references: a name of a loaded asmdef with no .meta is not missing; an unknown name is",
       prune.missing_refs({"A": {"d": {"references": ["NoMeta", "Gone"]}}}, {}), {"A": ["Gone"]})
prune.OURS.clear()
prune.OURS.update(ours)
expect("a missing blocker is named so", prune.blocker("GUID:dead"), "GUID:dead (missing)")

# core: a flagged assembly is core only when everything below it is ours and flagged; blockers come
# with the shortest chain; the test runner assemblies never block.
graph = {
    "Company.Pure": ["Company.Leaf"],
    "Company.Leaf": [],
    "Company.Tests": ["Company.Pure", "Company.Helpers", "UnityEngine.TestRunner", "UnityEditor.TestRunner"],
    "Company.Helpers": ["Company.Deep"],
    "Company.Deep": ["Zenject", "GUID:unknown"],
    "Company.Client": ["UniRx"],
}
flagged = {"Company.Pure", "Company.Leaf", "Company.Tests", "Company.Helpers", "Company.Deep"}
blockers = prune.core_blockers(graph, flagged)
expect("a flagged tree is core", blockers["Company.Pure"], {})
expect("test runner refs do not block", "UnityEngine.TestRunner" in blockers["Company.Tests"], False)
expect("a blocker two levels down comes with its chain", blockers["Company.Tests"],
       {"Zenject": ("Company.Helpers", "Company.Deep"), "GUID:unknown": ("Company.Helpers", "Company.Deep")})
expect("a direct blocker has an empty chain", blockers["Company.Deep"], {"Zenject": (), "GUID:unknown": ()})
expect("an unflagged assembly of ours blocks too", blockers["Company.Client"], {"UniRx": ()})

with tempfile.TemporaryDirectory() as root:
    dag, repo = os.path.join(root, "Library/Bee/artifacts/x.dag"), os.path.join(root, "wt")
    for rel in ("A/A.asmdef", "A/a.cs", "A/Nested/N.asmdef", "A/Nested/n.cs", "C/C.asmdef", "C/c.cs", "D/D.asmdef"):
        os.makedirs(os.path.dirname(os.path.join(repo, rel)), exist_ok=True)
        open(os.path.join(repo, rel), "w").close()
    os.makedirs(dag)
    for dll in ("Pkg", "Added", "Gone", "Company.D"):
        open(f"{dag}/{dll}.ref.dll", "w").close()
    open(f"{dag}/Company.A.rsp", "w").write("\n".join([
        "-target:library", '-out:"Library/Bee/artifacts/x.dag/Company.A.dll"', '-refout:"Library/Bee/artifacts/x.dag/Company.A.ref.dll"',
        '-r:"Assets/Plugins/R3.dll"', '-r:"Library/Bee/artifacts/x.dag/Company.Old.ref.dll"', '-r:"Library/Bee/artifacts/x.dag/Pkg.ref.dll"',
        '-r:"Library/Bee/artifacts/x.dag/Gone.ref.dll"', '-r:"Library/Bee/artifacts/x.dag/Removed.ref.dll"', '-r:"Library/Bee/artifacts/x.dag/UnityEngine.UI.ref.dll"',
        '"Assets/Game/A/stale.cs"', "-define:X"]))
    prune.DAG, prune.REPO, prune.FRESH = dag, repo, {"Company.B": "/tmp/ref/Company.B.dll"}
    prune.OURS.update({"Company.A": "A", "Company.B": "B", "Company.C": "C", "Company.D": "D", "Company.Old": "O"})
    prune.DEPS.update({"Company.A": {"Company.B", "Company.C", "Company.D", "Pkg", "Added", "Gone", "GUID:dead"}})
    flags, sources = prune.rsp_lines("Company.A", drop={"Gone"})
    rsp_path = f"{dag}/Company.A.rsp"
    with open(rsp_path, "rb") as stream:
        crlf = stream.read().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    open(rsp_path, "wb").write(b"-unsafe+\r\n" + crlf)
    expect("CRLF response files also drop stale references and unsafe mode",
           prune.rsp_lines("Company.A", drop={"Gone"}), (flags, sources))
    # D's last script moved out (to B, say), its asmdef left: Unity builds no D, so its old code must not reach A
    # (a false green, or CS0433 beside B's new copy of the class)
    expect("rsp: an assembly with no script of its own gives its consumer no template ref.dll",
           f'-r:"{dag}/Company.D.ref.dll"' in flags, False)
    expect("rsp: template flags kept, ours from the .asmdef (fresh, else the template's), packages it added; the drop, and a package the .asmdef no longer names, left out; Unity's own UI kept",
           flags, ["-target:library", '-r:"Assets/Plugins/R3.dll"', '-r:"Library/Bee/artifacts/x.dag/Pkg.ref.dll"',
                   '-r:"Library/Bee/artifacts/x.dag/UnityEngine.UI.ref.dll"', "-define:X",
                   f'-r:"{dag}/Added.ref.dll"', '-r:"/tmp/ref/Company.B.dll"', f'-r:"{dag}/Company.C.ref.dll"'])
    expect("rsp: sources are this checkout's, nested assembly left out", sources, [os.path.join(repo, "A/a.cs").replace(os.sep, "/")])
    expect("rsp: none for a new assembly", prune.rsp_lines("Company.B"), None)
    unity = "/Applications/Unity.app/Contents/Managed/UnityEngine"
    open(f"{dag}/Company.E.rsp", "w").write(f'-r:"{unity}/UnityEngine.CoreModule.dll"\n-r:"/Applications/Unity.app/Contents/x/netstandard.dll"')
    open(f"{dag}/Company.F.rsp", "w").write('-r:"/Applications/Unity.app/Contents/x/netstandard.dll"\n-define:F')
    prune.OURS.update({"Company.E": "A", "Company.F": "A"})
    prune.DEPS.update({"Company.E": set(), "Company.F": set()})
    prune.NO_ENGINE.add("Company.E")
    prune.unity_dlls.cache_clear()  # the A case above had no donor yet
    core = f'-r:"{unity}/UnityEngine.CoreModule.dll"'
    expect("rsp: an assembly the branch made engine-free loses UnityEngine", core in prune.rsp_lines("Company.E")[0], False)
    expect("rsp: one the branch gave UnityEngine back gets the install's DLLs of an assembly that has them",
           sorted(prune.rsp_lines("Company.F")[0]), sorted(["-define:F", core, '-r:"/Applications/Unity.app/Contents/x/netstandard.dll"']))

with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    for rel in ("K/A/a.cs", "K/A/Sub/S.asmdef", "K/A/Sub/x.cs", "K/E/E.asmdef"):
        os.makedirs(os.path.dirname(rel), exist_ok=True)
        open(rel, "w").close()
    info = {"A": {"dir": "K/A"}, "S": {"dir": "K/A/Sub"}, "E": {"dir": "K/E"}, "B": {"dir": "K/B"}}
    expect("touched: the deepest owner, an asmdef counts, an assembly without scripts does not, other files neither",
           prune.touched(["K/A/a.cs", "K/A/Sub/S.asmdef", "K/E/E.asmdef", "K/B/b.png", "K/A/Sub/x.cs"], info),
           (["A", "S"], {"K/A/a.cs", "K/A/Sub/x.cs"}))

expect("base: the fewest own commits wins, a tie keeps the first listed",
       [prune.pick_base([("origin/main", 4, "a"), ("origin/feature", 2, "b"), ("origin/other", 9, "c")])[0],
        prune.pick_base([("origin/main", 2, "a"), ("origin/feature", 2, "a")])[0]],
       ["origin/feature", "origin/main"])

prune.OURS.clear(); prune.DEPS.clear()
prune.OURS.update(dict.fromkeys(["Core", "Mid", "Top", "Side", "Pkg.Free"], ""))
prune.DEPS.update({"Core": set(), "Mid": {"Core", "Zenject"}, "Top": {"Mid"}, "Side": {"Zenject"}, "Pkg.Free": set()})
expect("dependents: the named, and what references them directly or through others", prune.dependents(["Core"]), ["Core", "Mid", "Top"])

import subprocess
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    git = lambda *args: subprocess.run(["git", *args], capture_output=True, text=True, check=True)
    git("init", "-q"); git("config", "user.email", "t@t"); git("config", "user.name", "t")
    for rel in ("Assets/Game/A/A.asmdef", "Assets/Game/A/x.cs", "Assets/Game/A/y.cs", "Assets/Game/A/z.cs",
                "Assets/Game/B/B.asmdef", "Assets/Game/B/b.cs"):
        os.makedirs(os.path.dirname(rel), exist_ok=True)
        open(rel, "w").write(rel)
    git("add", "."); git("commit", "-qm", "base"); git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("rm", "-q", "Assets/Game/A/x.cs"); git("mv", "Assets/Game/A/y.cs", "Assets/Game/B/y.cs"); git("commit", "-qm", "branch")
    with contextlib.redirect_stdout(io.StringIO()):
        changed, _ = prune.branch_changes()
    expect("branch: a deleted file and both sides of a move count",
           sorted(changed), ["Assets/Game/A/x.cs", "Assets/Game/A/y.cs", "Assets/Game/B/y.cs"])
    info = {"A": {"dir": "Assets/Game/A"}, "B": {"dir": "Assets/Game/B"}}
    expect("branch: they touch both assemblies", prune.touched(changed, info)[0], ["A", "B"])

with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    git = lambda *args: subprocess.run(["git", *args], capture_output=True, text=True, check=True)
    git("init", "-q"); git("config", "user.email", "t@t"); git("config", "user.name", "t")
    files = {"Assets/Game/Old/N.Old.asmdef": '{"name": "N.Old"}', "Assets/Game/Old/N.Old.asmdef.meta": "guid: 0ld",
             "Assets/Game/Old/Old.cs": "class Old {}",
             "Assets/Game/User/N.User.asmdef": '{"name": "N.User", "references": ["GUID:0ld"]}', "Assets/Game/User/U.cs": "class U {}",
             "Assets/Game/Other/N.Other.asmdef": '{"name": "N.Other"}', "Assets/Game/Other/O.cs": "class O {}"}
    for rel, text in files.items():
        os.makedirs(os.path.dirname(rel), exist_ok=True)
        open(rel, "w").write(text)
    git("add", "."); git("commit", "-qm", "base"); git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("rm", "-rq", "Assets/Game/Old"); git("commit", "-qm", "drop Old")
    with contextlib.redirect_stdout(io.StringIO()):
        changed, _ = prune.branch_changes()
    info = {name: {"dir": f"Assets/Game/{folder}", "d": json.loads(files[f"Assets/Game/{folder}/{name}.asmdef"])}
            for name, folder in (("N.User", "User"), ("N.Other", "Other"))}
    expect("branch: an assembly deleted whole brings in those that reference it (by GUID), not the others",
           prune.touched(changed, info)[0], ["N.User"])

real = (prune.load, prune.run_all)
prune.load = lambda: ({"N.A": {"dir": "A", "d": {}}}, {})
prune.run_all = lambda pool, fn, items, label, hit=None, hit_label="", **kwargs: [(False, "Unhandled exception: compiler crashed")]
try:
    with contextlib.redirect_stdout(io.StringIO()):
        prune.verify_edits(["A/a.cs"])
    expect("verify: a compiler that failed with no error CS line", "passed", "not passed")
except SystemExit as stop:
    expect("verify: a compiler that failed with no error CS line is not a pass", "not verified" in str(stop.code), True)
prune.load, prune.run_all = real

def branch_repo(files, change):
    """A scratch repo with these files on the base (origin/main), then the change on the branch:
    (branch_changes, the assemblies here from load())."""
    git = lambda *args: subprocess.run(["git", *args], capture_output=True, text=True, check=True)
    git("init", "-q"); git("config", "user.email", "t@t"); git("config", "user.name", "t")
    for rel, text in files.items():
        os.makedirs(os.path.dirname(rel), exist_ok=True)
        open(rel, "w").write(text)
    git("add", "."); git("commit", "-qm", "base"); git("update-ref", "refs/remotes/origin/main", "HEAD")
    change(git)
    git("add", "-A"); git("commit", "-qm", "branch")
    with contextlib.redirect_stdout(io.StringIO()):
        changed, _ = prune.branch_changes()
        info, _ = prune.load()
    return changed, info


with tempfile.TemporaryDirectory() as root, contextlib.chdir(root), patch.dict(os.environ, KIT_BASE=""):
    def create_stack(git):
        git("switch", "-c", "stack/parent")
        with open("Assets/Parent.cs", "w") as file:
            file.write("class Parent {}")
        git("add", "."); git("commit", "-qm", "parent")
        git("switch", "-c", "stack/feature")
        git("config", "branch.stack/feature.kitBase", "stack/parent")
        with open("Assets/Feature.cs", "w") as file:
            file.write("class Feature {}")

    changed, _ = branch_repo({"Assets/Root.asmdef": '{"name": "Root"}'}, create_stack)
    expect("branch: local base excludes the parent branch's files", changed, ["Assets/Feature.cs"])
    with patch.dict(os.environ, KIT_BASE="origin/main"):
        expect("branch: KIT_BASE overrides the configured base", prune.branch_changes()[0],
               ["Assets/Feature.cs", "Assets/Parent.cs"])
        expect("branch: an explicit base overrides KIT_BASE", prune.branch_changes("HEAD")[0], [])
    subprocess.run(["git", "switch", "--detach", "-q"], check=True)
    expect("branch: detached HEAD uses the default base", prune.branch_changes()[0], ["Assets/Feature.cs", "Assets/Parent.cs"])


# load: an asmdef not yet added to git counts (with or without its .meta); a tracked one deleted from disk does not
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    git = lambda *args: subprocess.run(["git", *args], capture_output=True, text=True, check=True)
    git("init", "-q")
    for name in ("Tracked", "Deleted", "Untracked", "NoMeta"):
        os.makedirs(f"Assets/Game/{name}")
        open(f"Assets/Game/{name}/N.{name}.asmdef", "w").write(json.dumps({"name": f"N.{name}"}))
        if name != "NoMeta":
            open(f"Assets/Game/{name}/N.{name}.asmdef.meta", "w").write(f"guid: {name.lower()}1")
    git("add", "Assets/Game/Tracked", "Assets/Game/Deleted")
    os.remove("Assets/Game/Deleted/N.Deleted.asmdef")
    info, guid = prune.load()
    expect("load: untracked asmdefs count, with or without .meta; a deleted tracked one does not",
           (sorted(info), sorted(guid.values())), (["N.NoMeta", "N.Tracked", "N.Untracked"], ["N.Tracked", "N.Untracked"]))

# All project folders and embedded packages are owned; downloaded package caches remain external.
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    git = lambda *args: subprocess.run(["git", *args], capture_output=True, text=True, check=True)
    git("init", "-q")
    files = {
        "Assets/Unrelated/Runtime/Game.asmdef": '{"name":"Acme.Game","references":["GUID:embedded","GUID:registry"]}',
        "Assets/Unrelated/Runtime/Game.cs": "class Game { }",
        "Packages/com.example.embedded/Runtime/E.asmdef": '{"name":"Example.Embedded"}',
        "Packages/com.example.embedded/Runtime/E.asmdef.meta": "guid: embedded",
        "Packages/com.example.embedded/Runtime/E.cs": "class E { }",
        "Packages/com.example.embedded/Shared/S.asmref": '{"reference":"Example.Embedded"}',
        "Packages/com.example.embedded/Shared/S.cs": "class S { }",
        "Library/PackageCache/com.example.registry/R.asmdef": '{"name":"Example.Registry"}',
        "Library/PackageCache/com.example.registry/R.asmdef.meta": "guid: registry",
        "Library/Bee/artifacts/x.dag/Example.Registry.rsp": '\"Packages/com.example.registry/R.cs\"',
        "Library/Bee/artifacts/x.dag/Removed.Embedded.rsp": '\"Packages/com.example.removed/E.cs\"',
    }
    for path_, text in files.items():
        os.makedirs(os.path.dirname(path_), exist_ok=True)
        open(path_, "w").write(text)
    prune.REPO = root
    prune.template_root.cache_clear(); prune.foreign_asmdefs.cache_clear(); prune.was_ours.cache_clear()
    info, guids = prune.load()
    expect("arbitrary Assets and embedded Packages asmdefs are owned", sorted(info), ["Acme.Game", "Example.Embedded"])
    expect("registry reference resolves but is not owned", (guids["registry"], "Example.Registry" in prune.OURS), ("Example.Registry", False))
    expect("embedded package asmref contributes its scripts", sorted(prune.scripts("Packages/com.example.embedded/Runtime")), ["Packages/com.example.embedded/Runtime/E.cs", "Packages/com.example.embedded/Shared/S.cs"])
    prune.DAG = f"{root}/Library/Bee/artifacts/x.dag"
    expect("downloaded package rsp is not mistaken for a deleted embedded assembly", prune.was_ours("Example.Registry"), False)
    expect("a deleted embedded assembly rsp is recognized", prune.was_ours("Removed.Embedded"), True)
    os.makedirs("Assets/Duplicate")
    open("Assets/Duplicate/D.asmdef", "w").write('{"name":"Acme.Game"}')
    try:
        prune.load()
        expect("duplicate assembly names", "accepted", "refused")
    except SystemExit as stop:
        expect("duplicate assembly names fail before edits", "duplicate asm name Acme.Game" in str(stop.code), True)
    prune.template_root.cache_clear(); prune.foreign_asmdefs.cache_clear(); prune.was_ours.cache_clear()

# candidates: a tracked script deleted from the disk (Unity deletes without git rm) is no source, not a crash
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    git = lambda *args: subprocess.run(["git", *args], capture_output=True, text=True, check=True)
    git("init", "-q")
    for rel, text in {"Assets/Game/A/Gone.cs": "class G { Bee b; }", "Assets/Game/A/Kept.cs": "class K { }",
                      "Assets/Game/A/New.cs": "class N { }", "Assets/Game/B/B.cs": "class Bee { }"}.items():
        os.makedirs(os.path.dirname(rel), exist_ok=True)
        open(rel, "w").write(text)
    git("add", "Assets/Game/A/Gone.cs", "Assets/Game/A/Kept.cs", "Assets/Game/B/B.cs")
    os.remove("Assets/Game/A/Gone.cs")
    prune.foreign_asmdefs.cache_clear(); prune.template_root.cache_clear()
    info = {"N.A": {"dir": "Assets/Game/A", "d": {"references": ["N.B"]}},
            "N.B": {"dir": "Assets/Game/B", "d": {}}}
    expect("candidates: the deleted script that used B is gone, so B is a candidate", prune.candidates(info, {}), ({"N.A": ["N.B"]}, {}))
    # [Bee] names BeeAttribute: the prefilter misses it, and under #if the editor's compile does not see it either
    open("Assets/Game/A/Kept.cs", "w").write("class K {\n#if UNITY_ANDROID\n    [Bee] void M() { }\n#endif\n}\n")
    open("Assets/Game/B/B.cs", "w").write("class BeeAttribute : System.Attribute { }")
    expect("candidates: an assembly with #if is held back, its references never compiled away",
           prune.candidates(info, {}), ({}, {"N.A": ["N.B"]}))

with contextlib.redirect_stdout(io.StringIO()) as said:
    cache = {}
    before = {"Assets/A.cs": 1, "Assets/B.cs": 2}
    after = {"Assets/A.cs": 3, "Library/Bee/test.rsp": 4}
    prune.cache_result(cache, "slot", {"key": "k1"}, before, after)
expect("a result whose inputs changed during the run is not cached, and the run says so",
       (cache, said.getvalue().splitlines()), ({}, ["! 3 files changed (2 C#, 1 Library/Bee) · uncached · rerun"]))
with contextlib.redirect_stdout(io.StringIO()) as said:
    prune.cache_result(cache, "slot", {}, before, after, details=True)
expect("details show each changed input once in path order", said.getvalue().splitlines()[1:],
       ["    modified  Assets/A.cs", "    removed  Assets/B.cs", "    added  Library/Bee/test.rsp"])

with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    cache = {f"slot{n}": {"key": n} for n in range(prune.CACHE_SLOTS)}
    with contextlib.redirect_stdout(io.StringIO()):
        prune.cache_result(cache, "slot0", {"key": "again"}, {}, {})
        prune.cache_result(cache, "new", {"key": "new"}, {}, {})
    kept = json.load(open(prune.CACHE))
    expect("cache: the last CACHE_SLOTS slots, a slot written again counts as new, no temp file left",
           (len(kept), "slot0" in kept, "slot1" in kept, "new" in kept, os.listdir("Library")),
           (prune.CACHE_SLOTS, True, False, True, ["kit-asm.json"]))


# an asmdef git does not list (not added yet, or .gitignore'd) is still one Unity compiles: not "missing"
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    git = lambda *args: subprocess.run(["git", *args], capture_output=True, text=True, check=True)
    git("init", "-q")
    for rel, text in {"Assets/Plugins/P/P.asmdef": '{"name": "P"}', "Assets/Plugins/P/P.asmdef.meta": "guid: p1",
                      "Assets/Hidden/H.asmdef": '{"name": "H"}', "Assets/Hidden/H.asmdef.meta": "guid: h1",
                      "Assets/Samples~/S.asmdef": '{"name": "S"}', "Assets/Samples~/S.asmdef.meta": "guid: s1",
                      "Assets/Plugins/Q/Q.asmdef": '{"name": "Q"}',  # no .meta yet: Unity has not imported it
                      "Assets/Game/A/N.A.asmdef": '{"name": "N.A", "references": ["GUID:p1", "GUID:h1", "GUID:s1", "Q"]}',
                      "Assets/Game/A/N.A.asmdef.meta": "guid: a1", ".gitignore": "Assets/Hidden/\n"}.items():
        os.makedirs(os.path.dirname(rel) or ".", exist_ok=True)
        open(rel, "w").write(text)
    prune.foreign_asmdefs.cache_clear(); prune.template_root.cache_clear()
    info, guid = prune.load()
    expect("missing: an untracked plugin, a git-ignored one and one named before its .meta are there; one in a folder Unity skips (~) is not",
           prune.missing_refs(info, guid), {"N.A": ["GUID:s1"]})
    prune.DAG = root
    before = prune.input_snapshot([])
    open("Assets/Game/A/N.A.asmdef.meta", "w").write("guid: a2 ")
    after_meta = prune.input_snapshot([])
    open(".gitignore", "a").write("Assets/Game/A/Gen.cs\n")
    open("Assets/Game/A/Gen.cs", "w").write("class G { }")
    after_ignored = prune.input_snapshot([])
    os.makedirs("Packages/P")
    open("Packages/P/P.asmdef", "w").write('{"name": "Embedded.P"}')
    expect("fingerprint: a changed .meta, a git-ignored script and an embedded package's asmdef each change the key",
           len({prune.cache_key([], snapshot) for snapshot in (before, after_meta, after_ignored, prune.input_snapshot([]))}), 4)
    open("Assets/Plugins/P/P.dll", "w").write("v1")
    with_dll = prune.input_snapshot([])
    open("Assets/Plugins/P/P.dll", "w").write("v2, longer")
    expect("fingerprint: a plugin DLL replaced changes the key", prune.input_snapshot([]) != with_dll, True)
    source = "Assets/Game/A/Gen.cs"
    before = prune.input_snapshot([])
    stat = os.stat(source)
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns - 1_000_000_000))
    after = prune.input_snapshot([])
    expect("fingerprint: dating a source to its last commit preserves the snapshot and cache key",
           (after, prune.cache_key([], after)), (before, prune.cache_key([], before)))
    for rel in ("Assets/Plugins/P/P.dll", "Packages/P/P.dll"):
        with open(rel, "wb") as stream: stream.write(b"aa")
        before_hash, before_fingerprint = prune.file_sha(rel), prune.input_snapshot([])
        stat = os.stat(rel)
        with open(rel, "wb") as stream: stream.write(b"bb")
        os.utime(rel, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        expect("same-size same-mtime replacement changes hash and fingerprint",
               (prune.file_sha(rel) != before_hash, prune.input_snapshot([]) != before_fingerprint), (True, True))
    os.makedirs("Assets/Shared")
    open("Assets/Shared/Shared.asmref", "w").write('{"reference": "GUID:a2"}')
    open("Assets/Shared/S.cs", "w").write("class S { }")
    os.makedirs("Assets/Game/A/Ext")
    open("Assets/Game/A/Ext/Ext.asmref", "w").write('{"reference": "N.A"}')  # back to its own assembly
    open("Assets/Game/A/Ext/E.cs", "w").write("class E { }")
    prune.load()
    expect("asmref: an assembly's scripts take in the folders .asmref files hand to it (by GUID, by name, nested in it)",
           sorted(prune.scripts("Assets/Game/A")),
           ["Assets/Game/A/Ext/E.cs", "Assets/Game/A/Gen.cs", "Assets/Shared/S.cs"])
    relative = prune.scripts("Assets/Game/A")
    absolute = prune.scripts(os.path.join(prune.REPO, "Assets/Game/A"))
    expect("scripts: asked with an absolute folder after a relative one, the paths are absolute — csc runs in another checkout",
           (all(map(os.path.isabs, absolute)), any(map(os.path.isabs, relative)), prune.scripts("Assets/Game/A") == relative), (True, False, True))
    relative.clear()
    expect("scripts: a caller's list is its own", len(prune.scripts("Assets/Game/A")), 3)
    expect("asmref: a file in such a folder belongs to the assembly it names",
           prune.homes(prune.load()[0])["Assets/Shared"], "Assets/Game/A")
    expect("own sources: a folder with an .asmref of its own is not the folder's",
           sorted(prune.own_sources("Assets/Game/A")), ["Assets/Game/A/Gen.cs"])
    prune.ASMREF_DIRS.clear()

# a failed verify puts every edited file back
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    os.makedirs("A")
    open("A/a.cs", "wb").write(b"\xef\xbb\xbfusing System;\nusing Foo;\nclass A { }\n")
    with contextlib.redirect_stdout(io.StringIO()):
        prune.apply_usings({"A/a.cs": [2]})
    real = (prune.load, prune.run_all)
    prune.load = lambda: ({"N.A": {"dir": "A", "d": {}}}, {})
    prune.run_all = lambda pool, fn, items, label, hit=None, hit_label="", **kwargs: [(False, "A/a.cs(3,11): error CS0246: no Foo")]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            prune.verify_edits(["A/a.cs"])
        expect("verify: a broken edit", "passed", "refused")
    except SystemExit as stop:
        expect("verify: a broken edit is put back, and the run says so",
               (open("A/a.cs", "rb").read(), "1 file put back" in str(stop.code)),
               (b"\xef\xbb\xbfusing System;\nusing Foo;\nclass A { }\n", True))
    with contextlib.redirect_stdout(io.StringIO()):
        prune.apply_usings({"A/a.cs": [2]})
    prune.run_all = lambda pool, fn, items, label, hit=None, hit_label="", **kwargs: [(None, "")]
    with contextlib.redirect_stdout(io.StringIO()):
        verified = prune.verify_edits(["A/a.cs"])
    expect("verify: an assembly with no rsp to check the edit with gets the file back",
           (verified, b"using Foo;" in open("A/a.cs", "rb").read()), (False, True))
    prune.load, prune.run_all = real
    prune.EDITED.clear()

# usings: an assembly with #line gives no file:line to edit
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    for rel, text in {"L/a.cs": '// x\u2028#line 1 "b.cs"\nusing System;\n', "P/p.cs": "using System;\n"}.items():
        os.makedirs(os.path.dirname(rel), exist_ok=True)
        open(rel, "w").write(text)
    prune.OURS.clear(); prune.OURS.update({"N.L": "L", "N.P": "P"})
    real = (prune.run_all, prune.unused_usings)
    prune.run_all = lambda pool, fn, items, label, hit=None, hit_label="", **kwargs: [fn(item) for item in items]
    prune.unused_usings = lambda name, csc, analyzers: (True, [(prune.OURS[name] + "/x.cs", 1)], [])
    found, skipped = prune.scan_usings(["N.L", "N.P"], None, [])
    expect("usings: an assembly with #line is not checked, the others are",
           (found, sorted(skipped)), ([("N.P", "P/x.cs", 1)], ["N.L"]))
    prune.run_all, prune.unused_usings = real


def asm(folder, name, guid, refs=(), scripts=("X.cs",)):
    out = {f"Assets/Game/{folder}/{name}.asmdef": json.dumps({"name": name, "references": list(refs)}),
           f"Assets/Game/{folder}/{name}.asmdef.meta": f"guid: {guid}"}
    return out | {f"Assets/Game/{folder}/{script}": "class C {}" for script in scripts}


for before, after, old_owner, new_owner in [
    ("GUID:b1", "N.C", "N.B", "N.C"), (None, "GUID:b1", "N.A", "N.B"), ("N.B", None, "N.B", "N.A"),
]:
    with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
        path = "Assets/Game/A/Shared/R.asmref"
        files = asm("A", "N.A", "a1") | asm("B", "N.B", "b1") | asm("C", "N.C", "c1")
        files["Assets/Game/A/Shared/R.cs"] = "class Routed {}"
        if before:
            files[path] = json.dumps({"reference": before})
        def change(git):
            if after:
                open(path, "w").write(json.dumps({"reference": after}))
            else:
                git("rm", path)
        changed, info = branch_repo(files, change)
        expect("changed asmref includes both owners", prune.touched(changed, info)[0], sorted([old_owner, new_owner]))

with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    files = asm("Parent", "N.Parent", "p1", scripts=("P.cs",)) | asm("Parent/Child", "N.Child", "c1", scripts=("C.cs",)) \
        | asm("Use", "N.Use", "u1", ["GUID:c1"], ("U.cs",)) | asm("Other", "N.Other", "o1", scripts=("O.cs",))
    changed, info = branch_repo(files, lambda git: git("rm", "-rq", "Assets/Game/Parent/Child"))
    expect("branch: an assembly deleted nested in another brings in those that reference it (by GUID)",
           prune.touched(changed, info)[0], ["N.Parent", "N.Use"])
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    files = asm("Ünï", "N.Unicode", "x1") | asm("Use", "N.Use", "u1", ["GUID:x1"], ("U.cs",))
    changed, info = branch_repo(files, lambda git: git("rm", "-rq", "Assets/Game/Ünï"))
    expect("branch: a deleted assembly under a non-ASCII path (git quotes it without -z) brings in its users",
           prune.touched(changed, info)[0], ["N.Use"])
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    files = asm("Removed", "N.Removed", "r1") | asm("Direct", "N.Direct", "d1", ["GUID:r1"]) \
        | asm("Indirect", "N.Indirect", "i1", ["N.Direct"])
    changed, info = branch_repo(files, lambda git: git("rm", "-rq", "Assets/Game/Removed"))
    expect("branch: only direct users of a deleted assembly are included",
           prune.touched(changed, info, include_direct_users=True)[0], ["N.Direct"])
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    files = asm("A", "N.A", "a1", scripts=("Only.cs",)) | asm("C", "N.C", "c1", scripts=("C.cs",)) \
        | asm("Use", "N.Use", "u1", ["N.A"], ("U.cs",)) | asm("Other", "N.Other", "o1", scripts=("O.cs",))
    changed, info = branch_repo(files, lambda git: git("mv", "Assets/Game/A/Only.cs", "Assets/Game/C/Only.cs"))
    expect("branch: the last script moved out of an assembly (its asmdef stays): those that use it come in, by name",
           prune.touched(changed, info)[0], ["N.C", "N.Use"])

with tempfile.TemporaryDirectory() as root:
    dag = f"{root}/x.dag"
    os.makedirs(dag)
    open(f"{dag}/N.Gone.rsp", "w").write('"Assets/Game/Gone/G.cs"')
    open(f"{dag}/N.Gone.ref.dll", "w").close()
    open(f"{dag}/N.Use.rsp", "w").write('-r:"Library/Bee/artifacts/x.dag/N.Gone.ref.dll"\n-define:X')
    prune.DAG, prune.REPO = dag, root
    prune.OURS.clear(); prune.OURS.update({"N.Use": "Use"})
    prune.DEPS.clear(); prune.DEPS.update({"N.Use": {"N.Gone"}})
    prune.was_ours.cache_clear()
    flags = prune.rsp_lines("N.Use")[0]
    expect("rsp: a consumer naming an assembly the branch deleted gets no stale ref.dll (its csc is to fail)",
           ("-define:X" in flags, any("N.Gone" in line for line in flags)), (True, False))

with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    files = asm("Old", "N.Old", "o1", scripts=("O.cs",)) | asm("Use", "N.Use", "u1", ["N.Old"], ("U.cs",)) \
        | asm("Other", "N.Other", "x1", scripts=("X.cs",))
    rename = lambda git: open("Assets/Game/Old/N.Old.asmdef", "w").write(json.dumps({"name": "N.Renamed"}))
    changed, info = branch_repo(files, rename)
    expect("branch: an assembly renamed in place brings in those that still name it by the old name",
           prune.touched(changed, info)[0], ["N.Renamed", "N.Use"])

plain = prune.help_text(False)
expect("help: at most 100 columns, every command in it, bold only on a terminal",
       (max(map(len, plain.splitlines())) <= 100, [c for c in ("check", "fix", "compile", "refs", "usings", "engine", "core", "reset")
                                                    if f"\n  {c} " not in plain], "\033[" in plain, "\033[1mcheck\033[0m" in prune.help_text(True)),
       (True, [], False, True))
commands = ("refs", "usings", "engine", "core", "check", "fix", "compile", "reset")
for argv, code in [(["-h"], 0), ([], 0), (["bogus"], 1)] + [([c, h], 0) for c in commands for h in ("-h", "--help")]:
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            prune.main(argv)
    except SystemExit as stop:
        expect(f"help: kit-asm {' '.join(argv)} exits {code}", stop.code, code)

with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    files = asm("Old", "N.Old", "o1", scripts=("O.cs",)) | asm("Use", "N.Use", "u1", ["GUID:o1"], ("U.cs",)) \
        | asm("Other", "N.Other", "x1", scripts=("X.cs",))
    changed, info = branch_repo(files, lambda git: open("Assets/Game/Old/N.Old.asmdef.meta", "w").write("guid: o2"))
    expect("branch: an asmdef given a new GUID brings in those that still reference the old one",
           prune.touched(changed, info)[0], ["N.Old", "N.Use"])

with tempfile.TemporaryDirectory() as dag:
    open(f"{dag}/N.U.rsp", "w").write("-define:X\n-unsafe")
    prune.DAG, prune.REPO = dag, dag
    prune.OURS.clear(); prune.OURS.update({"N.U": "U"})
    prune.DEPS.clear(); prune.DEPS.update({"N.U": set()})
    prune.UNSAFE.clear()
    off = prune.rsp_lines("N.U")[0]
    prune.UNSAFE.add("N.U")
    expect("rsp: allowUnsafeCode as the .asmdef says now, not as Unity wrote the template",
           ("-unsafe" in off, prune.rsp_lines("N.U")[0].count("-unsafe")), (False, 1))
    prune.UNSAFE.clear()

# Ctrl-C (or a crash) between an edit and its verify puts the file back
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    open("a.cs", "w").write("using A;\nclass C { }\n")
    def interrupted(*args):
        prune.write_edit("a.cs", open("a.cs", "rb").read(), "class C { }\n")
        raise KeyboardInterrupt
    real = prune.refs
    prune.refs = interrupted
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            prune.main(["refs"])
    except KeyboardInterrupt:
        pass
    prune.refs = real
    expect("Ctrl-C before verify: the edited file is put back", open("a.cs").read(), "using A;\nclass C { }\n")

with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    for path in ("shared.cs", "other.cs", "replaced.cs"):
        open(path, "wb").write(b"original")
        prune.write_edit(path, b"original", "first edit")
        prune.write_edit(path, b"first edit", "verified later")
    open("shared.cs", "wb").write(b"newer user edit")
    open("replacement", "wb").write(b"verified later")
    os.replace("replacement", "replaced.cs")
    try:
        prune.restore_edits()
    except SystemExit as error:
        assert "shared.cs" in str(error) and "replaced.cs" in str(error)
    else:
        raise AssertionError("expected a rollback conflict")
    expect("rollback preserves concurrent edits and restores unaffected files",
           [open(p, "rb").read() for p in ("shared.cs", "other.cs", "replaced.cs")], [b"newer user edit", b"original", b"verified later"])

# the template: a Library with this checkout's packages — an agent's worktree on a branch with other packages
# than the main worktree's takes a kit-unity mirror's that Unity built for its branch
with tempfile.TemporaryDirectory() as root:
    main, tree, mirror = (os.path.realpath(f"{root}/{name}") for name in ("main", "tree", "Kit.tests"))
    def checkout(path, lock, library=True):
        os.makedirs(f"{path}/Packages", exist_ok=True)
        open(f"{path}/Packages/packages-lock.json", "w").write(lock)
        if library:
            os.makedirs(f"{path}/Library/Bee/artifacts/x.dag", exist_ok=True)
            open(f"{path}/Library/Bee/artifacts/x.dag/A.rsp", "w").close()
    git = lambda *args: subprocess.run(["git", *args], capture_output=True, text=True, check=True, cwd=main)
    os.makedirs(main); git("init", "-q"); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base")
    git("worktree", "add", "-q", tree)
    checkout(main, "develop: R3"), checkout(tree, "staging: UniRx", library=False), checkout(mirror, "staging: UniRx")
    checkout(mirror + "-2", "develop: R3")
    real_mirror, prune.MIRROR = prune.MIRROR, mirror
    with contextlib.chdir(tree):
        prune.template_root.cache_clear()
        picked = prune.template_root()
        checkout(mirror, "something else")
        prune.template_root.cache_clear()
        fallback = prune.template_root()
    prune.MIRROR = real_mirror
    prune.template_root.cache_clear()
    expect("template: the mirror with this checkout's packages; with none, the main worktree as before",
           tuple(os.path.normcase(os.path.realpath(path)) for path in (picked, fallback)),
           tuple(os.path.normcase(os.path.realpath(path)) for path in (mirror, main)))

# A mirror-local assembly-first Unity filter has the same references as its built-in package.
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory).resolve()
    package = root / 'Logs' / ('kit-test-framework-' + 'a' * 20)
    package.mkdir(parents=True)
    (root / 'Logs/.kit-unity-mirror').touch()
    (root / 'Packages').mkdir()
    (package / 'package.json').write_text('{"version":"1.6.0"}')
    (package / 'Runner.asmdef').write_text('{"name":"Runner"}')
    key = 'com.unity.test-framework'
    expected = {'dependencies': {key: {'source': 'builtin', 'version': '1.6.0'}, 'other': '1'}}
    actual = {'dependencies': {key: {'source': 'local', 'version': 'file:' + package.as_posix()}, 'other': '1'}}
    lock = root / 'Packages/packages-lock.json'
    lock.write_text(json.dumps(actual))
    assert prune.same_package_file(root, 'Packages/packages-lock.json', json.dumps(expected).encode())
    with patch.object(prune, 'template_root', return_value=str(root)):
        assert str(package / 'Runner.asmdef') in prune.package_asmdefs('*.asmdef')
    actual['dependencies']['other'] = '2'
    lock.write_text(json.dumps(actual))
    assert not prune.same_package_file(root, 'Packages/packages-lock.json', json.dumps(expected).encode())

# Compiler discovery uses the native editor Data/ directory, including custom install locations.
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    subprocess.run(["git", "init", "-q"], check=True)
    native = os.path.join(root, "Custom Install", "Editor")
    os.makedirs(f"{native}/Data/Resources/Scripting/DotNetSdkRoslyn")
    open(f"{native}/Data/Resources/Scripting/DotNetSdkRoslyn/csc.dll", "wb").write(b"compiler")
    os.makedirs("ProjectSettings")
    open("ProjectSettings/ProjectVersion.txt", "w").write("m_EditorVersion: 6000.3.0f1\n")
    os.makedirs("Library/Bee/artifacts/x.dag")
    open("Library/Bee/artifacts/x.dag/Game.rsp", "w").write("-target:library")
    real_editor_path = prune.platform.editor_path
    state = {key: getattr(prune, key) for key in ("REPO", "UNITY", "UNITY_EXE", "UNITY_DLL", "CSC", "DAG", "TMP", "BASE", "DOTNET")}
    try:
        for executable in ("Unity", "Unity.exe"):
            prune.platform.editor_path = lambda version, name=executable: f"{native}/{name}"
            prune.template_root.cache_clear()
            prune.setup(refresh=False)
            expect("native editor compiler discovery", prune.CSC.replace("\\", "/"), f"{native}/Data/Resources/Scripting/DotNetSdkRoslyn/csc.dll".replace("\\", "/"))
            expect("custom install references are recognized", bool(prune.UNITY_DLL.match(f'-r:"{prune.UNITY}/Managed/netstandard.dll"')), True)
    finally:
        prune.platform.editor_path = real_editor_path
        for key, value in state.items():
            setattr(prune, key, value)
        prune.template_root.cache_clear()

# kit-test loads this file as a module: every name it uses must still be here
import re
here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin")
for tool in ("kit-test",):
    used = sorted(set(re.findall(r"\bprune\.([A-Za-z_]\w*)", open(os.path.join(here, tool)).read())))
    expect(f"{tool} uses only names kit-asm has", [name for name in used if not hasattr(prune, name)], [])

if not fails:
    print("✓ kit-asm self-check")
sys.exit(fails)
