#!/usr/bin/env python3
"""Self-check for kit-test, no Unity or .NET needed: the critical-path order, the routing."""
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import sys
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

sys.dont_write_bytecode = True
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "kit-test")
loader = importlib.machinery.SourceFileLoader("kit_test", path)
graph = importlib.util.module_from_spec(importlib.util.spec_from_loader("kit_test", loader))
loader.exec_module(graph)

fails = 0


def expect(what, got, want):
    global fails
    if got != want:
        print(f"✗ {what}: got {got!r}, want {want!r}")
        fails = 1


def fake_unity(xml, code=0, output=b""):
    """A real native child that writes UTF results and exits like kit-unity."""
    return ("#!/usr/bin/env python3\nimport os, sys\nfrom pathlib import Path\n"
            + f"sys.stdout.buffer.write({output!r})\nsys.stdout.flush()\n"
            + f"(Path(os.environ['UT_RUN_DIR']) / 'results-EditMode.xml').write_text({xml!r}, encoding='utf-8')\n"
            + f"sys.exit({code})\n")


with tempfile.TemporaryDirectory() as root:
    from pathlib import Path
    root = Path(root)
    nunit = root / "nunit.framework.dll"
    nunit.write_bytes(b"v1")
    dag = root / "dag"
    dag.mkdir()
    (dag / "Tests.rsp").write_text(f'-r:"{nunit}"\n')
    cecil = root / "editor/Resources/Scripting/il2cpp/build/deploy/Mono.Cecil.dll"
    cecil.parent.mkdir(parents=True)
    cecil.write_bytes(b"v1")
    editor_dll = root / "UnityEngine.dll"
    editor_dll.write_bytes(b"editor")
    with patch.object(graph, "CACHE", str(root / "cache")), patch.object(graph.prune, "DAG", str(dag)), \
         patch.object(graph.prune, "BASE", str(root)), patch.object(graph.prune, "UNITY", str(root / "editor")), \
         patch.object(graph.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout="", stderr="")):
        first_host, first_stub = graph.host("Tests"), graph.stubs([str(editor_dll)])[str(editor_dll)]
        nunit.write_bytes(b"version 2")
        cecil.write_bytes(b"version 2")
        expect("host and stubber caches track dependency content", (graph.host("Tests") != first_host,
               graph.stubs([str(editor_dll)])[str(editor_dll)] != first_stub), (True, True))
        before, stat = graph.digest_of(str(editor_dll)), editor_dll.stat()
        editor_dll.write_bytes(b"EDITOR")
        os.utime(editor_dll, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        expect("digest tracks same-size same-mtime replacement", graph.digest_of(str(editor_dll)) != before, True)


# Core (1s) ← Big (10s) ← test Slow (1s); Core ← Small (1s) ← test Quick (1s); Side (1s) ← test Side (5s)
deps = {"Core": [], "Big": ["Core"], "Small": ["Core"], "Side": []}
cost = {"Core": 1, "Big": 10, "Small": 1, "Side": 1, "test Slow": 1, "test Quick": 1, "test Side": 5}
order = graph.priorities(deps, cost, {"test Slow": {"Big", "Core"}, "test Quick": {"Small", "Core"}, "test Side": {"Side"}})
expect("a node goes by the longest work after it: Core feeds the long Big chain", order["Core"], -12)
expect("each node by its own longest tail", (order["Big"], order["Small"], order["Side"]), (-11, -2, -6))
expect("a batch runs as soon as it is ready", order["test Quick"], float("-inf"))

F = "N.Fx"
unity = ["N.Fx.One(1.5f)", "N.Fx.One(2.5f)", "N.Fx.Two"]
expect("same and green: methods and case counts match though floats are written otherwise",
       graph.same_and_green(unity, F, ["N.Fx.One(1.5)", "N.Fx.One(2.5)", "N.Fx.Two"], dict.fromkeys(["N.Fx.One(1.5)", "N.Fx.One(2.5)", "N.Fx.Two"], "Passed")), True)
expect("a TestCaseSource that throws on .NET gives one case: not the same",
       graph.same_and_green(unity, F, ["N.Fx.One", "N.Fx.Two"], {"N.Fx.One": "Failed", "N.Fx.Two": "Passed"}), False)
expect("one case failed: not green", graph.same_and_green(unity, F, unity, {"N.Fx.One(1.5f)": "Passed", "N.Fx.One(2.5f)": "Failed", "N.Fx.Two": "Passed"}), False)
expect("provisional: only an added method with every case green qualifies",
       (graph.provisional_methods("N.Fx", ["N.Fx.One", "N.Fx.Two", "N.Fx.New(1)", "N.Fx.New(2)"],
                                  {"N.Fx": {"tests": ["N.Fx.One", "N.Fx.Two"]}},
                                  {"N.Fx.One": "Passed", "N.Fx.Two": "Passed", "N.Fx.New(1)": "Passed", "N.Fx.New(2)": "Failed"}),
        graph.provisional_methods("N.Fx", ["N.Fx.One", "N.Fx.Two", "N.Fx.New"],
                                  {"N.Fx": {"tests": ["N.Fx.One", "N.Fx.Two"]}},
                                  {"N.Fx.One": "Passed", "N.Fx.Two": "Passed", "N.Fx.New": "Passed"}),
        graph.provisional_methods("N.Fx", ["N.Fx.One", "N.Fx.Two", "N.Fx.New"],
                                  {"N.Fx": {"tests": ["N.Fx.One", "N.Fx.Two"]}},
                                  {"N.Fx.One": "Failed", "N.Fx.Two": "Passed", "N.Fx.New": "Passed"})),
       (set(), {"N.Fx.New"}, set()))

state = {"catalog": {"N.Fx": {"asm": "A", "tests": unity}, "N.Gy": {"asm": "A", "tests": ["N.Gy.T"]},
                     "N.Hz": {"asm": "B", "tests": ["N.Hz.T"]}, "Pkg.Stub": {"asm": "Pkg", "tests": ["Pkg.Stub.T"]}},
         "fixtures": {"N.Fx": 2, "N.Gy": 1, "N.Hz": 3}, "assemblies": {"B": "crashed-at"}}
expect("route: two clean greens go to .NET; one green, a crashed assembly and a package not built here go to Unity",
       graph.route(["A", "B"], state, None, True, {"A": "a", "B": "crashed-at"}), ({"N.Gy.T", "N.Hz.T", "Pkg.Stub.T"}, {"N.Fx"}))
expect("route: the crash mark holds only while the code is the same", graph.route(["B"], state, None, False, {"B": "changed"}), (set(), {"N.Hz"}))
expect("route: no catalog for --all, Unity runs everything", graph.route(["A"], {"catalog": {}, "fixtures": {}, "assemblies": {}}, None, True, {}), (None, set()))

state = {"catalog": {"N.Fx": {"asm": "A", "tests": unity}}, "fixtures": {"N.Fx": 1}, "assemblies": {}}
green = (list(zip(unity, [F] * 3)), dict.fromkeys(unity, "Passed"), {}, "")
graph.learn(state, {"A": [green]}, {"A": "a"}, [{"N.Kx.T": ("Passed", "A", "N.Kx", 1.5)}], False)
expect("learn: a clean green run adds to the streak; Unity's run adds its fixture and its time to the catalog",
       (state["fixtures"]["N.Fx"], state["catalog"]["N.Kx"]["tests"], state["catalog"]["N.Kx"]["sec"]), (2, ["N.Kx.T"], 1.5))
graph.learn(state, {"A": [green[:3] + ("crashed ×1: …",)]}, {"A": "a"}, [], False)
expect("learn: a crash resets the streak and marks the assembly", (state["fixtures"]["N.Fx"], state["assemblies"]["A"]), (0, "a"))

state = {"catalog": {"N.Lx": {"asm": "A", "tests": ["N.Lx.Ok", "N.Lx.Odd(a\nb)"]}}, "fixtures": {}, "assemblies": {}}
graph.learn(state, {}, {}, [{"N.Lx.Ok": ("Passed", "A", "N.Lx", 1.0)}], False, {"N.Lx.Odd(a\nb)"})
expect("learn: a name sent and not run marks the fixture by regex, so the loss cannot hide",
       (state["catalog"]["N.Lx"]["tests"], state["catalog"]["N.Lx"].get("regex")), (["N.Lx.Ok"], True))

catalog = {"Big": {"tests": ["Big.A", "Big.B"], "sec": 10}, "Mid": {"tests": ["Mid.A"], "sec": 6},
           "Low": {"tests": ["Low.A"], "sec": 5}, "Nl": {"tests": ["Nl.A(x\ny)"], "sec": 1}}
groups = [group for slot in graph.split(["Big.A", "Big.B", "Mid.A", "Low.A"], catalog, 2) for group in slot]
expect("split: whole fixtures, the longest first into the lightest group", [[f for f, _ in fixtures] for fixtures, _ in groups], [["Big"], ["Mid", "Low"]])
groups = [group for slot in graph.split(["Big.A", "Big.B", "Mid.A", "Nl.A(x\ny)"], catalog, 3) for group in slot]
expect("split: a name that cannot go in a names file puts its fixture, alone, in one more group, by regex",
       [([f for f, _ in fixtures], by_regex) for fixtures, by_regex in groups], [(["Nl"], True), (["Big"], False), (["Mid"], False)])
catalog["Mid"]["regex"] = True
expect("split: a fixture marked by regex goes there too", [by_regex for slot in graph.split(["Big.A", "Mid.A"], catalog, 2) for _, by_regex in slot], [True, False])
whole_catalog = {"Odd": {"asm": "A", "tests": ["A.Odd.T"], "sec": 1},
                 "Rest": {"asm": "A", "tests": ["A.Rest.T"], "sec": 100}}
expect("first wave: prefix one unlistable fixture when that and .NET rest is cheaper",
       graph.first_wave_whole({"A"}, {"Odd"}, {"Odd": "A", "Rest": "A"}, whole_catalog), {})
whole_catalog["Rest"]["sec"] = 8
expect("first wave: a regex costs Unity its fixed 15 s over the assembly whole, so 8 s of other fixtures run whole",
       graph.first_wave_whole({"A"}, {"Odd"}, {"Odd": "A", "Rest": "A"}, whole_catalog), {"A": 9})
whole_catalog["Rest"]["sec"] = 100
expect("first wave: a fixture of a new or enumerated kind is weighed as well, not sent whole whatever it costs; force sends it",
       (graph.first_wave_whole({"A"}, {"Odd"}, {"Odd": "A", "Rest": "A"}, whole_catalog), graph.first_wave_whole({"A"}, {"Odd"}, {"Odd": "A", "Rest": "A"}, whole_catalog, {"Odd"})),
       ({}, {"A": 101}))
whole_catalog["Rest"]["sec"] = 1
expect("first wave: whole assembly when its Unity run is cheaper than prefix plus .NET",
       graph.first_wave_whole({"A"}, {"Odd"}, {"Odd": "A", "Rest": "A"}, whole_catalog), {"A": 2})
pair = {"Odd": {"asm": "A", "tests": ["A.Odd.T"], "sec": 1}, "RestA": {"asm": "A", "tests": ["A.RestA.T"], "sec": 1},
        "Few": {"asm": "B", "tests": ["B.Few.T"], "sec": 1}, "RestB": {"asm": "B", "tests": ["B.RestB.T"], "sec": 40}}
expect("first wave: a prefix run left beside a whole one costs a Unity launch, so its assembly goes whole when that is no dearer",
       graph.first_wave_whole({"A", "B"}, {"Odd", "Few"}, {"Odd": "A", "RestA": "A", "Few": "B", "RestB": "B"}, pair), {"A": 2, "B": 41})
pair["RestB"]["sec"] = 400
expect("first wave: an assembly much dearer whole than the launch stays by prefix",
       graph.first_wave_whole({"A", "B"}, {"Odd", "Few"}, {"Odd": "A", "RestA": "A", "Few": "B", "RestB": "B"}, pair), {"A": 2})
expect("first wave: a prefix fixture of an assembly that cannot go whole keeps the prefix run, and the others their choice",
       graph.first_wave_whole({"A"}, {"Odd", "Few"}, {"Odd": "A", "RestA": "A", "Few": "B", "RestB": "B"}, {**pair, "RestB": {"asm": "B", "tests": ["B.RestB.T"], "sec": 40}}), {"A": 2})
del catalog["Mid"]["regex"]
expect("a regex group picks its fixtures (a class, then a dot or an instance's arguments), no comma",
       graph.unity_group_args([("N.Fx", []), ("N.P(1,2)", [])], True, "x"), [r"^(?:N\.(?:Fx|P\(1.2\)))[.(]"])
fixtures = [("N.Dot.Foo", []), ("N.Dot.Foo.Child", []), ("N.Dot.Parent(1,2)", [])]
old_filter = r"^(?:" + "|".join(graph.exact(fixture) for fixture, _ in fixtures) + r")[.(]"
new_filter = graph.fixture_filter(fixtures)
candidates = [fixture + suffix for fixture, _ in fixtures for suffix in (".Test", "(1,2)")] + [
    "N.XDot.Foo.Test", "N.Dot.FooChild.Test", "N.Dot.Parent(1.2).Test", "N.Dot.Parent(1,2)Extra"]
expect("factored regex selects the same tricky fixture names, with exact dots, parens and fixture prefixes",
       [name for name in candidates if re.search(old_filter, name)] == [name for name in candidates if re.search(new_filter, name)], True)
expect("regex_cost: 15 s and 0.06 s a pattern character over the same assembly whole (29 s whole, 48 s at 75 and 126 characters, 74 s at 518)",
       [round(graph.regex_cost(["N.Fx"]), 1), round(graph.REGEX_BASE + graph.REGEX_SEC * 518), graph.regex_cost([])], [round(15 + 0.06 * len(graph.fixture_filter([("N.Fx", [])])), 1), 46, 0])
expect("split: no more groups than fixtures", len(graph.split(["Big.A"], catalog, 3)), 1)

import contextlib, glob, tempfile
scratch = tempfile.TemporaryDirectory()
graph.OUT = scratch.name  # what a run writes (last-failed.txt) goes here, not into the checkout the check runs in
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    for path, text in {"a/A.asmdef": "{}", "a/A.cs": "class A { }", "a/csc.rsp": "-nullable", "t/T.asmdef": "{}", "t/T.cs": "class T { }",
                       "m/M.asmdef": "{}", "m/M.cs": "class M { string F() => System.IO.File.ReadAllText(\"x\"); }"}.items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write(text)
    graph.prune.OURS.clear(); graph.prune.DEPS.clear()
    graph.prune.OURS.update({"A": "a", "T": "t", "M": "m"})
    graph.prune.DEPS.update({"A": set(), "T": {"A"}, "M": {"A"}})
    info = {"A": {"dir": "a"}, "T": {"dir": "t"}, "M": {"dir": "m"}}
    shas = {"a/A.cs": "1", "a/csc.rsp": "2", "t/T.cs": "3", "m/M.cs": "4", "Docs/schema.json": "5", "Packages/manifest.json": "6"}
    orig_rsp = graph.prune.rsp_lines
    graph.prune.rsp_lines = lambda name: (["-target:library"], [])
    base = graph.cache_keys(["T", "M"], info, shas)
    changed = lambda **edit: graph.cache_keys(["T", "M"], info, shas | edit)
    expect("cache key: a .cs file in the chain changes it", changed(**{"a/A.cs": "9"})["T"] != base["T"], True)
    expect("cache key: a csc.rsp of a dependency changes it", changed(**{"a/csc.rsp": "9"})["T"] != base["T"], True)
    expect("cache key: Packages/ changes it", changed(**{"Packages/manifest.json": "9"})["T"] != base["T"], True)
    expect("other assemblies keep cache keys when project ignores change", changed(**{".kit-test-ignore": "9"}), base)
    docs = changed(**{"Docs/schema.json": "9"})
    expect("cache key: a file outside the chain changes it only where the chain reads files", (docs["T"] != base["T"], docs["M"] != base["M"]), (False, True))
    hook = changed(**{"Assets/Editor/Hook.cs": "9"})
    expect("cache key: an editor script outside every assembly (its hooks run beside each test) changes them all",
           (hook["T"] != base["T"], hook["M"] != base["M"]), (True, True))
    graph.prune.BASE = root
    open("generator.txt", "w").write("one")
    graph.prune.rsp_lines = lambda name: (['-additionalfile:"generator.txt"'] if name == "A" else [], [])
    generated = changed()["T"]
    open("generator.txt", "w").write("two")
    expect("a changed additional file invalidates dependents' verdicts", changed()["T"] != generated, True)
    os.remove("generator.txt")
    expect("an unresolved compiler input prevents verdict reuse", changed(), {})
    graph.prune.rsp_lines = lambda name: (["@nested.rsp"], [])
    expect("opaque compiler flags disable verdict reuse", changed(), {})
    package_dag, foreign_defs = graph.prune.DAG, graph.prune.foreign_asmdefs
    graph.prune.DAG, graph.prune.foreign_asmdefs = root, lambda: [(None, "Foreign", "a")]
    open("generator.txt", "w").write("one")
    open("Foreign.rsp", "w").write('-additionalfile:"generator.txt"')
    foreign_keys = lambda: graph.cache_keys([], info, {}, ["Foreign"])
    before = foreign_keys()["Foreign"]
    open("generator.txt", "w").write("two")
    expect("foreign assembly cache includes generator inputs", foreign_keys()["Foreign"] != before, True)
    open("Foreign.rsp2", "w").write("@opaque.rsp")
    expect("an opaque secondary response file prevents verdict reuse", foreign_keys(), {})
    graph.prune.DAG, graph.prune.foreign_asmdefs = package_dag, foreign_defs
    graph.prune.rsp_lines = orig_rsp
    graph.prune.BASE = None

state = {"catalog": {"N.Hx": {"asm": "A", "tests": ["N.Hx.T(a|1)"]}, "N.Ok": {"asm": "A", "tests": ["N.Ok.T"]}}, "fixtures": {}, "assemblies": {}}
graph.learn(state, {}, {}, [{"N.Hx.T(a|2)": ("Passed", "A", "N.Hx", 1.0), "N.Ok.T": ("Passed", "A", "N.Ok", 1.0)}], False, {"N.Hx.T(a|1)"})
expect("learn: a name that did not come back marks its fixture by regex; the catalog takes what came",
       (state["catalog"]["N.Hx"].get("regex"), state["catalog"]["N.Hx"]["tests"], state["catalog"]["N.Ok"].get("regex")), (True, ["N.Hx.T(a|2)"], None))
for _ in range(2):
    graph.learn(state, {}, {}, [{"N.Hx.T(a|2)": ("Passed", "A", "N.Hx", 1.0)}], False, (), {"N.Hx"})
expect("learn: two regex runs with the same names lift the mark", state["catalog"]["N.Hx"].get("regex"), None)
catalog = {"N.Hx": {"asm": "A", "tests": ["N.Hx.T(a|2)"]}, "N.Ok": {"asm": "A", "tests": ["N.Ok.T", "N.Ok.U"]}}
_, final, lost = graph.account(set(), catalog, {"N.Hx.T(a|3)": ("Passed", "A", "N.Hx", 1.0), "N.Ok.T": ("Passed", "A", "N.Ok", 1.0)}, {},
                               {"N.Hx.T(a|2)", "N.Ok.T", "N.Ok.U"}, {"N.Hx": ["N.Hx.T(a|2)"], "N.Gone": ["N.Gone.T"]})
expect("account: a prefix fixture that came back is not lost under its old names; a listed name that did not is, and a prefix fixture with nothing back",
       lost, ["N.Gone.T", "N.Ok.U"])
expect("verdicts: red ones too, by assembly",
       graph.verdicts_of(["A"], {"N.Ok.T": ("Passed", "Unity"), "N.Ok.U": ("Failed", "Unity")}, [], catalog, {"A": [([], {}, {}, "")]}, {}),
       {"A": ["N.Ok.U"]})

expect("verdicts: a test assembly with no test is green, a foreign one counts by its Unity results",
       graph.verdicts_of(["E"], {"Pkg.Stub.T": ("Passed", "Unity")}, [], {"Pkg.Stub": {"asm": "Pkg", "tests": ["Pkg.Stub.T"]}},
                         {"E": [([], {}, {}, "")]}, {}, ["Pkg"]), {"E": [], "Pkg": []})

# New tests under .NET's eyes go to Unity by prefix: a new fixture, a method the catalog lacks or still
# lists, more cases; fewer cases (a TestCaseSource that throws on .NET) and other float names are no change.
catalog = {"N.A": {"tests": ["N.A.M(1.5f)", "N.A.M(2.5f)", "N.A.K"]}}
net = lambda *tests: {"N.A": list(tests)}
expect("changed: same methods and counts, floats written otherwise", graph.changed_fixtures(net("N.A.M(1.5)", "N.A.M(2.5)", "N.A.K"), catalog), set())
expect("changed: a new method in a fixture Unity runs", graph.changed_fixtures(net("N.A.M(1.5)", "N.A.M(2.5)", "N.A.K", "N.A.New"), catalog), {"N.A"})
expect("changed: a new case", graph.changed_fixtures(net("N.A.M(1)", "N.A.M(2)", "N.A.M(3)", "N.A.K"), catalog), {"N.A"})
expect("changed: a method gone", graph.changed_fixtures(net("N.A.M(1)", "N.A.M(2)"), catalog), {"N.A"})
expect("changed: a TestCaseSource that throws on .NET is not a change", graph.changed_fixtures(net("N.A.M", "N.A.K"), catalog), set())
expect("changed: a fixture new to the catalog", graph.changed_fixtures({"N.B": ["N.B.T"]}, catalog), {"N.B"})
groups = [group for slot in graph.split([], {}, 3, {"N.B": ["N.B.T"]}) for group in slot]
expect("split: a fixture new to the catalog goes by prefix, though its names are unknown there", groups, [([("N.B", ["N.B.T"])], True)])
state = {"catalog": {"N.A": {"asm": "A", "tests": ["N.A.K"]}}, "fixtures": {}, "assemblies": {}}
graph.learn(state, {}, {}, [{"N.A.K": ("Passed", "A", "N.A", 1.0), "N.A.New": ("Passed", "A", "N.A", 1.0)}], False, (), {"N.A"})
expect("learn: a fixture run by prefix for its new tests takes them, and is not marked unstable",
       (state["catalog"]["N.A"]["tests"], state["catalog"]["N.A"].get("regex")), (["N.A.K", "N.A.New"], None))

expect("changed: a method only .NET has, one case NUnit could not build (a TestCaseSource that cannot load there), is no change",
       graph.changed_fixtures(net("N.A.M(1.5)", "N.A.M(2.5)", "N.A.K", "N.A.Src"), catalog, outcome={"N.A.Src": "NotRunnable"}), set())
expect("changed: a new runnable test that fails on .NET is a change: it goes to Unity",
       graph.changed_fixtures(net("N.A.M(1.5)", "N.A.M(2.5)", "N.A.K", "N.A.New"), catalog, outcome={"N.A.New": "Failed"}), {"N.A"})
expect("changed: cases that share a name count each, on both sides",
       graph.changed_fixtures({"N.D": ["N.D.M(x)", "N.D.M(x)", "N.D.M(x)"]}, {"N.D": {"tests": ["N.D.M(x)"], "copies": {"N.D.M(x)": 3}}}), set())
expect("changed: under a name pattern, only the catalog's matching part is compared",
       graph.changed_fixtures(net("N.A.K"), catalog, pattern=r"\.K$"), set())
expect("changed: a fixture the first run took by prefix is not sent again", graph.changed_fixtures({"N.B": ["N.B.T"]}, catalog, skip={"N.B"}), set())
expect("method: past a parametrized fixture's instance arguments",
       [graph.method_of("N.P(Axis).When(1)", "N.P"), graph.method_of("N.P.When", "N.P"), graph.method_of("N.Q(\"a(b)\").T", "N.Q")], ["When", "When", "T"])
expect("by regex: cases that share a name", graph.by_regex("N.D", {"N.D": {"copies": {"N.D.M(x)": 2}}}), True)
import xml.etree.ElementTree as ET
with tempfile.TemporaryDirectory() as root:
    open(f"{root}/r.xml", "w").write('<test-run><test-suite type="Assembly" name="/x/A.dll"><test-suite type="TestFixture" fullname="N.D">'
        '<test-case fullname="N.D.M(x)" classname="N.D" result="Passed" duration="1"/><test-case fullname="N.D.M(x)" classname="N.D" result="Failed" duration="2"/>'
        '</test-suite></test-suite></test-run>')
    expect("unity xml: cases that share a name — one record, the worst result, the time summed, the count",
           graph.unity_xml(f"{root}/r.xml"), {"N.D.M(x)": ("Failed", "A", "N.D", 3.0, 2)})

    xml = ('<test-run>' + ''.join(f'<test-suite type="Assembly" name="{name}.dll">'
           f'<test-case fullname="N.D.T" result="{outcome}"/></test-suite>'
           for name, outcome in [('A', 'Failed'), ('B', 'Passed')]) + '</test-run>')
    open(f"{root}/duplicates.xml", "w").write(xml)
    try:
        graph.unity_xml(f"{root}/duplicates.xml")
    except graph.AmbiguousCase as error:
        assert "N.D.T" in str(error) and "A and B" in str(error)
    else:
        raise AssertionError("duplicate case in a second Unity assembly accepted")

    # a fixture that failed after its tests passed (its OneTimeTearDown threw: site TearDown) fails them; a fixture failed
    # for its tests' sake (site Child) adds nothing to them
    open(f"{root}/t.xml", "w").write('<test-run><test-suite type="Assembly" name="/x/A.dll">'
        '<test-suite type="TestFixture" fullname="N.Td" result="Failed" site="TearDown"><test-case fullname="N.Td.T" result="Passed" duration="1"/></test-suite>'
        '<test-suite type="TestFixture" fullname="N.Ch" result="Failed" site="Child"><test-case fullname="N.Ch.T" result="Failed" duration="1"/>'
        '<test-case fullname="N.Ch.U" result="Passed" duration="1"/></test-suite></test-suite></test-run>')
    expect("unity xml: a fixture's own failure after its tests (TearDown) fails them; one for a child's sake changes none",
           {name: record[0] for name, record in graph.unity_xml(f"{root}/t.xml").items()}, {"N.Td.T": "Failed", "N.Ch.T": "Failed", "N.Ch.U": "Passed"})
    # any site of its own (none given: Test) fails them too; a fixture that failed with no test-case under it (one Unity
    # could not build) is a failure by its name, its fixture's
    open(f"{root}/c.xml", "w").write('<test-run><test-suite type="Assembly" name="/x/A.dll">'
        '<test-suite type="TestFixture" fullname="N.No" result="Failed"><test-case fullname="N.No.T" result="Passed" duration="1"/></test-suite>'
        '<test-suite type="TestFixture" fullname="N.Em" result="Failed" site="SetUp"></test-suite></test-suite></test-run>')
    expect("unity xml: a suite's own failure at any site but Child fails its tests; an empty failed suite fails by its name",
           {name: record[:3] for name, record in graph.unity_xml(f"{root}/c.xml").items()},
           {"N.No.T": ("Failed", "A", "N.No"), "N.Em": ("Failed", "A", "N.Em")})

expect("fixture: the full name up to the method, an instance's arguments cut, an inherited test keyed where it runs",
       [graph.fixture_of("N.P(Axis).When(1)", "When"), graph.fixture_of("N.JsonRpcClientTests.Sends", "Sends"),
        graph.fixture_of("N.Q(\"a.b\").T(\".T\")", "T"), graph.fixture_of("N.F.M", "M")], ["N.P", "N.JsonRpcClientTests", "N.Q", "N.F"])
state = {"catalog": {"N.A": {"asm": "A", "tests": ["N.A.K"]}}, "fixtures": {}, "assemblies": {}, "net_lists": {}}
run = ([("N.A.K", "N.A"), ("N.A.New", "N.A")], {"N.A.K": "Passed", "N.A.New": "Passed"}, {}, "")
graph.learn(state, {"A": [run]}, {"A": "a"}, [], False, lists=False)
expect("learn: --net keeps no .NET list (Unity has not seen the new method)", state["net_lists"], {})
graph.learn(state, {"A": [run]}, {"A": "a"}, [], False)
expect("learn: nor does a run whose .NET list Unity has not backed", state["net_lists"], {})
graph.learn(state, {"A": [run]}, {"A": "a"}, [{"N.A.K": ("Passed", "A", "N.A", 1.0)}], False)
expect("learn: nor one where Unity ran the fixture by its old names only", state["net_lists"], {})
graph.learn(state, {"A": [run]}, {"A": "a"}, [{"N.A.K": ("Passed", "A", "N.A", 1.0), "N.A.New": ("Passed", "A", "N.A", 1.0)}], False, whole={"N.A"})
expect("learn: a .NET list is kept once Unity ran the fixture whole", state["net_lists"], {"N.A": {"K": 1, "New": 1}})
_, _, lost = graph.account(set(), {"N.F": {"tests": ["N.F.Old"]}}, {"N.F.Old": ("Passed", "A", "N.F", 1.0)}, {}, {"N.F.Old"}, {"N.F": ["N.F.Old", "N.F.New"]}, set())
expect("account: a fixture sent by prefix that came back only from the run by names is lost — the names that have no result",
       lost, ["N.F.New"])
expect("fixture: a name SetName made, not starting with its method, takes the parent fixture from the tree",
       graph.fixture_of("N.ToolDtosTest.WhenDeserializeGripper_AROS.small.gripper_Then", "WhenDeserializePresets_Then", "N.ToolDtosTest"), "N.ToolDtosTest")

# Cases that share a name count each on both sides: two runs in a row with no change give no new fixture.
state = {"catalog": {"N.D": {"asm": "A", "tests": ["N.D.M(x)"], "copies": {"N.D.M(x)": 3}}}, "fixtures": {}, "assemblies": {}, "net_lists": {}}
listing = [("N.D.M(x)", "N.D")] * 3
run = (listing, {"N.D.M(x)": "Passed"}, {}, "")
for _ in range(2):
    graph.learn(state, {"A": [run]}, {"A": "a"}, [], False)
    net_fixtures = {}
    for test, fixture in listing:
        net_fixtures.setdefault(fixture, []).append(test)
    why = {}
    changed = graph.changed_fixtures(net_fixtures, state["catalog"], state["net_lists"], {"N.D.M(x)": "Passed"}, why=why)
expect("changed: cases sharing a name, two runs in a row with no change: nothing new", (changed, state["net_lists"]), (set(), {"N.D": {"M": 3}}))
why = {}
graph.changed_fixtures({"N.D": ["N.D.M(x)"] * 4}, state["catalog"], state["net_lists"], why=why)
expect("changed: the reason is told", why, {"N.D": "not its last .NET list: M 3→4"})

# A failure is retried once: passing then it is flaky, failing again confirmed, not found again unconfirmed.
real = graph.unity_side_by_side
graph.unity_side_by_side = lambda tests, catalog, label, prefixes=None: ([0], {"N.T.Flaky": ("Passed", "A", "N.T", 1.0, 1), "N.T.Real": ("Failed", "A", "N.T", 1.0, 1)}, set())
graph.say = lambda line: None
expect("retry: flaky, confirmed and unconfirmed apart",
       graph.retry_failures({"N.T.Flaky": ("Failed", "Unity"), "N.T.Real": ("Failed", "Unity"), "N.T.Gone": ("Failed", "Unity"), "N.T.Ok": ("Passed", ".NET")}, {})[1:],
       ({"N.T.Flaky"}, {"N.T.Gone"}))
expect("retry: nothing failed, no Unity run", graph.retry_failures({"N.T.Ok": ("Passed", ".NET")}, {}), ([], set(), set()))
graph.unity_side_by_side = lambda *_: ([0], {"N.T.Flaky": ("Skipped", "A", "N.T", 0, 1)}, set())
expect("a skipped retry keeps the original failure unconfirmed",
       graph.retry_failures({"N.T.Flaky": ("Failed", "Unity")}, {})[1:], (set(), {"N.T.Flaky"}))
# a retry by prefix ran the neighbor too: Bad passed, Ok failed — both flaky, Ok not lost as green
graph.unity_side_by_side = lambda tests, catalog, label, prefixes=None: ([2], {"N.F.Bad": ("Passed", "A", "N.F", 1.0, 1), "N.F.Ok": ("Failed", "A", "N.F", 1.0, 1)}, set())
expect("retry: a neighbor that passed and fails when run again is flaky too",
       graph.retry_failures({"N.F.Bad": ("Failed", "Unity"), "N.F.Ok": ("Passed", "Unity")}, {})[1:], ({"N.F.Bad", "N.F.Ok"}, set()))
graph.unity_side_by_side = real

heavy = {f"N.R{i}": {"tests": [f"N.R{i}.T"], "sec": 10, "regex": True} for i in range(4)} | {"N.L": {"tests": ["N.L.T"], "sec": 10}}
groups = [group for slot in graph.split([f"N.R{i}.T" for i in range(4)] + ["N.L.T"], heavy, 3) for group in slot]
expect("split: regex groups by their share of the time, names on the rest", sorted((len(fixtures), regex) for fixtures, regex in groups), [(1, False), (2, True), (2, True)])
many = {f"N.R{i}": {"tests": [f"N.R{i}.T"], "sec": 0.1, "regex": True} for i in range(60)}
expect("split: no regex group longer than 25 fixtures", max(len(f) for slot in graph.split([f"N.R{i}.T" for i in range(60)], many, 3) for f, _ in slot), 20)

# Two mirrors, a light regex group and a long list: the regex mirror takes part of the list after it.
balance = {"N.Rx": {"tests": ["N.Rx.T"], "sec": 100, "regex": True}} | {f"N.L{i}": {"tests": [f"N.L{i}.T"], "sec": 100} for i in range(8)}
slots = graph.split(["N.Rx.T"] + [f"N.L{i}.T" for i in range(8)], balance, 2)
loads = [sum(balance[f]["sec"] for fixtures, _ in slot for f, _ in fixtures) + graph.STARTUP * (len(slot) - 1) for slot in slots]
expect("split: a light regex mirror takes some names too, the two mirrors about even", (len(slots[0]), max(loads) - min(loads) <= 100), (2, True))
with tempfile.TemporaryDirectory() as root, patch.object(graph.prune, "MIRROR"):
    for name in ("m", "m-2", "m-3"):
        os.makedirs(f"{root}/{name}/ProjectSettings")
    for name in ("m-4", "m-5", "m-6"):
        os.makedirs(f"{root}/{name}/ProjectSettings")
    graph.prune.MIRROR = f"{root}/m"
    os.environ["UT_MAX_EDITORS"] = "3"
    sizes = []
    for level, cap in ((1, "3"), (2, "3"), (4, "3"), (1, "2")):
        graph.pressure = lambda level=level: (level, 50)
        if cap:
            os.environ["GT_MIRRORS"] = cap
        graph.pool_size.cache_clear()
        sizes.append(graph.pool_size())
        os.environ.pop("GT_MIRRORS", None)
    expect("mirrors: GT_MIRRORS=3 takes the whole pool; a warning keeps it; critical pressure leaves one; 2 caps", sizes, [3, 3, 1, 2])
    os.environ.pop("UT_MAX_EDITORS")
    graph.pressure = lambda: (1, 50)
    graph.pool_size.cache_clear()
    expect("mirrors: two by default, a mirror left for other agents", graph.pool_size(), 2)
    pool_preference = Path(graph.prune.MIRROR) / graph.platform.POOL_MAX_EDITORS
    pool_preference.parent.mkdir(exist_ok=True)
    pool_preference.write_text("3\n")
    graph.pool_size.cache_clear()
    expect("the project's preferred cap is used by the full planner", graph.pool_size(), 3)
    full_catalog = {name: {"asm": name, "tests": [name + ".Check"], "sec": 150} for name in ("One", "Two", "Three")}
    expect("the full all-Unity plan uses three shards with the saved cap",
           len(graph.whole_slots(list(full_catalog), full_catalog, True, {})[1]), 3)
    with patch.dict(os.environ, {"UT_MAX_EDITORS": "1"}):
        graph.pool_size.cache_clear()
        expect("the environment overrides the project cap in the full planner", graph.pool_size(), 1)
    expect("another pool uses its own default", graph.platform.max_editors(f"{root}/separate"), 2)
    with tempfile.TemporaryDirectory(dir=root) as other:
        occupied = Path(other) / 'Logs' / '.run.lock'
        occupied.mkdir(parents=True)
        primary = Path(graph.prune.MIRROR)
        (primary / 'Logs' / '.kit-unity-mirror').touch()
        sibling = primary.with_name(primary.name + '-2')
        member = sibling / graph.platform.POOL_MEMBER
        member.parent.mkdir(exist_ok=True)
        pool_preference.write_text("1\n")
        with patch.dict(os.environ, {"UT_MIRROR": str(sibling)}):
            expect("an independent numbered mirror does not borrow its neighbor's preference", graph.free_mirrors(), (1, 1))
            member.touch()
            expect("a pinned pool member counts other projects against its primary's cap", graph.free_mirrors(), (0, 1))
        member.unlink()
    pool_preference.write_bytes(b"2" * 4096)
    try:
        graph.platform.max_editors(graph.prune.MIRROR)
        raise AssertionError("oversized pool preference was accepted")
    except ValueError:
        pass
    pool_preference.unlink()
    if hasattr(os, "mkfifo"):
        os.mkfifo(pool_preference)
        try:
            graph.platform.max_editors(graph.prune.MIRROR)
            raise AssertionError("nonregular pool preference was accepted")
        except ValueError:
            pass
        pool_preference.unlink()
    os.environ["UT_MAX_EDITORS"] = "6"
    graph.pool_size.cache_clear()
    expect("mirrors: six by default when the editor cap permits it", graph.pool_size(), 6)
    os.environ["UT_MAX_EDITORS"] = "2"
    graph.pool_size.cache_clear()
    os.environ["UT_MAX_EDITORS"] = "1"
    graph.pool_size.cache_clear()
    expect("mirrors: the machine-wide editor cap also limits the plan", graph.pool_size(), 1)
    os.environ.pop("UT_MAX_EDITORS")
    graph.pool_size.cache_clear()
    said, say, graph.say = [], graph.say, lambda line: said.append(line)
    graph.pressure = lambda: (2, 30)
    graph.pool_size.cache_clear()
    graph.pool_size()
    graph.say = say
    expect("mirrors: a pressure warning on the default two suggests one fewer, not the default", [line for line in said if "GT_MIRRORS=1 runs fewer" in line] != [], True)
    said.clear()
    with (patch.dict(graph.RUN, {"compact_plan": True}), patch.dict(os.environ, {"GT_MIRRORS": "2"}),
          patch.object(graph, "say", said.append), patch.object(graph, "free_mirrors", return_value=(1, 3))):
        graph.pool_size.cache_clear()
        expect("compact plan keeps the editor budget without printing pool notices", (graph.pool_size(), said), (2, []))
    os.makedirs(f"{root}/m-2/Logs/.run.lock")
    graph.pressure = lambda: (1, 50)
    graph.pool_size.cache_clear()
    expect("mirrors: one held by another run is left out", graph.pool_size(), 2)
    graph.pool_size.cache_clear()
    expect("mirrors: a held lock uses one machine-wide editor slot", graph.free_mirrors(), (1, 2))
    os.makedirs(f"{root}/another-project/Logs/.run.lock")
    expect("mirrors: another project can exhaust the machine-wide cap", graph.free_mirrors(), (0, 2))
    with patch.dict(os.environ, {"UT_MIRROR": graph.prune.MIRROR, "UT_MAX_EDITORS": "6"}):
        expect("mirrors: a pinned project can only run on its one mirror", graph.free_mirrors(), (1, 1))

_, outcome, message, _ = graph.read_results(["listed\tN.D.M(x)\tM\tRunnable\tN.D", "listed\tN.D.M(x)\tM\tRunnable\tN.D",
                                                "Failed\tN.D.M(x)\tboom", "Passed\tN.D.M(x)\t", "Passed\tN.D.K\t", "Skipped\tN.D.K\tignored"])
expect("results: cases that share a name keep the worst outcome — a later pass does not hide a failure",
       (outcome, message["N.D.M(x)"]), ({"N.D.M(x)": "Failed", "N.D.K": "Skipped"}, "boom"))

import contextlib, io, re
catalog = {"N.A": {"asm": "A", "tests": ["N.A.One", "N.A.Two"]}}
with contextlib.redirect_stdout(io.StringIO()) as out:
    codes = [graph.summary({}, [], catalog, {}, [], {"A": []}, pattern="Nope"),
             graph.summary({}, [], catalog, {}, [], {"A": []}, pattern="One"),
             graph.net_summary({}, {}, {}, {}, "Nope")]
expect("a name pattern that matches no test is exit 4, from the cache too; one that matches a cached test is not",
       (codes, "1 tests" in out.getvalue()), ([4, 0, 4], True))

broken = {"N.Tests": ["Assets/N/NewTests.cs(3,1): error CS0246: no Foo"]}
with contextlib.redirect_stdout(io.StringIO()):
    codes = [graph.summary({}, [], {}, broken, [], pattern="NewTests"), graph.net_summary({}, {}, {}, broken, "NewTests"),
             graph.summary({}, [], {}, {}, [], pattern="NewTests", crashed={"N.Tests"}), graph.summary({}, [], {}, {}, [], pattern="NewTests")]
expect("a new test that does not compile, or a host that died, is not 'no test matched': 2, 2, 2; a clean miss is 4", codes, [2, 2, 2, 4])
with contextlib.redirect_stdout(io.StringIO()):
    codes = [graph.summary({}, [], {}, {}, [3], pattern="NewTests"), graph.summary({}, [], {}, {}, [0], pattern="NewTests")]
expect("a broken Unity run is not a clean pattern miss", codes, [2, 4])

with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    os.makedirs("t")
    open("t/FooTests.cs", "w").write("namespace N.Deep\n{\n    public class FooTests\n    {\n        [Test]\n        public void Bar() { }\n    }\n}\n")
    info = {"T": {"dir": "t"}, "U": {"dir": "u"}}
    os.makedirs("u")
    picked = lambda pattern, catalog={}: graph.picked_by(re.compile(pattern), ["T", "U"], info, catalog)
    expect("pattern: Class.Method and a full name find their assembly (declared names), as a failure's name does",
           [picked(r"FooTests\.Bar"), picked(r"N\.Deep\.FooTests\.Bar"), picked("Nope")], [["T"], ["T"], []])
    expect("pattern: a name Unity ran (the catalog) finds its assembly, though the sources do not show it",
           picked(r"Odd\(1\)", {"N.Odd": {"asm": "U", "tests": ["N.Odd(1).T"]}}), ["U"])
    edit_mode_tests, graph.edit_mode_tests = graph.edit_mode_tests, lambda info: ["T", "U"]
    for catalog in ({}, {"N.Deep.FooTests": {"asm": "T", "tests": ["N.Deep.FooTests.Bar(1)"]}}):
        found = [graph.scope([name], info, catalog)[:2] for name in ("N.Deep.FooTests.Bar(1)", "FooTests.Bar(1)")]
        expect(f"pattern: a failure's name with its arguments finds its assembly and matches itself (catalog {bool(catalog)})",
               [(tests, bool(re.search(pattern, "N.Deep.FooTests.Bar(1)"))) for tests, pattern in found], [(["T"], True)] * 2)
    expect("pattern: commas part names, not a name's arguments",
           graph.scope(["N.Deep.FooTests.Bar(1, 2),Nope"], info, {})[1].count("|"), 3)
    expect("pattern: a regex stays a regex; one that does not compile is a literal",
           [graph.scope([r"Foo\w+\.Bar"], info, {})[0], graph.scope(["Bar(1"], info, catalog)[0]], [["T"], ["T"]])
    _, pattern, *_, names = graph.scope(["X{2,3},Y[ab,]"], info, {})
    expect("filter commas in regex quantifiers and character classes stay intact",
           (names, bool(re.search(pattern, "XX"))), (["X{2,3}", "Y[ab,]"], True))
    tests, pattern, *_ = graph.scope(["-n", "N.Deep"], info, {})
    expect("-n: a namespace and the nested ones, as kit-unity -n; not one that only starts the same",
           (tests, bool(re.search(pattern, "N.Deep.FooTests.Bar")), bool(re.search(pattern, "N.DeepX.FooTests.Bar"))), (["T"], True, False))
    with open("t/FooTests.cs", "w") as source:
        source.write("namespace Outer { namespace Inner {\nclass Nested {\n[Test] public void Run() { }\n} } }")
    expect("namespace prefilter keeps nested namespace declarations", graph.scope(["-n", "Outer.Inner"], info, {})[0], ["T"])
    expect("mixed selectors keep arbitrary regex matches", graph.scope(["-n", "Absent", "Nested.Run"], info, {})[0], ["T"])
    expect("namespace prefilter keeps catalog-only names",
           graph.scope(["-n", "Generated"], info, {"G": {"asm": "U", "tests": ["Generated.Case"]}})[0], ["U"])
    graph.edit_mode_tests = edit_mode_tests

import json
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    os.makedirs("Packages")
    json.dump({"dependencies": {"com.x": "file:../x.tgz"}}, open("Packages/manifest.json", "w"))
    open("x.tgz", "w").write("one")
    os.utime("x.tgz", ns=(1_700_000_000_000_000_000, 1_700_000_000_100_000_000))
    before = graph.local_packages()
    open("x.tgz", "w").write("two")  # the same size, rebuilt within the same second
    os.utime("x.tgz", ns=(1_700_000_000_000_000_000, 1_700_000_000_100_000_000))
    expect("cache key: a local package rebuilt at the same size with its timestamp restored is another key", graph.local_packages() != before, True)

start = {"version": 4, "catalog": {"F": {"tests": ["F.a"]}, "G": {"tests": ["G.a"]}, "Gone": {"tests": ["x"]}}}
theirs = {"version": 4, "catalog": {"F": {"tests": ["F.a"]}, "G": {"tests": ["G.a", "G.b"]}, "Gone": {"tests": ["x"]}, "H": {"tests": ["H.a"]}}}
ours = {"version": 4, "catalog": {"F": {"tests": ["F.a", "F.b"]}, "G": {"tests": ["G.a"]}}}
expect("merge: another run's changes stay, ours apply, what we removed goes",
       graph.merge(theirs, start, ours, 2)["catalog"], {"F": {"tests": ["F.a", "F.b"]}, "G": {"tests": ["G.a", "G.b"]}, "H": {"tests": ["H.a"]}})
with tempfile.TemporaryDirectory() as root:
    graph.CACHE = root
    graph.write_json("state.json", {"version": 3, "catalog": {"Old": {}}})
    graph.save("state.json", ours, start, 2)
    expect("save: a file of another state version is replaced whole", graph.read_json("state.json"), ours)

with tempfile.TemporaryDirectory() as root:
    graph.OUT = f"{root}/out"
    os.makedirs(f"{graph.OUT}/bin")
    for version in ("old", "new"):
        os.makedirs(f"{root}/{version}")
        open(f"{root}/{version}/UnityEngine.dll", "w").close()
    target = f"{graph.OUT}/bin/UnityEngine.dll"
    old_path, new_path = f"{root}/old/UnityEngine.dll", f"{root}/new/UnityEngine.dll"
    open(old_path, "wb").write(b"old")
    open(new_path, "wb").write(b"new")
    try:
        os.symlink(old_path, target)
    except OSError:
        import shutil
        shutil.copy2(old_path, target)
    graph.link([f'-r:"{new_path}"'])
    expect("link: an older editor's DLL is replaced by the current bytes", open(target, "rb").read(), b"new")
    if os.path.islink(target):
        expect("link: a permitted symlink points at the current editor DLL", os.path.normcase(os.path.realpath(target)), os.path.normcase(os.path.realpath(new_path)))
    real_symlink = os.symlink
    def denied_link(*args, **kwargs):
        raise OSError("symlinks unavailable without Windows Developer Mode")
    os.symlink = denied_link
    try:
        graph.link([f'-r:"{old_path}"'])
        expect("link: without symlink permission a regular copy replaces the target", (os.path.islink(target), open(target, "rb").read()), (False, b"old"))
    finally:
        os.symlink = real_symlink

catalog = {"N.F": {"asm": "A", "tests": ["N.F.One", "N.F.Two", "N.F.Ignored"], "skipped": ["N.F.Ignored"]}}
_, final, _ = graph.account({"N.F"}, catalog, {}, {}, set(), {}, set())
expect("account: a .NET pass stands for Unity's names, the ignored ones skipped", final,
       {"N.F.One": ("Passed", ".NET"), "N.F.Two": ("Passed", ".NET"), "N.F.Ignored": ("Skipped", ".NET")})
_, final, _ = graph.account({"N.F"}, catalog, {}, {}, set(), {}, set(), r"\.One$")
expect("account: under a pattern only the names it picks", final, {"N.F.One": ("Passed", ".NET")})
_, final, _ = graph.account(set(), {}, {"N.F.One": ("Failed", "A", "N.F", 1.0)}, {"N.F.One": ("Passed", "A", "N.F", 1.0)}, {"N.F.One"}, {})
expect("account: a name failed in the first Unity run and passed in the second stays failed", final, {"N.F.One": ("Failed", "Unity")})
_, final, _ = graph.account(set(), {}, {"N.F.One": ("Passed", "A", "N.F", 1.0)}, {"N.F.One": ("Skipped", "A", "N.F", 1.0)}, {"N.F.One"}, {})
expect("account: the worse of two Unity results, either order", final, {"N.F.One": ("Skipped", "Unity")})
expect("verdicts: Inconclusive is no failure, as in the report",
       graph.verdicts_of(["A"], {"N.F.One": ("Inconclusive", "Unity")}, [], catalog, {"A": [([], {}, {}, "")]}, {}), {"A": []})

# An assembly .NET did not list (died, timed out, not loaded) gets no verdict, though Unity ran its catalog
# tests, and the run fails; one listed with no test at all is green.
results = {"A": [([], {}, {}, "timed out after 300s")], "E": [([], {}, {}, "")]}
catalog = {"N.F": {"asm": "A", "tests": ["N.F.T"]}}
expect("verdicts: none for an assembly .NET did not list; an empty one listed is green",
       graph.verdicts_of(["A", "E"], {"N.F.T": ("Passed", "Unity")}, [], catalog, results, {}), {"E": []})
with contextlib.redirect_stdout(io.StringIO()):
    expect("summary: an assembly .NET did not list fails the run (a timeout too), though Unity passed its tests",
           graph.summary({"N.F.T": ("Passed", "Unity")}, [], catalog, {}, [0], crashed=graph.unknown_of(results)), 2)
with tempfile.TemporaryDirectory() as root:
    graph.OUT = root
    os.makedirs(f"{root}/results")
    open(f"{root}/results/X.tsv", "w").write("listed\tN.Old.T\tT\tRunnable\tN.Old\nPassed\tN.Old.T\t\n")
    listed, outcome, _, note = graph.test_node("X", f"{root}/no-such-host.dll", None)
    expect("test node: an earlier run's results do not pass for this one's; a host that does not start is not listed",
           (listed, outcome, note.startswith("died before listing")), ([], {}, True))

# A test belongs to the innermost class holding it: a nested helper declared before the tests is not theirs
# (UniRx's ReactiveCollectionSubscribeToEachTests); braces in a string, a char or a comment do not count.
with tempfile.TemporaryDirectory() as root:
    open(f"{root}/S.cs", "w").write('namespace N\n{\n    public class SubscribeTests\n    {\n        public sealed class Item\n        {\n'
                                    '            public string Name = "{"; // }\n            public char Open = \'{\';\n        }\n\n'
                                    '        [Test]\n        public void Red() { }\n    }\n}\n')
    expect("fixtures: a test after a nested helper class is its outer class's",
           {fixture: tests for fixture, (_, tests) in graph.fixtures([f"{root}/S.cs"]).items()}, {"N.SubscribeTests": ["N.SubscribeTests.Red"]})

# A fixture is here when its class is declared in its assembly's sources: generic, nested and record ones too.
with tempfile.TemporaryDirectory() as root:
    open(f"{root}/F.cs", "w").write("namespace N {\n  public class Generic<T> { }\n  public class Outer { public class Inner<T> { } }\n"
                                    "  public record Rec(int X);\n  public record struct Pair(int A);\n  public class Plain { }\n}\n")
    saved_repo, graph.prune.REPO = graph.prune.REPO, root
    present = graph.present_here({"A": {"dir": root}})
    fixtures = ["N.Generic<Int32>", "N.Generic<System.Int32>", "N.Outer+Inner<String>", "N.Rec", "N.Pair", "N.Plain", "N.Removed"]
    expect("present: generic, nested generic and record fixtures are here, a removed one is not",
           [present(fixture, {"asm": "A"}) for fixture in fixtures], [True] * 6 + [False])
    graph.prune.REPO = saved_repo

# A fixture of an assembly this checkout does not have: a package's counts, one of ours from another branch does
# not. (kit-asm's foreign_asmdefs() is a list: calling .values() on it crashed every run on a staging base.)
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    subprocess.run(["git", "init", "-q"], check=True)
    os.makedirs("Library/PackageCache/com.example.package")
    open("Library/PackageCache/com.example.package/Pkg.asmdef", "w").write('{"name": "Pkg"}')
    graph.prune.foreign_asmdefs.cache_clear(), graph.prune.template_root.cache_clear()
    present = graph.present_here({})
    expect("present: a package's fixture counts, one of an assembly this checkout lacks (another branch's) does not",
           [present("N.T", {"asm": "Pkg"}), present("N.T", {"asm": "Gone"})], [True, False])
    graph.prune.foreign_asmdefs.cache_clear(), graph.prune.template_root.cache_clear()

def source(cls):
    """A test class N.<cls> with one test, T."""
    return f"namespace N\n{{\n    public class {cls}\n    {{\n        [Test]\n        public void T() {{ }}\n    }}\n}}\n"


# The real main() on a scratch checkout: each assembly Editor-only, its source source(<name>Tests) or the given
# text; an rsp for those in rsp. Mocked: the template's setup, the keys, the host, the .NET graph and Unity —
# both run the tests the sources declare, every one passing but those in red. branch: the assemblies a branch
# touched, for the default scope. unity: a stand-in for unity_run, or the text of a fake kit-unity script
# the real unity_run calls. deps: {assembly: the assemblies of ours it references}; .NET does not compile
# one with no rsp (as compile_node), nor run a batch that needs it.
def run_main(argv, sources, rsp, catalog={}, verdicts={}, red={}, branch=None, unity=None, deps={}, changed=(), unity_only={},
             fixtures=None, keep=None, net_lists={}, crash=(), dotnet_only=(), more={}, canary=(), unity_red={}, last_failed=None, mirrors=1, ignore=None, cold=False, packages=None):
    saved = {name: getattr(graph, name) for name in ("swapouts", "pressure", "file_shas", "cache_keys", "host", "run_graph", "unity_run", "pool_size",
                                                     "free_mirrors", "HERE")}
    hook, graph.threading.excepthook = graph.threading.excepthook, lambda args: None  # a stand-in that throws, quietly
    saved_prune = {name: getattr(graph.prune, name) for name in ("setup", "load", "REPO", "BASE", "DAG", "branch_changes", "touched", "dependents", "foreign_asmdefs")}
    sample = graph.random.sample
    with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
        graph.OUT, graph.CACHE, graph.prune.DAG = f"{root}/out", f"{root}/cache", f"{root}/dag"
        os.makedirs(graph.CACHE)
        if ignore is not None:
            open(f"{root}/.kit-test-ignore", "w").write(ignore)
        if last_failed is not None:  # what the checkout's last run left to rerun
            os.makedirs(graph.OUT)
            open(f"{graph.OUT}/last-failed.txt", "w").write(last_failed)
        os.makedirs(graph.prune.DAG)
        info, owner, cases = {}, {}, {}
        for name, text in sources.items():
            folder = f"{root}/src/{name}"
            os.makedirs(folder)
            for index, text_ in enumerate(text if isinstance(text, list) else [text or source(f"{name}Tests")]):  # a list: a file each
                open(f"{folder}/{name}{index or ''}.cs", "w").write(text_)
            info[name] = {"dir": folder, "d": {"includePlatforms": ["Editor"]}, "path": f"{folder}/{name}.asmdef"}
            graph.prune.OURS[name], graph.prune.DEPS[name] = folder, set(deps.get(name, ()))
            cases[name] = [(test, fixture) for fixture, (_, tests) in graph.fixtures(sorted(glob.glob(f"{folder}/*.cs"))).items() for test in tests]
            owner.update({test: (name, fixture) for test, fixture in cases[name]})
        known = {test: where for test, where in (owner | unity_only).items() if test not in dotnet_only}  # what Unity has: the parsed
        # tests and those the parse cannot see, but a name only .NET lists (a TestCaseSource it cannot load: its method's name)
        for name in rsp:
            open(f"{graph.prune.DAG}/{name}.rsp", "w").write('-r:"/x/nunit.framework.dll"\n')
        json.dump({"version": graph.STATE_VERSION, "catalog": catalog, "fixtures": dict.fromkeys(catalog, 2) if fixtures is None else fixtures,
                   "net_lists": net_lists} | more,
                  open(f"{graph.CACHE}/state.json", "w"))
        json.dump(verdicts, open(f"{graph.CACHE}/verdicts.json", "w"))
        graph.prune.REPO = graph.prune.BASE = root
        package_defs = []
        for name, text in (packages or {}).items():
            folder = Path(root, "packages", name)
            folder.mkdir(parents=True)
            (folder / "Tests.cs").write_text(text, encoding="utf-8")
            (folder / f"{name}.asmdef").write_text(json.dumps({"name": name, "includePlatforms": ["Editor"]}), encoding="utf-8")
            package_defs.append((None, name, str(folder)))
        graph.prune.setup, graph.prune.load, graph.prune.foreign_asmdefs = lambda **kwargs: None, lambda: (info, {}), lambda: package_defs
        if cold:
            graph.prune.DAG = graph.prune.BASE = None
            def cold_setup(refresh, allow_missing_template):
                assert allow_missing_template, "a named cold run must import only in the mirror"
            graph.prune.setup = cold_setup
        def file_shas():
            assert "--net" not in argv, "--net does not use verdict keys"
            assert set(info) - set(graph.RUN.get("filtered_assemblies", ())), "no cacheable assemblies to index"
            return {}

        graph.swapouts, graph.pressure, graph.file_shas, graph.host = lambda: 0, lambda: (1, 50), file_shas, lambda test: "host.dll"
        graph.pool_size, graph.free_mirrors = (lambda: mirrors), (lambda: (mirrors, mirrors))
        graph.cache_keys = lambda tests, info_, shas, foreign=(): {test: f"key-{test}" for test in list(tests) + list(foreign)}
        graph.random.sample = lambda pool, k: [name for name in pool if name in canary]  # by default no canary: a cached assembly stays cached
        if branch is not None:
            graph.prune.branch_changes = lambda base=None: (list(changed), "branch")
            graph.prune.touched, graph.prune.dependents = lambda changed, info_, base=None: (branch, set()), lambda touched: touched
        ran, calls = [], []

        def run_graph(nodes, deps_, batches, order, host_dll, pattern, passes=1):
            failed = {node: ["no rsp"] for node in nodes if node not in rsp}
            batches = [batch for batch, need in batches.items() if not need & failed.keys()]
            ran.extend(batch[5:] for batch in batches)
            listed = {batch[5:]: [(test, fixture) for test, fixture in cases[batch[5:]] if not graph.EXCLUDED or not pattern or re.search(pattern, test)] for batch in batches}
            def batch(name, tests):  # a held fixture is listed, not run; crash as a dict names the test in flight (None: none)
                outcome = {test: red.get(test, "Passed") for test, _ in tests if not graph.held_by(test, graph.HELD.get(name, []))
                           and test not in graph.RUN.get("native_cases", {}).get(name, ())}
                if keep is not None:
                    keep.setdefault("net_executed", {})[name] = set(outcome)
                said = {}
                if isinstance(crash, dict) and crash.get(name):
                    outcome[crash[name]], said[crash[name]] = "Failed", "crashed the process: boom"
                return tests, outcome, said, "crashed ×1: boom" if name in crash else ""
            return {name: [batch(name, tests)] * passes for name, tests in listed.items()}, failed, {}

        # stands in for unity_run: its codes as unity_run gives them (0 for a pick that matched nothing). A test of how
        # unity_run reads kit-unity passes `unity` a fake kit-unity, which ends as its report() does: 0 all passed,
        # 2 a test failed, 3 results unreadable, 4 a pick that matched nothing
        def unity_run(args, label, selection=None):
            if args[0] == "--names":
                with open(args[1]) as names_file:
                    names = names_file.read().split()
            elif args == ["--all"]:
                names = list(known)
            elif args[0] == "-a":
                complement = args[1].startswith("!")
                selected = {name.removeprefix("!") for name in args[1].split(",")}
                names = [test for test, (assembly, _) in known.items() if (assembly in selected) != complement]
            else:
                names = [test for test in known if re.search(args[0], test)]
            if selection is not None:
                completed = set(graph.RUN.get("selection_net_cases", ()))
                names = [test for test in names if (not selection or re.search(selection, test)) and known[test][0] + "\t" + test not in completed]
            if graph.unity_exclusions(args, label):
                names = [test for test in names if re.search(graph.excluding(graph.RUN["test_filter"] or None, graph.EXCLUDED), test)]
            calls.append((" ".join(args[:2]) if args[0] == "-a" else args[0], names))  # the regex, --names or -a NAMES, and the names it ran
            found = {test: (unity_red.get(test, red.get(test, "Passed")), *known[test], 1.0, 1) for test in names if test in known}
            return (2 if any(record[0] == "Failed" for record in found.values()) else 0), found
        graph.run_graph, graph.unity_run = run_graph, unity if callable(unity) else unity_run
        if isinstance(unity, str):
            os.makedirs(f"{root}/bin")
            open(f"{root}/bin/kit-unity", "w").write(unity)
            graph.HERE, graph.unity_run = f"{root}/bin", saved["unity_run"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = graph.main(argv)
        if "--plan" in argv:
            assert not os.path.exists(f"{graph.OUT}/test-side.txt"), "plan wrote the run's initialization file"
            assert not any(os.path.exists(f"{graph.OUT}/{folder}") for folder in ("bin", "ref", "rsp", "results")), "plan created run directories"
        if keep is not None:  # the verdicts the run left, for a next run
            keep["verdicts"] = json.load(open(f"{graph.CACHE}/verdicts.json"))
            keep["state"] = json.load(open(f"{graph.CACHE}/state.json"))
            keep["last_failed"] = open(f"{graph.OUT}/last-failed.txt").read() if os.path.exists(f"{graph.OUT}/last-failed.txt") else None
    graph.random.sample, graph.threading.excepthook = sample, hook
    for name, value in saved.items():
        setattr(graph, name, value)
    for name, value in saved_prune.items():
        setattr(graph.prune, name, value)
    return code, sorted(ran), calls, out.getvalue()


# JSON plans use the normal entry point and keep diagnostics away from stdout.
for args_, catalog_, verdicts_, ignore_, expected in [
    (["--all"], {}, {}, None, (1, 1, "every")),
    (["--all", "--net"], {}, {}, None, (1, 0, "every")),
    (["--all"], {}, {"key-A": {"asm": "A", "failed": [], "cases": 1}}, None, (0, 0, "assembly")),
    (["--all"], {}, {}, "N.ATests.T\n", (0, 1, "whole")),
]:
    code, ran, calls, output = run_main(["--plan", "--json", *args_], {"A": None}, ["A"], catalog_,
                                         verdicts=verdicts_, ignore=ignore_)
    plan = json.loads(output)
    expect("JSON plan exit", code, 0)
    expect("JSON plan executes nothing", (ran, calls), ([], []))
    expect("JSON plan route counts", (plan["counts"]["on_net"], plan["counts"]["unity_runs"]), expected[:2])
    expect("JSON plan route mode", plan["assemblies"][0]["routes"][0]["mode"], expected[2])
    expect("JSON plan exclusions", plan["exclusions"], ["N.ATests.T"] if ignore_ else [])
    expect("estimate from source when no catalog is available", plan["counts"].get("estimated_tests"), 0 if ignore_ else 1)

# A cached assembly counts once, including cases with identical display names. Removed fixtures do not count.
catalog = {"N.ATests": {"asm": "A", "tests": ["N.ATests.T"]},
           "N.BTests": {"asm": "B", "tests": ["N.BTests.T(1)", "N.BTests.T(2)"], "copies": {"N.BTests.T(1)": 3}},
           "N.RemovedTests": {"asm": "B", "tests": ["N.RemovedTests.T"]}}
for flags in (["--json"], []):
    code, ran, calls, output = run_main(["--plan", *flags], {"A": None, "B": None}, ["A", "B"], catalog,
                                       branch=["A", "B"], ignore="N.BTests.T(2)\n",
                                       verdicts={"key-A": {"asm": "A", "failed": [], "cases": 7}})
    estimate = json.loads(output)["counts"].get("estimated_tests") if flags else "≈10 tests" in output
    expect("branch estimate includes cached cases and respects exclusions", (code, ran, calls, estimate),
           (0, [], [], 10 if flags else True))

# The same name selection and exclusions apply to every assembly in a combined editor run.
for cold in (True, False):
    sources = {"A": source("ATests") + source("IgnoredTests"), "B": source("BTests") + source("OtherTests")}
    selector = r"^N\.(?:ATests|BTests|IgnoredTests)\."
    args = [selector, "--no-cache"]
    code, ran, calls, _ = run_main(args, sources, [] if cold else ["A", "B"], cold=cold, ignore="N.IgnoredTests")
    expect("single mirror discovery (cold=%s)" % cold, (code, ran, calls),
           (0, [] if cold else ["B"], [("-a A,B", ["N.ATests.T", "N.BTests.T"])]))
    _, _, _, out = run_main([*args, "--plan", "--json"], sources, [] if cold else ["A", "B"], cold=cold, ignore="N.IgnoredTests")
    expect("plan groups the two assemblies under the name filter", json.loads(out)["unity_runs"],
           [{"index": 1, "groups": [{"mode": "selection", "fixtures": ["A", "B"], "tests": []}]}])

sources = {"A": source("ATests") + source("IgnoredTests"), "B": source("BTests"), "C": source("CTests")}
trusted = {"N.CTests": {"asm": "C", "tests": ["N.CTests.T"]}}
code, ran, calls, out = run_main(["-n", "N", "--no-cache"], sources, list(sources), trusted, ignore="N.IgnoredTests")
expect("a trusted assembly stays on .NET while the other two share the editor",
       (code, ran, calls, "1 passed on .NET" in out), (0, ["B", "C"], [("-a A,B", ["N.ATests.T", "N.BTests.T"])], True))

# A learned fixture can contain a coroutine even though its old .NET verdict was green.
coroutine = "N.CoroutineTests.T"
plain = "N.PlainTests.T"
sources = {"A": source("CoroutineTests").replace("[Test]", "[UnityEngine.TestTools.UnityTestAttribute]") + source("PlainTests")}
catalog = {"N.CoroutineTests": {"asm": "A", "tests": [coroutine]}, "N.PlainTests": {"asm": "A", "tests": [plain]}}
recorded = {}
code, _, calls, out = run_main(["--all", "--no-cache"], sources, ["A"], catalog, keep=recorded,
                               unity_red={coroutine: "Failed"})
expect("a previously green UnityTest goes straight to Unity and its failure wins",
       (code, calls[0][1] if calls else [], recorded["net_executed"].get("A", set()), "1 passed on .NET" in out),
       (2, [coroutine], {plain}, True))
code, _, calls, _ = run_main(["--all", "--no-cache"], {"A": source("HiddenTests")}, ["A"],
                             {"N.HiddenTests": {"asm": "A", "tests": ["N.HiddenTests.T"]}},
                             red={"N.HiddenTests.T": "UnityRequired"}, unity_red={"N.HiddenTests.T": "Failed"})
expect("a UnityTest discovered in .NET metadata still has to get a verdict from Unity",
       (code, calls[0][1] if calls else []), (2, ["N.HiddenTests.T"]))

# A fixture can contain both ordinary C# cases and cases that use the engine.
mixed = source("MixedTests").replace("public void T() { }", "public void Pure() { }\n        [Test] public void Engine() { }")
sources = {"A": source("ATests") + source("IgnoredTests"), "B": mixed}
args = ["-n", "N", "--no-cache"]
pure, engine = "N.MixedTests.Pure", "N.MixedTests.Engine"
saved = {}
def mixed_run(red):
    kwargs = {"more": saved.get("state", {}), "keep": saved, "red": red, "unity_red": {engine: "Passed", pure: "Passed"},
              "ignore": "N.IgnoredTests", "fixtures": {}}
    return run_main(args, sources, list(sources), **kwargs)

for attempt in range(2):
    code, _, calls, _ = mixed_run({engine: "Failed"})
    expect("both training runs compare both engines", (code, set(calls[0][1])), (0, {"N.ATests.T", pure, engine}))
with patch.object(graph, "say", print):
    code, _, calls, out = mixed_run({engine: "Failed"})
expect("learned pure sibling runs only on .NET", (code, calls, "1 passed on .NET" in out),
       (0, [("-a A,B", ["N.ATests.T", engine])], True))
expect("the Unity-owned sibling stayed out of .NET and keeps its route",
       (saved["net_executed"]["B"], saved["state"]["paired_passes"]["B"]["tests"][engine]), ({pure}, -2))
code, _, _, out = run_main(args, sources, list(sources), more=saved["state"], dotnet_only={engine},
                           ignore="N.IgnoredTests", red={engine: "Failed"})
expect("a Unity-owned case missing from the editor XML cannot pass", (code, "1 lost" in out), (2, True))
net_only_result = {}
code, _, _, _ = run_main(["--all", "--net", "--no-cache"], sources, list(sources), more=saved["state"],
                          keep=net_only_result, red={engine: "Failed"})
expect("explicit .NET execution bypasses the learned Unity route",
       (code, net_only_result["net_executed"]["B"]), (2, {pure, engine}))
args = ["--all", "--no-cache"]
code, _, calls, out = mixed_run({engine: "Failed"})
expect("full scope also splits the fixture", (code, calls, "1 passed on .NET" in out),
       (0, [("-a A,B", ["N.ATests.T", engine])], True))
expect("a full Unity pass retains the case owned by .NET in the catalog",
       set(saved["state"]["catalog"]["N.MixedTests"]["tests"]), {pure, engine})
code, _, calls, _ = mixed_run({engine: "Failed", pure: "Failed"})
expect("a newly failing .NET case receives a fresh Unity confirmation",
       (code, sorted(sorted(names) for _, names in calls)), (0, sorted([sorted(["N.ATests.T", engine]), [pure]])))
expect("a fresh failure clears the case's trust", saved["state"].get("paired_passes", {}).get("B", {}).get("tests", {}).get(pure, 0) >= 2, False)

code, ran, calls, _ = run_main(["--all", "--no-cache"], {"A": None}, [], cold=True,
                               unity_only={"N.Package.M": ("Package.Tests", "N.Package")})
expect("cold full discovery includes unknown package assemblies in the first editor",
       (code, ran, calls), (0, [], [("--all", ["N.ATests.T", "N.Package.M"])]))
code, _, calls, out = run_main(["--all", "--no-cache"], {"A": None}, ["A", "Package.Tests", "Package.Templates"],
                              {"N.ATests": {"asm": "A", "tests": ["N.ATests.T"]}},
                              packages={"Package.Tests": source("Package").replace("void T", "void M"),
                                        "Package.Templates": 'class Templates { const string Example = "[Test] public void T()"; }'},
                              unity_only={"N.Package.M": ("Package.Tests", "N.Package")})
expect("warm full discovery takes uncatalogued package EditMode tests into Unity",
       (code, calls, "2 tests" in out), (0, [("-a Package.Tests", ["N.Package.M"])], True))
code, _, calls, out = run_main(["--all", "--no-cache"], {"A": None}, ["A", "Package.Tests"],
                              {"N.ATests": {"asm": "A", "tests": ["N.ATests.T"]}},
                              packages={"Package.Tests": source("Package").replace("void T", "void M")},
                              unity_only={"N.Package.M": ("Package.Tests", "N.Package")}, ignore="N.Package.M")
expect("package discovery applies project exclusions before Unity runs the uncatalogued case",
       (code, calls, "1 test" in out), (0, [("-a Package.Tests", [])], True))
code, ran, calls, _ = run_main(["--no-cache"], {"A": None, "B": None}, [], cold=True, branch={"B"})
expect("cold branch selection imports and tests the changed assembly in the mirror",
       (code, ran, calls), (0, [], [("-a B", ["N.BTests.T"])]))
catalog_ = {"N.ATests": {"asm": "A", "tests": ["N.ATests.T"], "sec": 120},
            "N.Foreign": {"asm": "Assembly-CSharp-Editor", "tests": ["N.Foreign.T"], "sec": 120}}
code, ran, calls, output = run_main(["--plan", "--json", "--all", "--unity"], {"A": None}, ["A"], catalog_, mirrors=2)
plan = json.loads(output)
expect("Unity plan uses multiple actual slots", plan["counts"]["unity_runs"], 2)
expect("Unity plan includes foreign assembly", {item["name"] for item in plan["assemblies"]}, {"A", "Assembly-CSharp-Editor"})
expect("Unity plan includes complement", [group["mode"] for run in plan["unity_runs"] for group in run["groups"]],
       ["whole", "complement"])

with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    subprocess.run(["git", "init", "-q"], check=True)
    for key, value in (("core.trustctime", "false"), ("core.checkstat", "minimal")):
        subprocess.run(["git", "config", key, value], check=True)
    asset = Path("Assets/Resources/data.txt")
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"one")
    os.utime(asset, (1577934245, 1577934245))
    subprocess.run(["git", "add", "."], check=True)
    index = Path(".git/index").read_bytes()
    before = graph.file_shas()[asset.as_posix()]
    asset.write_bytes(b"two")
    os.utime(asset, (1577934245, 1577934245))
    actual = subprocess.check_output(["git", "hash-object", str(asset)], text=True).strip()
    assert before != actual == graph.file_shas()[asset.as_posix()]
    assert Path(".git/index").read_bytes() == index

# --net runs every assembly on .NET: a red verdict in the cache is not lost when another assembly is fresh.
code, ran, _, out = run_main(["--failed", "--net"], {"X": None}, ["X"],
                             last_failed="test\tN.XTests.T\ncompile\tBroken\n")
expect("passing .NET retry keeps an outstanding compile failure red", (code, ran, "Broken" in out), (2, ["X"], True))
code, ran, _, _ = run_main(["--net", "--all"], {"X": None, "Y": None}, ["X", "Y"],
                           verdicts={"key-X": {"asm": "X", "at": 1, "failed": ["N.XTests.T"], "cases": 1}}, red={"N.XTests.T": "Failed"})
expect("--net: no cache — X, red in the cache, runs on .NET beside the fresh Y and fails the run", (code, ran), (2, ["X", "Y"]))
code, ran, _, _ = run_main(["--net", "-a", "X", "SharedTests"],
                           {"X": source("SharedTests"), "Y": source("SharedTests")}, ["X", "Y"])
expect("--net: a named test is searched only in the selected assembly", (code, ran), (0, ["X"]))
code, ran, _, _ = run_main(["--net", "-a", "X", "NameGeneratedByNUnit"], {"X": source("SharedTests")}, ["X"])
expect("--net: an explicit assembly still runs when only runtime names could match", (code, ran), (4, ["X"]))
code, ran, _, _ = run_main(["--net", "SharedTests"],
                           {"X": source("SharedTests"), "Y": source("OtherTests").replace("void T", "void AlsoMatchesSharedTests")},
                           ["X", "Y"])
expect("--net: a simple name still finds matching methods in other assemblies", (code, sorted(ran)), (0, ["X", "Y"]))

# A test assembly new on the branch has no rsp in the template: not built on .NET, Unity runs it whole,
# with --all and with the branch's scope — its failure fails the run.
old = {"N.OldTests": {"asm": "Old", "tests": ["N.OldTests.T"]}}
whole_in = lambda calls, name: any(kind.startswith("-a ") and name in kind[3:].split(",") for kind, _ in calls)  # ran whole, by -a

# --unity: the cache answers what it can, the rest runs whole in Unity — no .NET at all — and writes its verdict under the
# key a full run uses, so the next run (either mode) takes it from the cache. A failure in Unity fails the run and is
# cached red; names and --net do not go with it.
pair = {"N.ATests": {"asm": "A", "tests": ["N.ATests.T"], "sec": 1}, "N.BTests": {"asm": "B", "tests": ["N.BTests.T"], "sec": 1}}
for red_, want in (({}, 0), ({"N.ATests.T": "Failed"}, 2)):
    keep = {}
    code, ran, calls, out = run_main(["--all", "--unity"], {"A": None, "B": None}, ["A", "B"], pair, red=red_, keep=keep,
                                     verdicts={"key-B": {"asm": "B", "at": 1, "failed": [], "cases": 1}})
    expect(f"--unity: B from the cache, A whole in Unity, no .NET, A's verdict written ({'red' if red_ else 'green'})",
           (code, ran, whole_in(calls, "A"), whole_in(calls, "B"), keep["verdicts"].get("key-A", {}).get("failed")),
           (want, [], True, False, sorted(red_)))
code, _, calls, _ = run_main(["--all", "--unity", "--no-cache"], {"A": None, "B": None}, ["A", "B"], pair)
expect("--unity --all with nothing from the cache: one run of everything, as kit-unity --all — a full -assemblyNames list costs a minute",
       [kind for kind, _ in calls], ["--all"])
code, _, calls, _ = run_main(["--all", "--unity", "--no-cache"], {"A": None, "B": None}, ["A", "B"], {fixture: dict(entry, sec=200) for fixture, entry in pair.items()},
                             unity_only={"Pkg.Tests.Failure": ("Unity.Addressables.DocExampleCode.Editor.Tests", "Pkg.Tests")},
                             red={"Pkg.Tests.Failure": "Failed"}, mirrors=2)
first = [(kind, names) for kind, names in calls if kind.startswith("-a ")]
expect("--unity --all: complement runs an unknown package, once, beside the largest assembly",
       (code, len(first), sum("Pkg.Tests.Failure" in names for _, names in first),
        sum("N.BTests.T" in names for _, names in first)), (2, 2, 1, 1))
code, _, calls, _ = run_main(["--all"], {}, [], ignore="N.Unrelated\n",
                             unity_only={"Pkg.Tests.Only": ("Pkg", "Pkg.Tests")})
expect("a project with only package tests still runs Unity discovery", (code, calls), (0, [("--all", ["Pkg.Tests.Only"])]))
code, _, calls, _ = run_main(["--all", "--unity"], {}, [])
expect("empty package discovery reports no selection", (code, calls), (4, [("--all", [])]))
with patch.object(graph, "pool_size", return_value=2), patch.dict(graph.START, {"times": {"unity A": 290}}):
    many = ["A"] + ["Tiny" + str(i) for i in range(80)]
    catalog = {name: {"asm": name, "tests": [name + ".T"], "sec": 3} for name in many}
    _, slots = graph.whole_slots(many, catalog, True, {})
    expect("use the measured heavy assembly alone and cover every other assembly by one exclusion",
           slots, [[([("A", [])], "assemblies")], [([("A", [])], "complement")]])
code, _, calls, out = run_main(["N.ATests", "--unity"], {"A": None}, ["A"], pair)
expect("--unity: names are refused, nothing runs", (code, calls, "--unity runs whole test asm" in out), (4, [], True))

for argv, branch in ((["--all", "--no-cache"], None), ([], ["New", "Old"]), ([], ["New"])):
    code, ran, unity, _ = run_main(argv, {"Old": None, "New": None}, ["Old"], old, red={"N.NewTests.T": "Failed"}, branch=branch)
    expect(f"new test assembly, no rsp: Unity runs it whole, its failure fails the run ({' '.join(argv) or 'branch ' + '+'.join(branch)})",
           (code, ran, whole_in(unity, "New")), (2, [] if branch == ["New"] else ["Old"], True))
# A fixture .NET lists in an assembly the catalog does not have it in — moved to another test assembly, its
# assembly renamed — runs with that assembly whole in Unity: its failure fails the run.
moved = old | {"N.FooTests": {"asm": "Old", "tests": ["N.FooTests.T"]}}
for argv, branch in ((["--all", "--no-cache"], None), ([], ["Old", "New"])):
    code, _, unity, _ = run_main(argv, {"Old": None, "New": source("FooTests")}, ["Old", "New"], moved, red={"N.FooTests.T": "Failed"}, branch=branch)
    expect(f"moved fixture: Unity runs its new assembly whole, its failure fails the run ({' '.join(argv) or 'branch'})",
           (code, whole_in(unity, "New")), (2, True))
code, _, _, _ = run_main([], {"Renamed": source("FooTests")}, ["Renamed"], {"N.FooTests": {"asm": "Old", "tests": ["N.FooTests.T"]}},
                         red={"N.FooTests.T": "Failed"}, branch=["Renamed"])
expect("renamed assembly, the branch's scope: its fixture's failure fails the run", code, 2)
# An assembly that reads assets is marked (its key then takes every non-code file) with the call wrapped at the dot too.
with tempfile.TemporaryDirectory() as root:
    for name, text in (("Plain", "class A { }"), ("Wrapped", "class A { object B() => Resources\n        .LoadAll<TextAsset>(\"Tools\"); }"),
                       ("Spaced", "class A { string B() => Application\n    .dataPath; }")):
        os.makedirs(f"{root}/{name}")
        open(f"{root}/{name}/{name}.cs", "w").write(text)
    marked = graph.loads_assets({"Plain", "Wrapped", "Spaced"}, {name: {"dir": f"{root}/{name}"} for name in ("Plain", "Wrapped", "Spaced")})
expect("loads_assets: a call wrapped before its dot is a marker", sorted(marked), ["Spaced", "Wrapped"])

# A fixture .NET lists fewer cases of than Unity's catalog (a TestCaseSource that cannot load there: one NotRunnable
# case) is enumerated by Unity only: by prefix, so a case added since Unity's last whole run (a new asset) runs too.
data = 'namespace N\n{\n    public class DataTests\n    {\n        [TestCaseSource(nameof(Rows))]\n        public void T(string row) { }\n' \
       '        [Test]\n        public void V() { }\n    }\n}\n'
rows = {f'N.DataTests.T("{row}")': ("Data", "N.DataTests") for row in "abc"}
for argv, red in ((["--all", "--no-cache"], {'N.DataTests.T("c")': "Failed"}), (["DataTests"], {'N.DataTests.T("c")': "Failed"}),
                  (["--all", "--no-cache"], {})):
    code, _, unity, out = run_main(argv, {"Data": data}, ["Data"], {"N.DataTests": {"asm": "Data", "tests": [*list(rows)[:2], "N.DataTests.V"]}},
                                   red=red, unity_only=rows, fixtures={"N.DataTests": 0}, net_lists={"N.DataTests": {"T": 1, "V": 1}})
    expect(f"fewer cases on .NET than in the catalog: Unity runs its assembly whole (a name pattern: the fixture by prefix), a new case's "
           f"result counts ({' '.join(argv)}, {'red' if red else 'green'})",
           (code, whole_in(unity, "Data")), (2 if red else 0, True))
# ...unless the assembly's other fixtures cost more than a regex does (15 s and its length): then only the fixture goes by
# prefix, the rest stays on .NET. Under a name pattern a part of the assembly's tests picks, whole would run the others too.
heavy = data[:-2] + "    public class HeavyTests\n    {\n        [Test]\n        public void T() { }\n    }\n}\n"
heavy_catalog = {"N.DataTests": {"asm": "Data", "tests": [*list(rows)[:2], "N.DataTests.V"], "sec": 1},
                 "N.HeavyTests": {"asm": "Data", "tests": ["N.HeavyTests.T"], "sec": 500}}
for argv in (["--all", "--no-cache"], ["DataTests"]):
    code, ran, unity, out = run_main(argv, {"Data": heavy}, ["Data"], heavy_catalog, unity_only=rows, fixtures={"N.DataTests": 0, "N.HeavyTests": 2},
                                     net_lists={"N.DataTests": {"T": 1, "V": 1}, "N.HeavyTests": {"T": 1}})
    expect(f"fewer cases on .NET: a heavy assembly goes by prefix, not whole, for its one fixture ({' '.join(argv)})",
           (code, whole_in(unity, "Data"), any("DataTests" in args for args, _ in unity if not args.startswith("-a"))), (0, False, True))
rows_all = {f'N.DataTests.T("{row}")': ("Data", "N.DataTests") for row in "abc"}
heavy_catalog["N.HeavyTests"]["sec"] = 1
code, _, unity, _ = run_main(["DataTests"], {"Data": heavy}, ["Data"], heavy_catalog, unity_only=rows, fixtures={"N.DataTests": 0, "N.HeavyTests": 2},
                             net_lists={"N.DataTests": {"T": 1, "V": 1}, "N.HeavyTests": {"T": 1}})
expect("a name pattern that picks only part of an assembly's tests does not send it whole, whatever it costs", (code, whole_in(unity, "Data")), (0, False))
# Whole assemblies: one with a fixture whose cases share a name (a names file runs the first only) runs whole in Unity,
# by -a — no regex. A fixture its full run does not return is gone: not lost, out of the catalog; an incomplete run is
# no list (its fixtures lost, none gone); an assembly the run returned nothing for fails the run.
shared_a = {"N.ATests": {"asm": "A", "tests": ["N.ATests.T"], "copies": {"N.ATests.T": 2}}}
for red in ({"N.ATests.T": "Failed"}, {}):
    code, _, calls, _ = run_main(["--all", "--no-cache"], {"A": None}, ["A"], shared_a, red=red, fixtures={"N.ATests": 0})
    expect(f"whole: a fixture whose cases share a name runs with its assembly whole ({'red: the run fails' if red else 'green'})",
           (code, whole_in(calls, "A")), (2 if red else 0, True))
ghost = {"A": source("ATests") + "namespace N { public class GhostTests { } }\n"}  # declared, no test in it any more
ghost_catalog = shared_a | {"N.GhostTests": {"asm": "A", "tests": ["N.GhostTests.T"]}}
keep = {}
code, _, calls, _ = run_main(["--all", "--no-cache"], ghost, ["A"], ghost_catalog, fixtures={"N.ATests": 0, "N.GhostTests": 0}, keep=keep)
expect("whole: a fixture its assembly's full run does not return is gone — not lost, out of the catalog",
       (code, whole_in(calls, "A"), "N.GhostTests" in keep["state"]["catalog"]), (0, True, False))
seen = []
def broke_whole(args, label):  # Unity ended 3 on the whole run: no list of it
    seen.append(args[0])
    return (3, {}) if args[0] == "-a" else (0, {})
code, _, _, _ = run_main(["--all", "--no-cache"], ghost, ["A"], ghost_catalog, fixtures={"N.ATests": 0, "N.GhostTests": 0}, unity=broke_whole, keep=keep)
expect("whole: an incomplete run (Unity ended 3) fails the run and drops no fixture", (code, "-a" in seen, "N.GhostTests" in keep["state"]["catalog"]),
       (2, True, True))
def half(args, label):  # the whole run ends 0 with A's tests only: B came back with nothing
    return (0, {"N.ATests.T": ("Passed", "A", "N.ATests", 1.0, 2)}) if args[0] == "-a" else (0, {})
code, _, _, out = run_main(["--details", "--all", "--no-cache"], {"A": None, "B": None}, ["A", "B"],
                           shared_a | {"N.BTests": {"asm": "B", "tests": ["N.BTests.T"], "copies": {"N.BTests.T": 2}}},
                           fixtures={"N.ATests": 0, "N.BTests": 0}, unity=half)
expect("whole: an assembly the run returned nothing for fails the run, by name", (code, "no test came back" in out and "B" in out), (2, True))
slots = graph.split(["N.L.T"], {"N.L": {"tests": ["N.L.T"], "sec": 10}}, 2, None, {"A": 30.0})
expect("split: a whole assembly is a run of its own, in its own mirror beside the names",
       [[(kind, [f for f, _ in group]) for group, kind in slot] for slot in slots], [[("assemblies", ["A"])], [(False, ["N.L"])]])
# A fixture .NET lists a NotRunnable case of (a TestCaseSource that cannot load there) is Unity's to enumerate even when
# the counts agree (1 and 1): its assembly runs whole, and so a case added since runs — from the run that first sees it
# (a second Unity run), and every run after. Equal counts with no NotRunnable case stay by names ([Explicit] and the like).
one_row = {"N.DataTests": {"asm": "Data", "tests": ['N.DataTests.T("a")', "N.DataTests.V"]}}
grown = {f'N.DataTests.T("{row}")': ("Data", "N.DataTests") for row in "ab"}
for lists, what in (({"N.DataTests": {"T": 1, "V": 1}}, "its .NET list kept"), ({}, "no .NET list yet")):
    keep, codes = {}, []
    for _ in range(2):
        state_ = keep.get("state", {"catalog": one_row, "fixtures": {"N.DataTests": 0}, "net_lists": lists})
        codes.append(run_main(["--all", "--no-cache"], {"Data": data}, ["Data"], state_["catalog"], fixtures=state_["fixtures"], net_lists=state_["net_lists"],
                              red={"N.DataTests.T": "NotRunnable", 'N.DataTests.T("b")': "Failed"}, unity_only=grown, dotnet_only={"N.DataTests.T"},
                              more={key: state_[key] for key in ("unloadable",) if key in state_}, keep=keep)[0])
    expect(f"a NotRunnable case on .NET, one case each side ({what}): a new failing case fails both runs", codes, [2, 2])
code, _, calls, _ = run_main(["--all", "--no-cache"], {"Data": data}, ["Data"], one_row, fixtures={"N.DataTests": 0}, net_lists={"N.DataTests": {"T": 1, "V": 1}},
                             unity_only={'N.DataTests.T("a")': ("Data", "N.DataTests")}, dotnet_only={"N.DataTests.T"})
expect("control: the same counts, no NotRunnable case — by names, not whole, green", (code, whole_in(calls, "Data")), (0, False))
# The fact goes once .NET lists the fixture with no NotRunnable case (its source fixed): an assembly run whole is listed
# on .NET too, for that — the next run takes it by names again.
fixed = {"N.DataTests": {"asm": "Data", "tests": ["N.DataTests.T", "N.DataTests.V"]}}
keep, wholes = {}, []
for _ in range(2):
    state_ = keep.get("state", {"catalog": fixed, "fixtures": {"N.DataTests": 0}, "net_lists": {"N.DataTests": {"T": 1, "V": 1}}, "unloadable": {"N.DataTests": 1}})
    code, _, calls, _ = run_main(["--all", "--no-cache"], {"Data": source("DataTests") .replace("public void T() { }", "public void T() { }\n        [Test]\n        public void V() { }")},
                                 ["Data"], state_["catalog"], fixtures=state_["fixtures"], net_lists=state_["net_lists"],
                                 more={"unloadable": state_.get("unloadable", {})}, keep=keep)
    wholes.append((code, whole_in(calls, "Data")))
expect("a fixed source: the first run whole lists it clean on .NET, the next goes by names", wholes, [(0, True), (0, False)])
# A fixture moved to another namespace (N.FooTests → M.FooTests, the class name kept) is not the catalog's old one:
# that is not sent nor owed, the new one runs — built or not, and so on the next run, from the catalog the first left.
moved_ns = source("FooTests").replace("namespace N", "namespace M")
for rsp_ in (["A"], []):
    keep, codes = {}, []
    for _ in range(2):
        state_ = keep.get("state", {"catalog": {"N.FooTests": {"asm": "A", "tests": ["N.FooTests.T"]}}, "fixtures": {"N.FooTests": 0}, "net_lists": {}})
        codes.append(run_main(["--all", "--no-cache"], {"A": moved_ns}, rsp_, state_["catalog"], fixtures=state_["fixtures"],
                              net_lists=state_["net_lists"], keep=keep)[0])
    expect(f"namespace moved ({'built' if rsp_ else 'no rsp'}): the old fixture is gone, not lost — two runs green", codes, [0, 0])
for catalog_, what in (({}, "an empty catalog"), ({"N.BarTests": {"asm": "A", "tests": ["N.BarTests.T"]}}, "the class renamed")):
    expect(f"namespace moved, control: {what} is green", run_main(["--all", "--no-cache"], {"A": moved_ns}, ["A"], catalog_)[0], 0)
# The class is in the namespace it is declared in: moved into a nested one (N { M { … } } is N.M), or into another block
# while a block of N stays in the file, the old N.FooTests is gone all the same.
nested = "namespace N\n{\n    namespace M\n    {\n        public class FooTests\n        {\n            [Test]\n            public void T() { }\n        }\n    }\n}\n"
blocks = moved_ns + "namespace N\n{\n    public class Helper { }\n}\n"
for text, what in ((nested, "into a nested namespace"), (blocks, "beside a block of N left in the file")):
    for rsp_ in (["A"], []):
        keep, codes = {}, []
        for _ in range(2):
            state_ = keep.get("state", {"catalog": {"N.FooTests": {"asm": "A", "tests": ["N.FooTests.T"]}}, "fixtures": {"N.FooTests": 0}, "net_lists": {}})
            codes.append(run_main(["--all", "--no-cache"], {"A": text}, rsp_, state_["catalog"], fixtures=state_["fixtures"],
                                  net_lists=state_["net_lists"], keep=keep)[0])
        expect(f"namespace moved {what} ({'built' if rsp_ else 'no rsp'}): the old fixture is gone — two runs green", codes, [0, 0])
keep = {}
code, _, _, output = run_main(["--all", "--net"], {"First": source("SameTests"), "Second": source("SameTests")},
                              ["First", "Second"], keep=keep, last_failed="test\tN.Unrelated.Case\n")
assert "N.Unrelated.Case" in keep["last_failed"]
expect("duplicate case names in separate assemblies fail before publishing .NET results",
       (code, all(word in keep["last_failed"] for word in ("N.SameTests.T", "First", "Second")), keep["state"]["fixtures"], keep["verdicts"]), (2, True, {}, {}))

# Separate runs can cache both assemblies even though the fixture catalog has room for just one owner.
duplicate_catalog = {"N.SameTests": {"asm": "First", "tests": ["N.SameTests.T"]}}
duplicate_keys = {f"key-{name}": dict(asm=name, at=1, failed=[], cases=1, names_hash=graph.digest(["N.SameTests.T"]))
                  for name in ("First", "Second")}
code, _, _, _ = run_main(["--all"], {"First": source("SameTests"), "Second": source("SameTests")},
                         ["First", "Second"], duplicate_catalog, verdicts=duplicate_keys, keep=keep)
expect("a cached fixture cannot mask a case in another assembly", (code, keep["last_failed"].startswith("ambiguous")), (2, True))

# A built assembly .NET listed whole is its list too: a catalog fixture that .NET did not list and Unity did not return
# (its class kept, its tests gone) is gone from it — out of the catalog, two runs green. A listing cut short is no list.
emptied = {"A": source("OldTests") + "namespace N\n{\n    public class FooTests\n    {\n    }\n}\n"}
emptied_catalog = {"N.OldTests": {"asm": "A", "tests": ["N.OldTests.T"]}, "N.FooTests": {"asm": "A", "tests": ["N.FooTests.T"]}}
keep, codes = {}, []
for _ in range(2):
    state_ = keep.get("state", {"catalog": emptied_catalog, "fixtures": {"N.OldTests": 2, "N.FooTests": 0}, "net_lists": {}})
    codes.append(run_main(["--all", "--no-cache"], emptied, ["A"], state_["catalog"], fixtures=state_["fixtures"], net_lists=state_["net_lists"], keep=keep)[0])
expect("a fixture neither .NET's full listing nor Unity has is gone, not lost: two runs green, out of the catalog",
       (codes, "N.FooTests" in keep["state"]["catalog"]), ([0, 0], False))
code = run_main(["--all", "--no-cache"], emptied, ["A"], emptied_catalog, fixtures={"N.OldTests": 2, "N.FooTests": 0}, crash={"A"}, keep=keep)[0]
expect("control: a .NET host that crashed listed no whole list — the fixture is lost, kept in the catalog",
       (code, "N.FooTests" in keep["state"]["catalog"]), (2, True))
with tempfile.TemporaryDirectory() as root:  # the check itself, which the harness's stubs (named by the same parse) cannot show
    open(f"{root}/A.cs", "w").write(nested)
    saved_repo, graph.prune.REPO = graph.prune.REPO, root
    here_ = graph.present_here({"A": {"dir": root}})
    expect("present_here: a class in a nested namespace is N.M's, not N's",
           [here_(fixture, {"asm": "A"}) for fixture in ("N.FooTests", "N.M.FooTests", "M.FooTests")], [False, True, False])
    open(f"{root}/A.cs", "w").write("namespace N\n{\n#if FOO\n    class X {\n#else\n    class Y {\n#endif\n    }\n    public class FooTests { }\n}\n")
    expect("present_here: braces that differ between #if branches leave the namespace unsure: the class counts in any",
           graph.present_here({"A": {"dir": root}})("Z.FooTests", {"asm": "A"}), True)
    graph.prune.REPO = saved_repo
code = run_main(["--all", "--no-cache"], {"A": ["namespace N { public class Other { } }\n", source("FooTests")]}, ["A"],
                {"N.FooTests": {"asm": "A", "tests": ["N.FooTests.T"]}}, fixtures={"N.FooTests": 0})[0]
expect("namespace, control: the class moved to another file of the assembly is here, green", code, 0)
# A catalog fixture of an assembly of ours this checkout lacks (deleted, another branch's) is not sent; a package's is.
code, _, unity, _ = run_main(["--all"], {"Old": None}, ["Old"],
                             old | {"N.GoneTests": {"asm": "Gone", "tests": ["N.GoneTests.T"]}, "N.PkgTests": {"asm": "Assembly-CSharp-Editor", "tests": ["N.PkgTests.T"]}})
sent = {test for _, names in unity for test in names}
expect("an assembly of ours not here: its names are not sent (--all stays green); a package's are", ("N.GoneTests.T" in sent, "N.PkgTests.T" in sent), (False, True))
# Any test attribute in the brackets makes a new assembly a test one: with another attribute, global::, …Attribute.
for attribute in ('[Category("Fast"), Test]', "[global::NUnit.Framework.Test]", "[TestAttribute]",
                  '[Category("Fast"),\n         Test]', '[Category("Fast")]\n        [Test]'):
    code, _, _, _ = run_main(["--all"], {"Old": None, "New": source("NewTests").replace("[Test]", attribute)}, ["Old"], old, red={"N.NewTests.T": "Failed"})
    expect(f"new test assembly with {attribute!r}: Unity runs it, its failure fails the run", code, 2)

# A test attribute by its full name, [NUnit.Framework.Test], makes a new assembly a test one too.
qualified = "namespace N\n{\n    public class QualTests\n    {\n        [NUnit.Framework.Test]\n        public void T() { }\n    }\n}\n"
code, _, calls, _ = run_main(["--all"], {"Old": None, "New": qualified}, ["Old"], old, red={"N.QualTests.T": "Failed"})
expect("new test assembly with [NUnit.Framework.Test]: Unity runs it whole, its failure fails the run", (code, whole_in(calls, "New")), (2, True))

# A test assembly the template compiled, loading a library new on the branch (no rsp): .NET cannot build the
# library, so Unity runs the tests — not red for good on a compile .NET cannot do.
code, ran, calls, _ = run_main(["--all"], {"Old": None, "Lib": "namespace N { public class Lib { } }\n", "UsesLib": None}, ["Old", "UsesLib"],
                               old | {"N.UsesLibTests": {"asm": "UsesLib", "tests": ["N.UsesLibTests.T"]}}, deps={"UsesLib": ["Lib"]})
expect("a test assembly that loads a library with no rsp goes to Unity whole, green when its tests pass", (code, ran, whole_in(calls, "UsesLib")), (0, ["Old"], True))

# Conservation: every fixture the run had to account for has a result or is told lost.
# (a) Old over a library new on the branch; a catalog fixture the parse does not see goes to Unity by name.
one_line = source("OldTests") + "namespace N { public class OneLineTests { [Test] public void T() { } } }\n"
lib = {"Old": one_line, "Lib": "namespace N { public class Lib { } }\n"}
lib_catalog = old | {"N.OneLineTests": {"asm": "Old", "tests": ["N.OneLineTests.T"]}}
for red, want in (({"N.OneLineTests.T": "Failed"}, 2), ({}, 0)):
    code, _, _, out = run_main(["--details", "--all"], lib, ["Old"], lib_catalog, red=red, deps={"Old": ["Lib"]}, unity_only={"N.OneLineTests.T": ("Old", "N.OneLineTests")})
    expect(f"lib: a catalog fixture the parse does not see runs in Unity by name ({'red' if red else 'green'})",
           (code, "  N.OneLineTests · 1 failed\n    T · 1 failed\n" in out if red else True), (want, True))
# (b) a learning run whose kit-unity ends 0 with no test in its XML: .NET's fixtures are not accounted for
code, _, _, out = run_main(["--all"], {"Old": None}, ["Old"], unity=fake_unity('<test-run></test-run>'))
expect("conservation: a learning run whose Unity returned no test fails the run, naming the fixture",
       (code, "not accounted for" in out and "N.OldTests" in out), (2, True))
# (c) a routing gap: route loses a fixture it should have sent
real_route = graph.route
graph.route = lambda *args, **kwargs: (lambda first, on_net: (first - {"N.BarTests.T"} if first is not None else None, on_net))(*real_route(*args, **kwargs))
code, _, _, out = run_main(["--all"], {"Old": source("OldTests") + source("BarTests")}, ["Old"],
                           old | {"N.BarTests": {"asm": "Old", "tests": ["N.BarTests.T"]}}, fixtures={"N.OldTests": 2})
graph.route = real_route
expect("conservation: a fixture the routing lost fails the run, by name", (code, "not accounted for" in out and "N.BarTests" in out), (2, True))
# (e) a run the check made red leaves no verdict: the next run, with the same gap, is red again, not 0 from the cache
bar = {"Old": source("OldTests") + source("BarTests")}
bar_catalog = old | {"N.BarTests": {"asm": "Old", "tests": ["N.BarTests.T"]}}
graph.route = lambda *args, **kwargs: (lambda first, on_net: (first - {"N.BarTests.T"} if first is not None else None, on_net))(*real_route(*args, **kwargs))
kept, codes_ = {}, []
for _ in range(2):
    code, _, _, _ = run_main(["--all"], bar, ["Old"], bar_catalog, verdicts=kept.get("verdicts", {}), fixtures={"N.OldTests": 2}, keep=kept)
    codes_.append(code)
graph.route = real_route
expect("conservation: a run with a gap writes no verdict, so the next one with the gap is red too", (codes_, "key-Old" in kept["verdicts"]), ([2, 2], False))
# (f) the gap leaves out its own assembly only: a cached assembly that fails now with the same inputs, in that run, is
# cached red — the next run, the gap gone, takes it from the cache red, not green
graph.route = lambda *args, **kwargs: (lambda first, on_net: (first - {"N.BarTests.T"} if first is not None else None, on_net))(*real_route(*args, **kwargs))
kept, codes_ = {}, []
for argv in (["--all", "--no-cache"], ["--all"]):
    code, _, _, _ = run_main(argv, bar | {"X": None}, ["Old", "X"], bar_catalog | {"N.XTests": {"asm": "X", "tests": ["N.XTests.T"]}},
                             verdicts=kept.get("verdicts", {"key-X": {"asm": "X", "at": 1, "failed": [], "cases": 1}}), red={"N.XTests.T": "Failed"},
                             fixtures={"N.OldTests": 2, "N.XTests": 2}, keep=kept)
    codes_.append(code)
    graph.route = real_route
expect("conservation: a gap in Old keeps no verdict of Old, but X's red one, so X stays red from the cache",
       (codes_, "key-Old" in kept["verdicts"], kept["verdicts"].get("key-X", {}).get("failed")), ([2, 2], True, ["N.XTests.T"]))
# a verdict that counted 0 cases is 0, not the catalog's count
with contextlib.redirect_stdout(io.StringIO()) as out:
    graph.summary({}, [], {"N.F": {"asm": "A", "tests": ["N.F.a", "N.F.b"]}}, {}, [], cached={"A": []}, cases={"A": 0})
expect("summary: a cached verdict of 0 cases counts 0", "✓ 0 tests" in out.getvalue(), True)
# a cached failure counts its cases as a fresh run does: a name two cases share, failed, is 2 tests either way
shared = {"N.F": {"asm": "A", "tests": ["N.F.T", "N.F.U", "N.F.V"], "copies": {"N.F.T": 2}}}
for catalog_, bad, what in ((shared, ["N.F.T"], "a name two cases share"), ({"N.F": {"asm": "A", "tests": ["N.F.T", "N.F.U", "N.F.V"]}}, ["N.F.T", "N.F.U"], "two names")):
    totals = []
    for kwargs in (dict(final={test: ("Failed" if test in bad else "Passed", "Unity") for test in catalog_["N.F"]["tests"]}),
                   dict(final={}, cached={"A": bad}, cases={"A": 3 + len(catalog_["N.F"].get("copies", {}))})):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            graph.summary(kwargs["final"], [], catalog_, {}, [], cached=kwargs.get("cached", {}), cases=kwargs.get("cases"))
        totals.append(re.search(r"✗ (\d+) tests", out.getvalue()).group(1))
    expect(f"summary: a cached failure counts as a fresh one ({what})", totals[0] == totals[1], True)

# (d) green: warm --all, a pattern, a learning run
for argv, catalog_ in ((["--all"], old), (["OldTests"], old), (["--all"], {})):
    code, _, _, out = run_main(argv, {"Old": None}, ["Old"], catalog_)
    expect(f"conservation: a clean run stays green ({' '.join(argv)}, {'warm' if catalog_ else 'learning'})", (code, "not accounted for" in out), (0, False))

# A byte of Unity's output that is no UTF-8 does not break the read: the learning run takes its results.
xml = ('<test-run><test-suite type="Assembly" name="Old.dll"><test-suite type="TestFixture" fullname="N.OldTests">'
       '<test-case fullname="N.OldTests.T" methodname="T" result="Passed" duration="0.1"/></test-suite></test-suite></test-run>')
code, _, _, out = run_main(["--all"], {"Old": None}, ["Old"],
                           unity=fake_unity(xml, output=b'log \xff\xfe line\n'))
expect("unity_run: a log line that is no UTF-8 is read on, the results taken", (code, "1 passed in Unity" in out), (0, True))

with (
    patch.multiple(graph, LIVE=True, NET={"done": 1, "total": 1}, RUN={}, say=print),
    patch.object(graph, "start_ticker"),
):
    sync = "sync   ✓ 1 file · 0s\n".encode()
    code, _, _, out = run_main(["--all"], {"Old": None}, ["Old"], unity=fake_unity(xml, output=sync))
expect("interactive results keep sync and verdict on the Unity row",
       (code, out.count("Unity group 1  · \033[36m1 passed · 1 file copied\033[0m"), "Sync mirror" in out), (0, 1, False))
expect("interactive results keep the .NET counts on the .NET row",
       (out.count(".NET           · \033[36m1/1 asm done · 1/1 passed\033[0m"), "Run .NET tests" in out), (1, False))

# A fixture whose OneTimeTearDown threw after its test passed: UTF ends 0, no failed test-case — the run is red all the same,
# and so is the next from the cache.
xml = ('<test-run><test-suite type="Assembly" name="Old.dll"><test-suite type="TestFixture" fullname="N.OldTests" result="Failed" site="TearDown">'
       '<test-case fullname="N.OldTests.T" methodname="T" result="Passed" duration="0.1"/></test-suite></test-suite></test-run>')
keep, codes = {}, []
for _ in range(2):
    state_ = keep.get("state", {"catalog": {}, "fixtures": {}, "net_lists": {}})
    codes.append(run_main(["--all"], {"Old": None}, ["Old"], state_["catalog"], fixtures=state_["fixtures"], net_lists=state_["net_lists"],
                          verdicts=keep.get("verdicts", {}), unity=fake_unity(xml), keep=keep)[0])
expect("a OneTimeTearDown failure in Unity fails the run, and the next from the cache", (codes, keep["verdicts"].get("key-Old", {}).get("failed")),
       ([2, 2], ["N.OldTests.T"]))

# A OneTimeSetUp that throws, as UTF writes it: the cases moved up under the fixture, each Failed (site Parent), their
# parametrized method an empty Failed suite (site Parent), and a NotRunnable assembly an empty Failed suite. Only the
# cases fail: 2, no N.F.M in the catalog, none of a DLL's path; fixed, the next run is green.
setup_xml = ('<test-run><test-suite type="Assembly" name="Old.dll"><test-suite type="TestFixture" fullname="N.F" result="Failed" site="SetUp">'
             '<test-suite type="ParameterizedMethod" fullname="N.F.M" result="Failed" site="Parent"></test-suite>'
             '<test-case fullname="N.F.M(1)" methodname="M" result="Failed" site="Parent" duration="0"/>'
             '<test-case fullname="N.F.M(2)" methodname="M" result="Failed" site="Parent" duration="0"/></test-suite></test-suite>'
             '<test-suite type="Assembly" name="/x/Broken.dll" result="Failed" site="SetUp"></test-suite></test-run>')
fixed_xml = ('<test-run><test-suite type="Assembly" name="Old.dll"><test-suite type="TestFixture" fullname="N.F">'
             '<test-suite type="ParameterizedMethod" fullname="N.F.M"><test-case fullname="N.F.M(1)" methodname="M" result="Passed" duration="0"/>'
             '<test-case fullname="N.F.M(2)" methodname="M" result="Passed" duration="0"/></test-suite></test-suite></test-suite></test-run>')
f_src = "namespace N\n{\n    public class F\n    {\n        [TestCase(1)]\n        [TestCase(2)]\n        public void M(int x) { }\n    }\n}\n"
keep, outs = {}, []
for xml_, code_ in ((setup_xml, 2), (fixed_xml, 0)):
    state_ = keep.get("state", {"catalog": {}, "fixtures": {}, "net_lists": {}})
    outs.append(run_main(["--all"], {"Old": f_src}, ["Old"], state_["catalog"], fixtures=state_["fixtures"], net_lists=state_["net_lists"],
                         unity=fake_unity(xml_, code_), keep=keep))
    if xml_ is setup_xml:
        catalog_after = set(keep["state"]["catalog"]) | {test for entry in keep["state"]["catalog"].values() for test in entry["tests"]}
expect("a OneTimeSetUp failure as UTF writes it: its 2 cases fail, no emptied suite or DLL path counts; fixed, green",
       (outs[0][0], "2 failed" in outs[0][3], "N.F.M" in catalog_after, any("Broken" in name for name in catalog_after), outs[1][0]), (2, True, False, False, 0))

# An Inconclusive test UTF 1.6 counts as failed (Unity ends 2, kit-unity --all is red): so is the run, and its verdict.
# And Unity ending 2 with no test failed in a whole XML is no clean run: 3, red, as kit-unity reads it.
inconclusive = ('<test-run><test-suite type="Assembly" name="Old.dll"><test-suite type="TestFixture" fullname="N.OldTests">'
                '<test-case fullname="N.OldTests.T" methodname="T" result="Inconclusive" duration="0.1"/></test-suite></test-suite></test-run>')
all_green = inconclusive.replace("Inconclusive", "Passed")
keep = {}
results_ = [run_main(["--all"], {"Old": None}, ["Old"], unity=fake_unity(xml_, 2),
                     keep=keep if xml_ is inconclusive else None) for xml_ in (inconclusive, all_green)]
expect("Inconclusive in Unity fails the run and its verdict; Unity ending 2 with nothing failed is a broken run",
       (results_[0][0], keep["verdicts"].get("key-Old", {}).get("failed"), results_[1][0], "kit-unity ended with 3" in results_[1][3]),
       (2, ["N.OldTests.T"], 2, True))

# A whole assembly's run that returns a catalog fixture as a failed suite with no test-case (Unity could not build it):
# a failure, not gone — red, and the fixture stays in the catalog.
xml = ('<test-run><test-suite type="Assembly" name="A.dll"><test-suite type="TestFixture" fullname="N.ATests">'
       '<test-case fullname="N.ATests.T" methodname="T" result="Passed" duration="0.1"/><test-case fullname="N.ATests.T" methodname="T" result="Passed" duration="0.1"/>'
       '</test-suite><test-suite type="TestFixture" fullname="N.BrokeTests" result="Failed" site="SetUp"></test-suite></test-suite></test-run>')
keep = {}
code = run_main(["--all", "--no-cache"], {"A": source("ATests") + source("BrokeTests")}, ["A"],
                shared_a | {"N.BrokeTests": {"asm": "A", "tests": ["N.BrokeTests.T"]}}, fixtures={"N.ATests": 0, "N.BrokeTests": 0},
                unity=fake_unity(xml, 2), keep=keep)[0]
expect("whole: a fixture back as an empty failed suite fails the run and stays in the catalog", (code, "N.BrokeTests" in keep["state"]["catalog"]), (2, True))

# A class kept with no test left, its fixture on .NET before: .NET does not list it, the second Unity run asks for its names,
# and kit-unity, picking nothing, ends 4 (filter matched nothing) — what was sent is told lost or gone below, so that 4
# is no broken run: the fixture is gone, three runs green.
keep, codes = {}, []
for _ in range(3):
    state_ = keep.get("state", {"catalog": emptied_catalog, "fixtures": {"N.OldTests": 2, "N.FooTests": 2}, "net_lists": {}})
    codes.append(run_main(["--all", "--no-cache"], emptied, ["A"], state_["catalog"], fixtures=state_["fixtures"], net_lists=state_["net_lists"],
                          unity=fake_unity('<test-run></test-run>', 4), keep=keep)[0])
expect("a fixture emptied on .NET: kit-unity' 4 for its names is no broken run — gone, three runs green",
       (codes, "N.FooTests" in keep["state"]["catalog"]), ([0, 0, 0], False))

# A run with a broken Unity run (3) writes no verdict — and keeps none it had of what it ran: a green one left from
# before would answer the next run with ✓. Alone, and beside a real failure of another assembly in the same run.
green = {"asm": "Old", "at": 1, "failed": [], "cases": 1}
def broken_unity(args, label):
    return 3, {}
keep, codes = {}, []
for argv in (["--all", "--no-cache"], ["--all"]):
    codes.append(run_main(argv, {"Old": None}, ["Old"], old, fixtures={"N.OldTests": 0}, unity=broken_unity,
                          verdicts=keep.get("verdicts", {"key-Old": green}), keep=keep)[0])
expect("a broken Unity run drops the green verdict of what it ran: the next run with the cache is red too", codes, [2, 2])
def half_broken(args, label):  # A's whole run breaks off, B's names come back with a real failure
    return (3, {}) if args[0] == "-a" else (2, {"N.BTests.T": ("Failed", "B", "N.BTests", 1.0, 1)})
keep, codes = {}, []
for argv in (["--all", "--no-cache"], ["--all"]):
    codes.append(run_main(argv, {"A": None, "B": None}, ["A", "B"], shared_a | {"N.BTests": {"asm": "B", "tests": ["N.BTests.T"]}},
                          fixtures={"N.ATests": 0, "N.BTests": 0}, unity=half_broken,
                          verdicts=keep.get("verdicts", {"key-A": green | {"asm": "A"}, "key-B": green | {"asm": "B"}}), keep=keep)[0])
expect("a broken run beside a real failure: neither green verdict is kept, the next run is red", codes, [2, 2])

# A reader exception stops the exact native child before propagating; a numeric PID may outlive its Windows handle.
with tempfile.TemporaryDirectory() as root:
    fake_path = f"{root}/kit-unity"
    open(fake_path, "w", encoding="utf-8").write(
        "#!/usr/bin/env python3\nimport time\n"
        + "print('boom', flush=True)\ntime.sleep(30)\n")
    saved_run = (graph.HERE, graph.phases_of, graph.OUT, graph.subprocess.Popen)
    graph.HERE, graph.OUT = root, root
    graph.phases_of = lambda line: (_ for _ in ()).throw(RuntimeError("read broke")) if "boom" in line else {}
    children = []
    def capture_child(*args, **kwargs):
        child = saved_run[3](*args, **kwargs)
        children.append(child)
        return child
    graph.subprocess.Popen = capture_child
    error = None
    try:
        graph.unity_run(["--all"], "t")
    except RuntimeError as raised:
        error = str(raised)
    finally:
        graph.HERE, graph.phases_of, graph.OUT, graph.subprocess.Popen = saved_run
    expect("unity_run: one owned child was started", len(children), 1)
    for child in children:
        try:
            child.wait(timeout=5)
            stopped = child.returncode is not None
        except subprocess.TimeoutExpired:
            stopped = False
        expect("unity_run: a read that breaks stops its original child before it raises", (error, stopped), ("read broke", True))
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)
        if child.stdout:
            child.stdout.close()

# Every name typed picked something: a typo in the second of two names is not a ✓ of the first (4, named).
cached_old = {"key-Old": {"asm": "Old", "at": 1, "failed": [], "cases": 1}}
for argv, verdicts_, want in ((["OldTests.T", "BarTests.Uu"], {}, 4), (["OldTests.T", "BarTests.Uu"], cached_old, 4),
                              (["--net", "OldTests.T", "BarTests.Uu"], {}, 4), (["OldTests.T", "N.OldTests"], {}, 0)):
    code, _, _, out = run_main(argv, {"Old": None}, ["Old"], old, verdicts=verdicts_)
    expect(f"names: each must pick a test ({' '.join(argv)}{', cached' if verdicts_ else ''})",
           (code, "matched nothing here · BarTests.Uu" in out), (want, want == 4))

# A branch that changed an asset (a .json a test reads) and no code: the test assemblies whose code reads files
# or assets run; the others do not.
loader = "namespace N\n{\n    public class LoaderTests\n    {\n        [Test]\n        public void T() { System.IO.File.ReadAllText(\"x\"); }\n    }\n}\n"
code, ran, _, _ = run_main([], {"Old": None, "Loader": loader}, ["Old", "Loader"], old | {"N.LoaderTests": {"asm": "Loader", "tests": ["N.LoaderTests.T"]}},
                           branch=[], changed=["Assets/Game/Loader/Data/config.json", "Assets/Game/Old/Notes.md"])
expect("branch with an asset changed and no code: the tests that read files run, the others not", (code, ran), (0, ["Loader"]))

for selector in (["affected", "--transitive"], ["--code-only"]):
    code, ran, _, _ = run_main(selector, {"Old": None, "Loader": loader}, ["Old", "Loader"],
                               old | {"N.LoaderTests": {"asm": "Loader", "tests": ["N.LoaderTests.T"]}},
                               branch=["Old"], changed=["Assets/Game/Old/Old.cs", "Assets/Game/Loader/Data/config.json"])
    expect(f"{selector} keeps code-affected tests and ignores asset expansion", (code, ran), (0, ["Old"]))

for options, expected_assemblies in (([], ["Direct", "Old"]), (["--direct"], ["Direct", "Old"]),
                                     (["--transitive"], ["Direct", "Indirect", "Old"])):
    sources = {"Old": None, "Direct": None, "Indirect": None, "Loader": loader}
    catalog = {f"N.{name}Tests": {"asm": name, "tests": [f"N.{name}Tests.T"]} for name in sources}
    with patch.multiple(graph.prune, OURS={}, DEPS={},
                        branch_changes=lambda base: ([f"{graph.prune.REPO}/src/Old/Old.cs", "Assets/config.json"], "branch")):
        code, ran, calls, output = run_main(["affected", "--plan", "--json", *options], sources, list(sources), catalog,
                                           deps={"Direct": ["Old"], "Indirect": ["Direct"]})
    plan = json.loads(output)
    expect(f"affected {options} plans only the selected assemblies",
           (code, ran, calls, [item["name"] for item in plan["assemblies"]]), (0, [], [], expected_assemblies))
    expect("affected estimate follows selected assemblies", plan["counts"].get("estimated_tests"), len(expected_assemblies))

with patch.multiple(graph.prune, OURS={}, DEPS={},
                    branch_changes=lambda base: ([f"{graph.prune.REPO}/src/Old/Old.cs"], "branch")):
    sources = {"Old": [source("OldTests"), source("OtherTests")], "Direct": None}
    catalog = old | {"N.OtherTests": {"asm": "Old", "tests": ["N.OtherTests.T"]},
                     "N.DirectTests": {"asm": "Direct", "tests": ["N.DirectTests.T"]}}
    with patch("kit_types.pick", return_value={"Old": ["N.OldTests"]}):
        code, ran, calls, output = run_main(["quick", "--plan", "--json"], sources, list(sources),
                                            catalog, deps={"Direct": ["Old"]})
        expect("type plan names selected fixtures", (code, ran, calls, json.loads(output)["scope"]["fixtures"]),
               (0, [], [], ["N.OldTests"]))
        expect("quick estimate excludes unrelated fixtures", json.loads(output)["counts"].get("estimated_tests"), 1)
        code, _, calls, _ = run_main(["quick"], sources, list(sources), catalog,
                                     deps={"Direct": ["Old"]}, ignore="N.OtherTests\n")
        expect("type selection restricts Unity discovery", (code, calls), (0, [("-a Old", ["N.OldTests.T"])]))
    with patch("kit_types.pick", side_effect=OSError("no dotnet")):
        code, _, _, output = run_main(["quick", "--plan", "--json"], sources, list(sources),
                                      catalog, deps={"Direct": ["Old"]})
        plan = json.loads(output)
        expect("unavailable type analysis falls back visibly", (code, "fallback" in plan["scope"]["label"],
               [item["name"] for item in plan["assemblies"]]), (0, True, ["Direct", "Old"]))
        expect("quick fallback estimates whole assemblies", plan["counts"].get("estimated_tests"), 3)

# All from the cache: a name pattern that picks only a fixture not here (another branch's) matched nothing: 4.
code, _, _, _ = run_main(["N.RemovedTests"], {"Old": None}, ["Old"], old | {"N.RemovedTests": {"asm": "Old", "tests": ["N.RemovedTests.T"]}},
                         verdicts={"key-Old": {"asm": "Old", "at": 1, "failed": [], "cases": 1}})
expect("cache: a pattern that picks only a fixture not here is no test matched, not 1 cached", code, 4)

# A learning run (no catalog) whose Unity run broke off — its thread threw, or Unity died writing the XML —
# has no result from Unity: not a clean ✓ of 0 tests.
def throws(args, label):
    raise RuntimeError("unity_xml: not well-formed")
code, _, _, _ = run_main(["--all"], {"Old": None}, ["Old"], unity=throws)
expect("learning run: a Unity thread that threw fails the run", code, 2)
code, _, _, out = run_main(["--all"], {"Old": None}, ["Old"], unity=fake_unity('<test-run><test-suite', 3))
expect("learning run: a broken results XML (Unity died writing it) fails the run, as code 3", (code, "kit-unity ended with 3" in out), (2, True))

learned = old | {"N.NewTests": {"asm": "New", "tests": ["N.NewTests.T"]}}
code, _, unity, _ = run_main([], {"Old": None, "New": None}, ["Old"], learned, red={"N.NewTests.T": "Failed"}, branch=["New"])
expect("new test assembly Unity has run before (in the catalog): the branch's scope runs it whole, not twice",
       (code, sum(whole_in([call], "New") for call in unity), sum(args == "--names" and "N.NewTests.T" in names for args, names in unity)),
       (2, 1, 1))  # whole once, then its failure retried by name
# a new [TestCase] on a method the catalog knows: the parse knows the method, not the case — by prefix, the case runs
cases_src = source("NewTests").replace("[Test]\n        public void T() { }", "[TestCase(1)]\n        [TestCase(2)]\n        public void T(int x) { }")
code, _, _, _ = run_main([], {"Old": None, "New": cases_src}, ["Old"], old | {"N.NewTests": {"asm": "New", "tests": ["N.NewTests.T(1)"]}},
                         red={"N.NewTests.T(2)": "Failed"}, branch=["New"], unity_only={"N.NewTests.T(1)": ("New", "N.NewTests"), "N.NewTests.T(2)": ("New", "N.NewTests")})
expect("an assembly only Unity builds, a new failing [TestCase] on a known method: it runs, the run is red", code, 2)
# a method the catalog lacks: the assembly whole, so the new method runs
grown = "namespace N\n{\n    public class NewTests\n    {\n        [Test]\n        public void T() { }\n\n        [Test]\n        public void U() { }\n    }\n}\n"
code, _, unity, _ = run_main([], {"Old": None, "New": grown}, ["Old"], learned, red={"N.NewTests.U": "Failed"}, branch=["New"])
expect("an assembly only Unity builds, a method the catalog lacks: it runs whole, the new method runs",
       (code, sum(whole_in([call], "New") for call in unity), any("N.NewTests.U" in names for _, names in unity)), (2, 1, True))
code, _, _, out = run_main(["--details", "--all"], {"Old": None, "New": "// [Test] to come\n"}, ["Old"], old)
expect("new test assembly with a test attribute and no fixture found: Unity runs it whole, nothing comes back — the run fails and names it",
       (code, "New" in out and "no test came back" in out), (2, True))

# Under a name pattern no verdict is written — but a canary that fails now with the inputs it passed with (confirmed) drops
# its green one, as does a canary whose Unity run broke off: else the next --all answers ✓ from the cache.
for unity_, what in ((None, "that fails now (confirmed)"), (broken_unity, "whose Unity run broke off")):
    keep, codes = {}, []
    for argv, canary_ in ((["Tests"], {"Old"}), (["--all"], ())):
        codes.append(run_main(argv, {"Old": None}, ["Old"], old, red={"N.OldTests.T": "Failed"}, unity=unity_,
                              verdicts=keep.get("verdicts", {"key-Old": green}), canary=canary_, keep=keep)[0])
    expect(f"under a pattern, a canary {what}: its green verdict dropped, the next --all is red too", codes, [2, 2])

# --net: a host that crashed or hung outside a test (between fixtures, in a OneTimeTearDown), every listed test passed,
# leaves its assembly unsure — all of it goes to the Unity tail and the run is red, as the full mode sends it to Unity.
code, _, _, out = run_main(["--net", "--all"], {"A": source("ATests") + source("BTests"), "C": None}, ["A", "C"], crash={"A"})
expect("--net: a host that crashed outside a test: its assembly's 2 tests to the Unity tail, red; C stays on .NET",
       (code, "Unity tail · 2 tests" in out, "1/3 passed on .NET" in out), (2, True, True))

# A changed fixture (a new method .NET lists) in an assembly whose whole run costs more than a regex on its changed
# fixtures goes to the second Unity run by prefix; in a cheap one, the assembly runs whole. Both new tests run, nothing is
# lost, and the new failing one fails the run.
two = "namespace N\n{\n    public class ATests\n    {\n        [Test]\n        public void T() { }\n\n        [Test]\n        public void U() { }\n    }\n}\n"
priced = {"N.ATests": {"asm": "A", "tests": ["N.ATests.T"], "sec": 1}, "N.HeavyTests": {"asm": "A", "tests": ["N.HeavyTests.T"], "sec": 300},
          "N.BTests": {"asm": "B", "tests": ["N.BTests.T"], "sec": 1}}
for red_, want in (({}, 0), ({"N.ATests.U": "Failed"}, 2)):
    code, _, calls, out = run_main(["--all", "--no-cache"], {"A": [two, source("HeavyTests")], "B": two.replace("ATests", "BTests")}, ["A", "B"], priced,
                                   fixtures={"N.ATests": 1, "N.HeavyTests": 2, "N.BTests": 1},
                                   net_lists={"N.ATests": {"T": 1}, "N.BTests": {"T": 1}}, red=red_)
    by_prefix_ = [names for kind, names in calls if kind not in ("--names", "--all") and not kind.startswith("-a ")]
    expect(f"second run: the expensive assembly's changed fixture by prefix, the cheap one whole, nothing lost ({'red' if red_ else 'green'})",
           (code, any("N.ATests.U" in names for names in by_prefix_), whole_in(calls, "A"), whole_in(calls, "B"),
            "not run there" in out or "not accounted" in out), (want, True, False, True, False))

# The second Unity wave does not wait for the whole first one: planned from the first wave's plan once .NET is done, it
# takes the first mirror the first wave lets go — here the short slot's, while the long one still runs — and never opens
# more editors than the pool (two here) at once.
import threading, time
waves = {"N.LongTests": {"asm": "Long", "tests": ["N.LongTests.T"], "sec": 100},
         "N.ShortTests": {"asm": "Short", "tests": ["N.ShortTests.T"], "sec": 100},
         "N.NewTests": {"asm": "New", "tests": ["N.NewTests.T"], "sec": 1}}
spans, open_now, most = {}, [0], [0]
lock_ = threading.Lock()

def timed_unity(args, label):
    with lock_:
        open_now[0] += 1
        most[0] = max(most[0], open_now[0])
    began = time.time()
    names = open(args[1]).read().split() if args[0] == "--names" else \
        [test for entry in waves.values() if entry["asm"] in args[1].split(",") for test in entry["tests"]] + (["N.NewTests.U"] if "New" in args[1] else []) \
        if args[0] == "-a" else ["N.NewTests.T", "N.NewTests.U"]
    time.sleep(1.0 if any("Long" in name for name in names) else 0.05)
    with lock_:
        open_now[0] -= 1
    spans[label] = (began, time.time())
    return 0, {name: ("Passed", name.split(".")[1][:-5], name.rsplit(".", 1)[0], 0.01, 1) for name in names}

with_new = "namespace N\n{\n    public class NewTests\n    {\n        [Test]\n        public void T() { }\n\n        [Test]\n        public void U() { }\n    }\n}\n"
code, _, _, out = run_main(["--all", "--no-cache"], {"Long": None, "Short": None, "New": with_new}, ["Long", "Short", "New"], waves,
                           fixtures={"N.LongTests": 0, "N.ShortTests": 0, "N.NewTests": 1}, net_lists={"N.NewTests": {"T": 1}},
                           unity=timed_unity, mirrors=2)
first_long = max((span for label, span in spans.items() if label.startswith("1")), key=lambda span: span[1] - span[0])
second = [span for label, span in spans.items() if label.startswith("2")]
expect("second wave: starts on the mirror the first wave's short slot let go, before its long slot ends; two editors at most",
       (code, len(second), bool(second) and second[0][0] < first_long[1], most[0]), (0, 1, True, 2))

# A crash mark holds until the assembly's code or the host changes: a host fixed since gets the assembly a new try.
with tempfile.TemporaryDirectory() as root:
    open(f"{root}/A.cs", "w").write("class A { }")
    saved_host, saved_own, hashes = graph.HOST, graph.prune.own_sources, []
    graph.prune.own_sources = lambda folder: [f"{root}/A.cs"]
    for text in ("the old host", "the old host", "a new host"):
        graph.HOST = text
        hashes.append(graph.sources_hash({"A": {"dir": root}}, "A"))
    graph.HOST, graph.prune.own_sources = saved_host, saved_own
expect("crash mark: the same code and host keep it, a new host lifts it", (hashes[0] == hashes[1], hashes[1] == hashes[2]), (True, False))

# --net: the tail tells which engine methods hold its native-code tests, by the method the host names
graph.T0 = graph.time.time()
with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
    graph.OUT = root
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        graph.net_summary({"N.A.T": "N.A", "N.A.U": "N.A", "N.B.T": "N.B", "N.C.T": "N.C", "N.D.T": "N.D"},
                          {"N.A.T": "Failed", "N.A.U": "Failed", "N.B.T": "Failed", "N.C.T": "Passed", "N.D.T": "Failed"},
                          {"N.A.T": "SecurityException : ECall methods must be packaged into a system module. · at UnityEngine.Quaternion.Euler",
                           "N.A.U": "SecurityException : ECall methods must be packaged into a system module. · at UnityEngine.Quaternion.Euler",
                           "N.B.T": "SecurityException : ECall methods must be packaged into a system module. · at UnityEngine.Debug.Log",
                           "N.D.T": "SecurityException : ECall methods must be packaged into a system module. · at Zenject.DiContainer.Resolve"}, {})
expect("--net: native code by engine method, most first", [line for line in out.getvalue().splitlines() if line.startswith("native code by")],
       ["native code by engine method · Quaternion.Euler 2 · Debug.Log 1 · Zenject.DiContainer.Resolve 1"])

# A crash with a test in flight is pinned on that test's fixture: the host holds it out (Unity runs it), the batch is clean
# again, and the other fixtures earn their two clean passes and go to .NET. A crash with no test in flight marks the
# assembly, as before; a change of the code lifts a pinned mark.
pair = [source("ATests"), source("BTests")]
pair_catalog = {"N.ATests": {"asm": "X", "tests": ["N.ATests.T"], "sec": 1}, "N.BTests": {"asm": "X", "tests": ["N.BTests.T"], "sec": 1}}
keep, codes, b_in_unity, held_after = {}, [], [], []
for crash_ in ({"X": "N.ATests.T"}, (), (), ()):
    state_ = keep.get("state", {"catalog": pair_catalog, "fixtures": {"N.ATests": 0, "N.BTests": 0}, "net_lists": {}})
    code, _, calls, _ = run_main(["--all", "--no-cache"], {"X": pair}, ["X"], state_["catalog"], fixtures=state_["fixtures"],
                                 net_lists=state_["net_lists"], more={key: state_[key] for key in ("assemblies", "held") if key in state_},
                                 red={"N.ATests.T": "Failed"}, crash=crash_, keep=keep)
    codes.append(code)
    b_in_unity.append(any("N.BTests.T" in names for _, names in calls))
    held_after.append((sorted(keep["state"]["held"]), "X" in keep["state"]["assemblies"]))
expect("pinned crash: A held for Unity (red there every run), B clean from run 2, on .NET from run 4",
       (codes, b_in_unity, held_after[0], held_after[-1]), ([2, 2, 2, 2], [True, True, True, False], (["N.ATests"], False), (["N.ATests"], False)))
keep = {}
run_main(["--all", "--no-cache"], {"X": pair}, ["X"], pair_catalog, crash={"X": None}, keep=keep)
expect("a crash with no test in flight marks the assembly", (sorted(keep["state"]["held"]), "X" in keep["state"]["assemblies"]), ([], True))
keep = {}
run_main(["--all", "--no-cache"], {"X": pair}, ["X"], pair_catalog, crash={"X": "N.ATests.T"}, keep=keep)
run_main(["--all", "--no-cache"], {"X": [pair[0] + "// changed\n", pair[1]]}, ["X"], keep["state"]["catalog"], more={"held": keep["state"]["held"]}, keep=keep)
expect("a change of the assembly's code lifts a pinned mark", sorted(keep["state"]["held"]), [])
# pins that pile up over runs (a crash pinned on the wrong fixture, the real one next time): more than HOLD_MAX held in
# one assembly mark it whole
four = [source(f"{letter}Tests") for letter in "ABCD"]
four_catalog = {f"N.{letter}Tests": {"asm": "X", "tests": [f"N.{letter}Tests.T"], "sec": 1} for letter in "ABCD"}
keep = {}
for letter in "ABCD":
    state_ = keep.get("state", {"catalog": four_catalog, "fixtures": {}, "net_lists": {}})
    run_main(["--all", "--no-cache"], {"X": four}, ["X"], state_["catalog"], fixtures=state_["fixtures"], net_lists=state_["net_lists"],
             more={key: state_[key] for key in ("assemblies", "held") if key in state_}, crash={"X": f"N.{letter}Tests.T"}, keep=keep)
expect("more than HOLD_MAX fixtures held over runs mark the assembly", "X" in keep["state"]["assemblies"], True)

# Parity: a fixture red in Unity and green on .NET earns no streak — it stays in Unity, red, run after run; once green in
# Unity, two passes take it to .NET.
keep, codes, in_unity = {}, [], []
for unity_red_ in [{"N.OldTests.T": "Failed"}] * 3 + [{}] * 3:
    state_ = keep.get("state", {"catalog": old, "fixtures": {"N.OldTests": 0}, "net_lists": {}})
    code, _, calls, _ = run_main(["--all", "--no-cache"], {"Old": None}, ["Old"], state_["catalog"], fixtures=state_["fixtures"],
                                 net_lists=state_["net_lists"], unity_red=unity_red_, keep=keep)
    codes.append(code)
    in_unity.append(any("N.OldTests.T" in names for _, names in calls))
expect("parity: red in Unity, green on .NET — stays in Unity three runs; green there, on .NET after two passes",
       (codes, in_unity), ([2, 2, 2, 0, 0, 0], [True, True, True, True, True, False]))

# A new passing method is accepted once after a green streak, then forced through Unity on the next --all.
provisional_catalog = {"N.OldTests": {"asm": "Old", "tests": ["N.OldTests.T"]}}
provisional_source = "namespace N\n{\n    public class OldTests\n    {\n        [Test]\n        public void T() { }\n\n        [Test]\n        public void New() { }\n    }\n}\n"
keep = {}
code, _, calls, out = run_main(["--all", "--no-cache"], {"Old": provisional_source}, ["Old"], provisional_catalog,
                               fixtures={"N.OldTests": 2}, net_lists={"N.OldTests": {"T": 1}}, keep=keep)
expect("provisional: a new passing method avoids Unity once and is counted in the summary",
       (code, calls, "1 provisional .NET" in out, keep["state"].get("provisional")),
       (0, [], True, {"N.OldTests": ["N.OldTests.New"]}))
code, _, calls, _ = run_main(["--all", "--no-cache"], {"Old": provisional_source}, ["Old"], provisional_catalog,
                             fixtures={"N.OldTests": 2}, net_lists={"N.OldTests": {"T": 1}},
                             red={"N.OldTests.New": "Failed"})
expect("provisional: a new method that fails on .NET still runs and fails in Unity", (code, any("N.OldTests.New" in names for _, names in calls)), (2, True))
code, _, calls, out = run_main(["--all", "--no-cache"], {"Old": provisional_source}, ["Old"], keep["state"]["catalog"],
                               fixtures=keep["state"]["fixtures"], net_lists=keep["state"]["net_lists"],
                               more={"provisional": keep["state"]["provisional"]}, keep=keep)
expect("provisional: the following --all confirms in Unity and clears its pending marker",
       (code, any("N.OldTests.New" in names for _, names in calls), keep["state"].get("provisional")),
       (0, True, {}))

# The test side, whose InitializeOnLoad hooks the host runs: UNITY_INCLUDE_TESTS (a test utility), or the runner and a test;
# not an editor assembly that references the runner for its tools and holds no test (Company.Editor's bootstraps).
with tempfile.TemporaryDirectory() as root:
    side_info = {}
    for name, asmdef, text in (("Util", {"defineConstraints": ["UNITY_INCLUDE_TESTS"]}, "class R3SubstituteDefaults { }"),
                               ("Some.Tests", {"references": ["GUID:0acc523941302664db1f4e527237feb3"]}, "class T { [Test] public void A() { } }"),
                               ("Editor", {"references": ["UnityEditor.TestRunner"]}, "class AiUnityBridge { }"),
                               ("Prod", {}, "class Bootstrap { }")):
        os.makedirs(f"{root}/{name}")
        open(f"{root}/{name}/{name}.cs", "w").write(text)
        side_info[name] = {"dir": f"{root}/{name}", "d": asmdef}
    saved_dag, graph.prune.DAG = graph.prune.DAG, root
    saved_repo, graph.prune.REPO = graph.prune.REPO, root
    expect("test side: the utility and the test assembly, not the editor tools or production", graph.test_side(side_info), ["Some.Tests", "Util"])
    side_info["Some.Tests"]["d"] = {"includePlatforms": ["Editor"]}
    for separator in ("/", "\\"):
        ref = separator.join(("Library", "PackageCache", "nunit.framework.dll"))
        Path(root, "Some.Tests.rsp").write_text(f'-r:"{ref}"\n')
        assert graph.edit_mode_tests(side_info) == ["Some.Tests"]
        assert graph.test_side(side_info) == ["Some.Tests", "Util"]
        assert graph.nunit_reference(Path(root, "Some.Tests.rsp")) == "Library/PackageCache/nunit.framework.dll"
    graph.prune.DAG, graph.prune.REPO = saved_dag, saved_repo

# A mirror let go mid-run starts another slot; no free mirror or critical memory keeps it serial.
import threading, time
with tempfile.TemporaryDirectory() as root:
    saved = {name: getattr(graph, name) for name in ("OUT", "pool_size", "free_mirrors", "pressure", "unity_run", "LATE_POLL", "say", "others_waiting")}
    graph.OUT = root
    two = {"N.A": {"tests": ["N.A.T"], "sec": 100}, "N.B": {"tests": ["N.B.T"], "sec": 100}}  # worth two editors

    def queued(free_during_run, level=1):
        first_started, second_started, polled_twice = threading.Event(), threading.Event(), threading.Event()
        first_finished = threading.Event()
        overlap, polls = [], []
        graph.pool_size, graph.LATE_POLL, graph.say = (lambda: 2), 0.02, (lambda line: None)
        graph.others_waiting = lambda: 0  # queue fairness has its own isolated marker fixture below
        graph.pressure = lambda: (level, 50)
        def free_mirrors():
            if first_started.is_set():
                polls.append(1)
                if len(polls) >= 2:
                    polled_twice.set()  # the previous late-worker decision completed while the first run was held
                return int(free_during_run), 3
            return 0, 3
        graph.free_mirrors = free_mirrors

        def unity_run(args, label):
            if label == "1.1":
                first_started.set()
                ready = second_started if free_during_run and level == 1 else polled_twice
                assert ready.wait(5), "scheduler did not make its expected late-slot decision"
                first_finished.set()
            else:
                overlap.append(not first_finished.is_set())
                second_started.set()
            return 0, {name: ("Passed", "A", name.rsplit(".", 1)[0], 0.1, 1) for name in open(args[1]).read().split()}
        graph.unity_run = unity_run
        codes, found, whole = graph.unity_side_by_side({"N.A.T", "N.B.T"}, two, "1")
        return overlap[0], (sorted(codes), found, whole)
    freed, never, critical = queued(True), queued(False), queued(True, level=4)
    for name, value in saved.items():
        setattr(graph, name, value)
expect("mirrors: the second slot starts on a mirror let go mid-run; with none let go, or critical memory, it waits for the first",
       (freed[0], never[0], critical[0], freed[1] == never[1] == critical[1]), (True, False, False, True))

# --failed: a run leaves its failures — on .NET's side and Unity's — in the checkout; --failed reruns exactly those, each
# where it runs fastest, and leaves what still fails; fixed, the list is empty; an empty list is exit 4; a compile error
# with no test to rerun is no green.
three = {"N.OldTests": {"asm": "Old", "tests": ["N.OldTests.T"]}, "N.NewTests": {"asm": "New", "tests": ["N.NewTests.T"]},
         "N.MidTests": {"asm": "Mid", "tests": ["N.MidTests.T"]}}
sources3 = {"Old": None, "New": None, "Mid": None}
keep = {}
code1 = run_main(["--all", "--no-cache"], sources3, list(sources3), three, fixtures={"N.OldTests": 2, "N.NewTests": 0, "N.MidTests": 2},
                 red={"N.OldTests.T": "Failed"}, unity_red={"N.NewTests.T": "Failed"}, keep=keep)[0]
listed1 = sorted(keep["last_failed"].splitlines())
code2, ran2, calls2, _ = run_main(["--failed"], sources3, list(sources3), keep["state"]["catalog"], fixtures=keep["state"]["fixtures"],
                                  net_lists=keep["state"]["net_lists"], red={"N.OldTests.T": "Failed"}, last_failed=keep["last_failed"], keep=keep)
unity2 = sorted({name for _, names in calls2 for name in names})
listed2 = sorted(keep["last_failed"].splitlines())
code3 = run_main(["--failed"], sources3, list(sources3), keep["state"]["catalog"], fixtures=keep["state"]["fixtures"],
                 net_lists=keep["state"]["net_lists"], last_failed=keep["last_failed"], keep=keep)[0]
expect("--failed: the run's failures recorded; --failed reruns those, not Mid; what still fails stays; fixed, the list is empty",
       (code1, listed1, code2, "Mid" in ran2 or "N.MidTests.T" in unity2, listed2, code3, keep["last_failed"]),
       (2, ["test\tN.NewTests.T", "test\tN.OldTests.T"], 2, False, ["test\tN.OldTests.T"], 0, ""))
code, _, _, out = run_main(["--failed"], sources3, list(sources3), three, last_failed="")
expect("--failed: nothing recorded is exit 4, said so", (code, "no failures recorded" in out), (4, True))
code, _, _, out = run_main(["--failed"], sources3, list(sources3), three, last_failed="compile\tNew\n")
expect("--failed: a compile error with no test to rerun is red, and points at kit-test", (code, "compile" in out.splitlines()[-1]), (2, True))

# A mirror let go goes first to a run waiting with none (another kit-unity or kit-test run's first slot: its wait
# mark): the second slot yields while a live mark of another run is there; our own mark, or one whose process is
# gone, does not hold it back (the dead one is removed).
import subprocess as sp
with tempfile.TemporaryDirectory() as root:
    saved = {name: getattr(graph, name) for name in ("OUT", "pool_size", "free_mirrors", "pressure", "unity_run", "LATE_POLL", "say")}
    saved_env = {key: os.environ.get(key) for key in ("UT_MIRROR", "GT_RUN_ID")}
    graph.OUT, os.environ["UT_MIRROR"], os.environ["GT_RUN_ID"] = root, f"{root}/pool/m", "ours"
    marks = f"{root}/pool/.waiting"
    os.makedirs(marks)
    two = {"N.A": {"tests": ["N.A.T"], "sec": 100}, "N.B": {"tests": ["N.B.T"], "sec": 100}}  # worth two editors
    said = []

    def second_start(mark=None, gone_at=None):
        start, spans = time.time(), []
        graph.pool_size, graph.LATE_POLL, graph.say = (lambda: 2), 0.02, said.append
        graph.free_mirrors, graph.pressure = (lambda: (int(time.time() - start >= 0.1), 3)), (lambda: (1, 50))
        sleeper = sp.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
        if mark:
            open(f"{marks}/{sleeper.pid if mark != 'dead' else 999999}", "w").write("ours\n" if mark == "own" else "theirs\n")
        if gone_at:
            threading.Timer(gone_at, lambda: [os.remove(f"{marks}/{name}") for name in os.listdir(marks)]).start()

        def unity_run(args, label):
            began = time.time() - start
            time.sleep(0.6)
            spans.append(began)
            return 0, {name: ("Passed", "A", name.rsplit(".", 1)[0], 0.1, 1) for name in open(args[1]).read().split()}
        graph.unity_run = unity_run
        graph.unity_side_by_side({"N.A.T", "N.B.T"}, two, "1")
        sleeper.kill()
        sleeper.wait()
        for name in os.listdir(marks):
            os.remove(f"{marks}/{name}")
        return sorted(spans)[1]
    foreign, own, dead = second_start("theirs", gone_at=0.35), second_start("own"), second_start("dead")
    for name, value in saved.items():
        setattr(graph, name, value)
    for key, value in saved_env.items():
        os.environ.pop(key, None) if value is None else os.environ.__setitem__(key, value)
expect("mirrors: a live wait mark of another run holds the second slot back till it goes; ours and a dead one's do not",
       (0.35 <= foreign < 0.6, own < 0.3, dead < 0.3, sum("a waiting run takes it first" in line for line in said)), (True, True, True, 1))
expect("mirrors: a slot looks for a let-go mirror every second or two (a look costs ~30 ms), not every five", saved["LATE_POLL"] <= 2, True)

# A few tests do not take a second editor: one more is worth a start (STARTUP) of tests — six failures rerun go in one
# run, the long lists as before. And --failed does not retry what fails again; a plain run does.
six = {f"N.F{i}": {"tests": [f"N.F{i}.T"], "sec": 2} for i in range(6)}
long_ = {f"N.L{i}": {"tests": [f"N.L{i}.T"], "sec": 100} for i in range(6)}
wide = {f"N.W{i}": {"tests": [f"N.W{i}.T{j}" for j in range(30)], "sec": 0.3} for i in range(100)}  # a branch's scope: 3000 quick tests
expect("worth: six short tests one editor; six long ones, or thousands of quick ones, more",
       (graph.worth([f"N.F{i}.T" for i in range(6)], six), graph.worth([f"N.L{i}.T" for i in range(6)], long_) >= 2,
        graph.worth([test for entry in wide.values() for test in entry["tests"]], wide) >= 2), (1, True, True))
# By regex and by name are two Unity runs, each its own start: a pair of fixtures by prefix and a few quick names are
# worth two editors, side by side, not one chaining the second behind the first (30 s of a measured mixed run).
quick = {f"N.Q{i}": {"tests": [f"N.Q{i}.T"], "sec": 0.1} for i in range(7)}
mixed = graph.plan_side_by_side([f"N.Q{i}.T" for i in range(7)], quick, {"N.P": ["N.P.T"]}, size=2)
alone = graph.plan_side_by_side([f"N.Q{i}.T" for i in range(7)], quick, size=2)
whole = graph.plan_side_by_side([f"N.Q{i}.T" for i in range(7)], quick, None, {"A": 5.0}, size=2)
expect("worth: a prefix run and a names run are two slots, names alone or a prefix alone one",
       (len(mixed), [[regex for _, regex in slot] for slot in mixed], len(alone), len(whole),
        len(graph.plan_side_by_side([], quick, {"N.P": ["N.P.T"]}, size=2))), (2, [[True], [False]], 1, 2, 1))
keep = {}
run_main(["--all", "--no-cache"], sources3, list(sources3), three, fixtures={"N.OldTests": 0, "N.NewTests": 0, "N.MidTests": 2},
         red={"N.OldTests.T": "Failed"}, keep=keep)
plain = run_main(["--all", "--no-cache"], sources3, list(sources3), three, fixtures={"N.OldTests": 0, "N.NewTests": 0, "N.MidTests": 2},
                 red={"N.OldTests.T": "Failed"})[2]
rerun_ = run_main(["--failed"], sources3, list(sources3), keep["state"]["catalog"], fixtures={"N.OldTests": 0, "N.NewTests": 0, "N.MidTests": 2},
                  red={"N.OldTests.T": "Failed"}, last_failed=keep["last_failed"])[2]
expect("a .NET and Unity failure is not retried; --failed also does not retry it",
       (sum("N.OldTests.T" in names for _, names in plain), sum("N.OldTests.T" in names for _, names in rerun_)), (1, 1))

retry_calls = []
saved_unity = graph.unity_side_by_side
graph.unity_side_by_side = lambda tests, *_args: (retry_calls.append(set(tests)) or ([], {}, set()))
graph.retry_failures({"N.F.NetAndUnity": ("Failed", "Unity"), "N.F.UnityOnly": ("Failed", "Unity")}, {}, {"N.F.NetAndUnity"})
graph.unity_side_by_side = saved_unity
expect("retry: a failure already seen on .NET stays failed; Unity-only failure retries", retry_calls, [{"N.F.UnityOnly"}])

with tempfile.TemporaryDirectory() as root:
    asm = os.path.join(root, "Assets/Game/A")
    shared = os.path.join(asm, "Shared")
    os.makedirs(shared)
    asmdef, asmref, source_path = (os.path.join(asm, "A.asmdef"), os.path.join(shared, "Shared.asmref"),
                                   os.path.join(shared, "Ignored.cs"))
    for path, body in ((asmdef, "{}"), (asmref, '{"reference":"A"}'), (source_path, "class A {}")):
        open(path, "w").write(body)
    old_repo, old_dirs, old_scripts = graph.prune.REPO, graph.prune.ASMREF_DIRS, graph.prune.scripts
    graph.prune.REPO, graph.prune.ASMREF_DIRS = root, {"Assets/Game/A": ["Assets/Game/A/Shared"]}
    graph.prune.scripts = lambda _directory: [source_path]
    before = graph.compiled_inputs({"A": {"path": "Assets/Game/A/A.asmdef", "dir": "Assets/Game/A"}}, "A")
    open(source_path, "w").write("class A { int changed; }")
    after = graph.compiled_inputs({"A": {"path": "Assets/Game/A/A.asmdef", "dir": "Assets/Game/A"}}, "A")
    globs, saved_glob = [], graph.glob.glob  # a walk of all of Assets/ for each assembly cost 17 s of a 24 s plan
    graph.glob.glob = lambda *args, **kwargs: globs.append(args) or saved_glob(*args, **kwargs)
    graph.compiled_inputs({"A": {"path": "Assets/Game/A/A.asmdef", "dir": "Assets/Game/A"}}, "A")
    graph.glob.glob = saved_glob
    expect("cache inputs: the asmrefs are found in their own folders, no walk of Assets/", globs, [])
    graph.prune.REPO, graph.prune.ASMREF_DIRS, graph.prune.scripts = old_repo, old_dirs, old_scripts
    expect("cache inputs: ignored redirected source and its asmref both contribute content", 
           (len(before), before != after, any(path.endswith("Shared.asmref") for path, _ in before),
            any(path.endswith("Ignored.cs") for path, _ in before)), (3, True, True, True))

with tempfile.TemporaryDirectory() as root:
    editor = os.path.join(root, "Editor/Data/Resources/Scripting/DotNetSdkRoslyn")
    os.makedirs(editor)
    os.makedirs(os.path.join(root, "ProjectSettings"), exist_ok=True)
    open(os.path.join(root, "ProjectSettings/ProjectVersion.txt"), "w").write("m_EditorVersion: 6000.0.1f1\n")
    open(os.path.join(editor, "csc.dll"), "w").close()
    old_cwd, old_unity = os.getcwd(), os.environ.get("UT_UNITY")
    old_template, old_recompile = graph.prune.template_root, graph.prune.recompile
    graph.prune.template_root = lambda: None
    refreshes = []
    graph.prune.recompile = lambda *args: (refreshes.append(args) or ("ok", None, []))
    os.chdir(root)
    os.environ["UT_UNITY"] = os.path.join(root, "Editor", "Unity.exe" if os.name == "nt" else "Unity")
    try:
        try:
            graph.prune.setup(refresh=False)
            result = "unexpected success"
        except SystemExit as error:
            result = str(error)
    finally:
        os.chdir(old_cwd)
        if old_unity is None:
            os.environ.pop("UT_UNITY", None)
        else:
            os.environ["UT_UNITY"] = old_unity
        graph.prune.template_root, graph.prune.recompile = old_template, old_recompile
    expect("plan setup: missing Bee template exits without refresh", ("--plan" in result, refreshes), (True, []))

# --plan: one line by default, assembly routes on request, and no changes to the recorded failures.
keep = {}
last_failed = "test\tN.X.T\n"
summary_line = ("✓ plan · ≈3 tests · 0 test asm cached · 1 on .NET · 1 Unity run"
                " · a .NET failure would go to a second Unity run · nothing ran")
catalog = three | {"N.AwayTests": {"asm": "Old", "tests": ["N.AwayTests.T"]}}
for flags in ([], ["--details"], ["--net"]):
    with patch.object(graph, "say", print):
        code, ran, calls, out = run_main(["--all", "--no-cache", "--plan", *flags], sources3, list(sources3), catalog,
                                         fixtures={"N.OldTests": 0, "N.NewTests": 0, "N.MidTests": 2},
                                         keep=keep, last_failed=last_failed)
    expect(f"--plan {flags}: no execution and previous failures kept", (code, ran, calls, keep["last_failed"]),
           (0, [], [], last_failed))
    if flags == ["--details"]:
        expect("--plan --details: assembly routing and summary",
               ("1 fixture outside checkout" in out, "Mid" in out and ".NET 1 fixture" in out, out.splitlines()[-1]),
               (True, True, summary_line))
    elif flags == ["--net"]:
        expect("--plan --net: no fallback", out.splitlines(),
               ["✓ plan · ≈3 tests · 0 test asm cached · 3 on .NET · no Unity run · nothing ran"])
    else:
        expect("--plan: only the summary", out.splitlines(), [summary_line])
code, ran, calls, out = run_main(["--all", "--unity", "--plan", "--details"], {"A": None, "B": None}, ["A", "B"],
                                 {"N.ATests": {"asm": "A", "tests": ["N.ATests.T"], "sec": 1}, "N.BTests": {"asm": "B", "tests": ["N.BTests.T"], "sec": 1}},
                                 verdicts={"key-B": {"asm": "B", "at": 1, "failed": [], "cases": 1}})
expect("--plan --unity: A whole in Unity, B from the cache, nothing ran",
       (code, ran, calls, "A  Unity, whole" in out, "1 test asm passed with the same inputs" in out), (0, [], [], True, True))

# --report: the last run's failures from what it left — Unity's XML, the compile errors —, names narrow them; no run.
with tempfile.TemporaryDirectory() as root:
    saved_out, graph.OUT = graph.OUT, root
    open(f"{root}/last-failed.txt", "w").write("test\tN.FooTests.Bad(1)\ntest\tN.FooTests.Gone\ncompile\tN.Broken\n")
    open(f"{root}/unity-1.1.xml", "w").write(
        '<test-run><test-case fullname="N.FooTests.Bad(1)" result="Failed"><failure><message>Expected: 1</message>'
        '<stack-trace>at N.FooTests.Bad (System.Int32 x) [0x00001] in /m/Assets/Foo/FooTests.cs:12\n'
        'at NSubstitute.Core.Route () [0x0] in &lt;c8feeb6e&gt;:0</stack-trace></failure></test-case></test-run>')
    open(f"{root}/compile-errors.txt", "w").write("N.Broken\tAssets/B.cs(1,1): error CS0103: x\n")
    for names, want_code, want in (([], 2, ["✗ N.FooTests.Bad(1)", "    Expected: 1", "      at N.FooTests.Bad() in Assets/Foo/FooTests.cs:12",
                                             "✗ N.FooTests.Gone · how it failed is not kept (a later run replaced its record)",
                                             "✗ N.Broken does not compile", "    Assets/B.cs(1,1): error CS0103: x"]),
                                   (["Bad(1)"], 2, ["✗ N.FooTests.Bad(1)", "    Expected: 1", "      at N.FooTests.Bad() in Assets/Foo/FooTests.cs:12"]),
                                   (["Nope"], 4, ["✗ none of the last run's failures matches"])):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = graph.show_report(names)
        lines = out.getvalue().splitlines()
        expect(f"--report {' '.join(names)}: messages, our frames only, paths from Assets/, compile errors; the count last",
               (code, lines[:-1] if want_code == 2 else lines), (want_code, want))
    graph.OUT = saved_out

with tempfile.TemporaryDirectory() as root:
    saved_out, graph.OUT = graph.OUT, root
    os.makedirs(f"{root}/results")
    open(f"{root}/results/net.tsv", "w").write("Failed\tN.Net.T\texpected failure\n")
    Path(root, "unity-1.xml").write_text('<test-run><test-case fullname="N.Net.T" result="Failed">'
                                         '<failure><message>old Unity failure</message></failure></test-case></test-run>')
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = graph.net_summary({"N.Net.T": "N.Net"}, {"N.Net.T": "Failed"}, {"N.Net.T": "expected failure"},
                                 {"N.Broken": ["error CS"]}, crashed={"N.Unknown"})
    rows = graph.recorded_failures()
    report = io.StringIO()
    with contextlib.redirect_stdout(report):
        report_code = graph.show_report([])
    expect("--net failures feed --report, including compile and unknown assemblies",
           (code, report_code, rows, "expected failure" in report.getvalue()),
           (2, 2, [("test", "N.Net.T"), ("compile", "N.Broken"), ("unknown", "N.Unknown")], True))
    Path(root, "results/net.tsv").unlink()
    with contextlib.redirect_stdout(io.StringIO()):
        pending = [("compile", "N.Broken"), ("unknown", "N.Unknown")]
        code = graph.net_summary({"N.Other.T": "N.Other"}, {"N.Other.T": "Passed"}, {}, {}, "N.Other", pending=pending)
    assert code == 2 and "error CS" in Path(root, "compile-errors.txt").read_text()
    assert graph.saved_failure_cases(graph.recorded_failures())["N.Net.T"] == [
        dict(name="N.Net.T", message="expected failure", stack="", engine="dotnet")]
    graph.OUT = saved_out

# Status verifies native process identity; kill requests cooperative cleanup only from that recorded run.
with tempfile.TemporaryDirectory() as root:
    saved_out, graph.OUT = graph.OUT, root
    fake_path = f"{root}/kit-test-fake.py"
    open(fake_path, "w", encoding="utf-8").write(
        "import time\nfrom pathlib import Path\n"
        + f"stop = Path({root!r}, 'stop.request')\n"
        + "while not stop.exists(): time.sleep(0.02)\n")
    graph.RUN.update(pid=123, identity="first")
    with open(f"{root}/stop.request", "w") as request:
        json.dump({"pid": 123, "identity": "old"}, request)
    expect("stop request cannot stop a different run", graph.stop_requested_for_run(), False)
    with open(f"{root}/stop.request", "w") as request:
        json.dump({"pid": 123, "identity": "first"}, request)
    expect("stop request addresses its run", graph.stop_requested_for_run(), True)
    os.remove(f"{root}/stop.request")
    graph.RUN.clear()
    fake = subprocess.Popen([sys.executable, fake_path])
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        for pid, want in ((other.pid, 0), (fake.pid, 1)):
            identity = graph.platform.process_identity(pid)
            json.dump({"pid": pid, "identity": identity, "started": 0, "args": "--all"}, open(f"{root}/run.json", "w"))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = graph.status_or_kill("status")
            expect(f"status: {'a live kit-test is a run' if want else 'another program is none'}", code, want)
        json.dump({"pid": fake.pid, "identity": "stale identity", "started": 0, "args": "--all"}, open(f"{root}/run.json", "w"))
        with contextlib.redirect_stdout(io.StringIO()):
            reused = graph.status_or_kill("kill")
        expect("kill: a reused PID is ignored and receives no stop request", (reused, os.path.exists(f"{root}/stop.request"), fake.poll()), (0, False, None))
        json.dump({"pid": fake.pid, "identity": graph.platform.process_identity(fake.pid), "started": 0, "args": "--all"}, open(f"{root}/run.json", "w"))
        with contextlib.redirect_stdout(io.StringIO()):
            code = graph.status_or_kill("kill")
        expect("kill: cooperative request waits for the recorded run only", (code, fake.wait(timeout=5), other.poll()), (0, 0, None))
    finally:
        for process in (fake, other):
            if process.poll() is None:
                process.kill()
            process.wait()
        graph.OUT = saved_out

# expected: a Unity run's seconds by the split's model — the start, a fixture's time (its share for some of its tests),
# a test's own cost, a regex's; nothing known is 0, no estimate.
cat = {"N.A": {"asm": "X", "tests": ["N.A.1", "N.A.2"], "sec": 10}, "N.B": {"asm": "Y", "tests": ["N.B.1"], "sec": 4}}
expect("expected: names (half of N.A), a regex, whole assemblies, nothing known",
       [round(graph.expected([("N.A", ["N.A.1"])], False, cat, {}), 2), round(graph.expected([("N.B", ["N.B.1"])], True, cat, {}), 2),
        round(graph.expected([("Y", [])], "assemblies", cat, {"Y": 4.0}), 2), graph.expected([("Y", [])], "assemblies", cat, {})],
       [graph.STARTUP + 5 + graph.PER_TEST, graph.STARTUP + 4 + graph.PER_TEST + graph.regex_cost(["N.B"]), graph.STARTUP + 4 + graph.PER_TEST, 0])

# progress: .NET batches done of all, each Unity run's time against its estimate — over it said so; nothing yet is "starting".
run = {"net": {"done": 3, "total": 8}, "unity": {"1.1": {"started": 0, "expect": 100}, "1.2": {"started": 0, "expect": 30}, "2.1": {"started": 0}}}
expect("progress: one line for status and the board", graph.progress(run, now=40), ".NET 3/8 · unity 1.1 40s of ~1m40s · unity 1.2 40s, over ~30s · unity 2.1 40s")
expect("periodic progress shows completed .NET assemblies and active Unity runs",
       graph.progress(run, now=40, show_time=False), ".NET 3/8 asm done · Unity 3 active runs")
expect("periodic progress counts a single Unity run with a group suffix",
       graph.progress({"unity": {"1.2a": {"started": 0}}}, show_time=False), "Unity 1 active run")
active = {"net": {"done": 90, "total": 91}, "unity": {"1.1": {"what": "2 asm"},
          "1.2a": {"what": "48 tests by name"}, "1.3": {"what": "Fixtures matched by pattern"}}}
expect("terminal progress shows a row for .NET and each active Unity group", graph.live_progress(active).splitlines(),
       [".NET           · 90/91 asm done", "Unity group 1  · 2 asm",
        "Unity group 2 part 1 · 48 tests by name", "Unity group 3  · Fixtures matched by pattern"])
expect("terminal progress labels an ungrouped Unity run", graph.live_progress({"unity": {"1": {"what": "All EditMode tests"}}}),
       "Unity group 1  · All EditMode tests")
complete = active | {"net": {"done": 91, "total": 91}}
expect("terminal progress marks .NET done while Unity is active", graph.live_progress(complete).splitlines()[:2],
       ["✓ .NET           · 91/91 asm done", "Unity group 1  · 2 asm"])
expect("terminal progress stops animating when .NET finishes with blocked assemblies",
       graph.live_progress(active | {"net_finished": True}).splitlines()[0],
       "! .NET           · 90/91 asm done · 1 blocked")
expect("progress: nothing yet", graph.progress({}), "starting")

# details for the board, as kit-unity writes them: a failed test's class and method with the first line of its message,
# taken in the parse of Unity's results the run makes anyway; a cached failure says so; what is no test is a note.
with tempfile.TemporaryDirectory() as root:
    open(f"{root}/r.xml", "w").write(
        '<test-run><test-suite type="Assembly" name="/x/A.dll"><test-suite type="TestFixture" fullname="N.FooTests">'
        '<test-case fullname="N.FooTests.Bad(1)" methodname="Bad" result="Failed"><failure><message>\n  Expected: 1\n  But was: 2\n</message></failure></test-case>'
        '<test-case fullname="N.FooTests.Ok" methodname="Ok" result="Passed"/></test-suite></test-suite></test-run>')
    graph.MESSAGES.clear()
    graph.unity_xml(f"{root}/r.xml")
    expect("details: the parse keeps a failure's first line, a pass none", graph.MESSAGES, {"N.FooTests.Bad(1)": "Expected: 1"})
    expect("details: a line as kit-unity's", graph.detail("N.FooTests.Bad(1)", "Expected: 1"), "  ✗ FooTests.Bad(1) (Expected: 1)")
code, _, _, _ = run_main(["--all", "--no-cache"], {"X": None, "Y": None}, ["X", "Y"],
                         {"N.XTests": {"asm": "X", "tests": ["N.XTests.T"]}, "N.YTests": {"asm": "Y", "tests": ["N.YTests.T"]}},
                         fixtures={"N.XTests": 0, "N.YTests": 0}, red={"N.XTests.T": "Failed"})
expect("details: this run's failure, nothing else", (code, graph.DETAILS), (2, ["  ✗ XTests.T"]))
code, _, _, _ = run_main(["--all"], {"X": None, "Y": None}, ["X", "Y"],
                         {"N.XTests": {"asm": "X", "tests": ["N.XTests.T"]}, "N.YTests": {"asm": "Y", "tests": ["N.YTests.T"]}},
                         verdicts={"key-X": {"asm": "X", "at": 1, "failed": ["N.XTests.T"], "cases": 1}})
expect("details: a failure from the cache says so", graph.DETAILS[:1], ["  ✗ XTests.T (cached: failed with the same inputs before)"])

# Machine counters come from the same accounting as the human summaries.
graph.JSON_RUN = True
with contextlib.redirect_stdout(io.StringIO()):
    graph.summary({'N.F.T': ('Passed', '.NET'), 'N.F.U': ('Skipped', 'Unity')}, [], {}, {}, [])
expect("JSON mixed counts", graph.JSON_COUNTS['total'], 2)
expect("JSON mixed passes", graph.JSON_COUNTS['passed_net'], 1)
with contextlib.redirect_stdout(io.StringIO()):
    graph.net_summary({'N.F.T': 'N.F', 'N.F.U': 'N.F'}, {'N.F.T': 'Passed', 'N.F.U': 'Skipped'}, {}, {})
expect("JSON net counts", (graph.JSON_COUNTS['passed_net'], graph.JSON_COUNTS['skipped'], graph.JSON_COUNTS['unity_tail']), (1, 1, 0))
graph.JSON_RUN = False

# The board: one record for the whole run, the one it replaces kept in the history; its kit-unity runs get none.
with tempfile.TemporaryDirectory() as folder:
    status_path, history_path = f"{folder}/tests.json", f"{folder}/tests-runs.jsonl"
    json.dump({"pid": 1, "label": "EditMode · before"}, open(status_path, "w"))
    done = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "kit-test"), "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=dict(os.environ, UT_STATUS_FILE=status_path, UT_HISTORY_FILE=history_path))
    record = json.load(open(status_path))
    expect("board: help leaves the active record and history untouched",
           (done.returncode, record, os.path.exists(history_path)),
           (0, {"pid": 1, "label": "EditMode · before"}, False))

with tempfile.TemporaryDirectory() as folder:
    status_path, history_path = f"{folder}/tests.json", f"{folder}/tests-runs.jsonl"
    script = f'''import importlib.machinery, importlib.util, json, os
path = {os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "bin", "kit-test"))!r}
loader = importlib.machinery.SourceFileLoader("stop_check", path)
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("stop_check", loader))
loader.exec_module(mod)
mod.OUT, mod.CACHE, mod.BOARD, mod.BOARD_HISTORY = {folder!r}, {folder!r}, {status_path!r}, {history_path!r}
mod.children = lambda: []
mod.platform.psutil.Process = lambda: type("Process", (), {{"children": lambda self: []}})()
json.dump({{"pid": os.getpid(), "started": int(mod.T0), "phase": "running"}}, open(mod.BOARD, "w"))
mod.stop_run("killed", "stopped by test", 143)
'''
    script_path = f"{folder}/stop.py"
    open(script_path, "w").write(script)
    done = subprocess.run([sys.executable, script_path], capture_output=True)
    record = json.load(open(status_path))
    expect("kill/timeout: os._exit follows terminal board publication",
           (done.returncode, record.get("exit"), bool(record.get("finished")), record.get("summary", "").startswith("✗ stopped by test")),
           (143, 143, True, True))
    machine_script = script.replace('mod.stop_run("killed", "stopped by test", 143)',
                                    'mod.JSON_RUN = True; mod.JSON_FD = os.dup(1); mod.stop_run("timeout", "stopped by test", 5)')
    open(script_path, "w").write(machine_script)
    done = subprocess.run([sys.executable, script_path], capture_output=True, text=True)
    # The real CLI redirects progress before running; the harness separates it here.
    payload = json.loads(done.stdout.splitlines()[-1])
    expect("JSON timeout result", (done.returncode, payload['outcome'], payload['exit_code'], payload['counts']), (5, 'timeout', 5, None))
    denied_script = machine_script.replace('lambda self: []', 'lambda self: (_ for _ in ()).throw(PermissionError("denied"))')
    open(script_path, "w").write(denied_script)
    done = subprocess.run([sys.executable, script_path], capture_output=True, text=True)
    payload = json.loads(done.stdout.splitlines()[-1])
    expect("JSON denied process inspection", (done.returncode, payload['outcome'], payload['exit_code']), (1, 'failed', 1))

# A newer run (the agent ran it again beside this one) has the record: this run's progress goes nowhere, its result to its
# own line in the history, never into the newer run's record.
with tempfile.TemporaryDirectory() as folder:
    status_path, history_path = f"{folder}/tests.json", f"{folder}/tests-runs.jsonl"
    json.dump({"pid": os.getpid(), "started": int(graph.T0), "phase": "running"}, open(status_path, "w"))
    graph.board(status_path, history_path, {"pid": os.getpid() + 1, "phase": "running"}, new=True)
    graph.board(status_path, history_path, {"phase": "unity 1.1 40s"})
    graph.board(status_path, history_path, {"exit": 0, "summary": "✓ 9 tests"})
    record, kept = json.load(open(status_path)), json.loads(open(history_path).read())
    expect("board: a replaced run's result goes to its history line", (record["phase"], "exit" in record, kept["phase"], kept["exit"], kept["summary"]),
           ("running", False, "running", 0, "✓ 9 tests"))

# Hold the shared status lock while a replacement starts: it must archive the old record and publish the new one only after release.
with tempfile.TemporaryDirectory() as folder:
    status_path, history_path, done_path = f"{folder}/tests.json", f"{folder}/tests-runs.jsonl", f"{folder}/done"
    json.dump({"pid": 1, "label": "older"}, open(status_path, "w"))
    lock = open(status_path + ".lock", "a")
    graph.fcntl.flock(lock, graph.fcntl.LOCK_EX)
    script = f'''import importlib.machinery, importlib.util
p = {os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "bin", "kit-test"))!r}
l = importlib.machinery.SourceFileLoader("board_lock_check", p)
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("board_lock_check", l)); l.exec_module(m)
m.board({status_path!r}, {history_path!r}, {{"pid": 2, "started": 2, "phase": "running"}}, new=True)
open({done_path!r}, "w").close()
'''
    child = subprocess.Popen([sys.executable, "-c", script])
    time.sleep(0.3)
    record = json.load(open(status_path))
    expect("board transaction waits on the shared status lock", (os.path.exists(done_path), record["label"]), (False, "older"))
    graph.fcntl.flock(lock, graph.fcntl.LOCK_UN)
    child.wait()
    lock.close()
    record, kept = json.load(open(status_path)), json.loads(open(history_path).read())
    expect("board transaction archives then replaces under that lock", (record["pid"], kept["label"]), (2, "older"))

# The run journal tells the phases of the run, so that the next analysis is one jq line: plan and .NET seconds, and per Unity
# run its sync, Unity and test seconds as kit-unity's own lines tell them. Fields only added to the old ones.
expect("journal: kit-unity's times read as seconds", [graph.seconds(text) for text in ("672ms", "2.55s", "3s", "1m08s", "1h02m", "", "?", "Unity")],
       [0.672, 2.55, 3.0, 68.0, 3720.0, None, None, None])
expect("journal: the sync line and the summary line of a run",
       (graph.phases_of("sync    ✓ 0 files · 3s"), graph.phases_of("✓ 258/258 · tests 672ms · Unity 1m08s · artom/x @ 12c282cead"),
        graph.phases_of("✗ 2 failed · tests 2.55s · Unity 48s · main @ abc +dirty"), graph.phases_of("kit-unity · EditMode · 7 names")),
       ({"sync_sec": 3.0}, {"tests_sec": 0.672, "unity_sec": 68.0}, {"tests_sec": 2.55, "unity_sec": 48.0}, {}))
with tempfile.TemporaryDirectory() as root:
    saved = {name: getattr(graph, name) for name in ("CACHE", "START", "UNITY_SPAN", "UNITY_RUNS", "PHASES", "swapouts")}
    graph.CACHE, graph.START, graph.UNITY_SPAN, graph.swapouts = root, dict(swapouts=0, pressure=1, available=50), [], lambda: 0
    graph.UNITY_RUNS, graph.PHASES = [{"run": "1.1b", "sec": 30, "sync_sec": 2.0}, {"run": "1.1a", "sec": 53, "unity_sec": 48.0}], {"plan_sec": 6, "net_sec": 18}
    graph.journal("scope", 100, dict(code=0))
    graph.UNITY_RUNS, graph.PHASES = [], {}
    graph.journal("scope", 5, dict(code=0))
    lines = [json.loads(line) for line in open(f"{root}/runs.jsonl")]
    for name, value in saved.items():
        setattr(graph, name, value)
expect("journal: phases added to the line, in run order; none when none ran",
       ([run["run"] for run in lines[0]["unity_runs"]], lines[0]["plan_sec"], lines[0]["net_sec"], lines[0]["total_sec"], lines[0]["code"],
        "unity_runs" in lines[1], "plan_sec" in lines[1]), (["1.1a", "1.1b"], 6, 18, 100, 0, False, False))

# the tests arrive as a set: its order is hash-seeded, and equal seconds must not let it pick the slots
ties = [f"N.T{i}.T" for i in range(7)]
expect("split: the slots do not depend on the order the tests come in",
       graph.split(ties, {}, 2) == graph.split(ties[::-1], {}, 2) == graph.split(ties[3:] + ties[:3], {}, 2), True)

# Persistent ignores neither reuse whole-suite verdicts nor teach a partial fixture as complete.
ignore_source = source("ATests").replace("public void T() { }", "public void T() { }\n        [Test] public void U() { }")
ignore_catalog = {"N.ATests": {"asm": "A", "tests": ["N.ATests.T", "N.ATests.U"]}}
clean_catalog = {"N.BTests": {"asm": "B", "tests": ["N.BTests.T"]},
                 "N.CTests": {"asm": "C", "tests": ["N.CTests.T"]}}
kept = {}
code, ran, calls, _ = run_main(["--all"], {"A": ignore_source, "B": None, "C": None}, ["A", "B", "C"],
                                ignore_catalog | clean_catalog, ignore="N.ATests.T\n", keep=kept,
                                verdicts={"key-C": {"at": 1, "cases": 1, "failed": []}})
expect("assembly ignores: only B runs on .NET; C uses its cached verdict", (code, ran), (0, ["B"]))
expect("assembly ignores: Unity only runs the remaining case in A", [n for _, ns in calls for n in ns], ["N.ATests.U"])
expect("assembly ignores: B learns and stores its verdict", ("key-B" in kept["verdicts"], kept["state"]["fixtures"].get("N.BTests", 0) > 2), (True, True))
expect("assembly ignores: A retains its catalog", kept["state"]["catalog"]["N.ATests"], ignore_catalog["N.ATests"])
for flags in (["--unity"], ["--net"], []):
    kept = {}
    code, ran, calls, _ = run_main(["--all", *flags], {"A": ignore_source, "B": None}, ["A", "B"],
                                    ignore="N.ATests.T\n", keep=kept)
    expect(f"cold ignore {flags}: both allowed cases accounted for", (code, kept["last_failed"]), (0, ""))
    expect(f"cold ignore {flags}: excluded case never ran in Unity",
           any("N.ATests.T" in seen for _, seen in calls), False)
    expect(f"cold ignore {flags}: partial fixture never learned", "N.ATests" in kept["state"]["catalog"], False)
    if "--net" not in flags:
        expect(f"cold ignore {flags}: only complete assembly cached", set(kept["verdicts"]), {"key-B"})
    else:
        expect("cold --net: clean fixture still learned", "N.BTests" in kept["state"]["fixtures"], True)
code, ran, calls, _ = run_main([], {"A": ignore_source, "B": None}, ["A", "B"], ignore_catalog | clean_catalog,
                                branch=["B"], ignore="N.ATests.T\n")
expect("ignore outside branch scope preserves .NET", (code, ran, calls), (0, ["B"], []))
for argv in (["--all"], ["--all", "--unity"], ["--all", "--net"], ["ATests"], ["--failed"]):
    kept = {}
    code, ran, calls, out = run_main(argv, {"A": ignore_source}, ["A"], ignore_catalog,
                                    verdicts={"key-A": {"at": 1, "cases": 2}}, red={"N.ATests.T": "Failed"},
                                    ignore="# known failure\nN.ATests.T\n", keep=kept,
                                    last_failed="test\tN.ATests.T\ntest\tN.ATests.U\n")
    expect(f"ignore: {argv} excludes failure", code, 0)
    expect(f"ignore: {argv} never sends excluded tests to Unity", any("N.ATests.T" in names for _, names in calls), False)
    expect(f"ignore: {argv} preserves verdicts", kept["verdicts"], {"key-A": {"at": 1, "cases": 2}})
    expect(f"ignore: {argv} preserves catalog", kept["state"]["catalog"], ignore_catalog)
for argv in (["--all"], ["--all", "--net"], ["--all", "--unity"]):
    code, _, calls, _ = run_main(argv, {"A": ignore_source}, ["A"], ignore_catalog,
                                  verdicts={"key-A": {"at": 1, "cases": 2, "failed": []}},
                                  red={"N.ATests.U": "Failed"}, ignore="N.ATests.T\n")
    expect(f"ignore: {argv} still reports unexcluded failures despite a passing verdict", code, 2)
    code, _, _, _ = run_main(argv, {"A": None}, ["A"], ignore_catalog, ignore="N.ATests\n")
    expect(f"ignore: {argv} all excluded means no match", code, 4)
code, _, _, _ = run_main(["--all"], {"New": None}, [], ignore="N.NewTests.T\n")
expect("ignore: new assembly entirely excluded", code, 4)
code, ran, calls, _ = run_main(["--all", "--plan"], {"A": ignore_source}, ["A"], ignore_catalog, ignore="N.ATests.T\n")
expect("ignore: plan executes nothing", (code, ran, calls), (0, [], []))
code, _, calls, _ = run_main(["--all"], {"A": ignore_source}, ["A"], ignore_catalog, ignore="# comment only\n")
expect("ignore: empty list keeps normal routing", (code, bool(calls)), (0, False))
with tempfile.TemporaryDirectory() as root:
    path = os.path.join(root, ".kit-test-ignore")
    expect("ignore: absent file", graph.ignored_tests(root), "")
    open(path, "w", encoding="utf-8-sig").write("# comment\nN.Fx.Case(1, 2)\nN.Whole\nN.Space\n")
    excluded = graph.ignored_tests(root)
    pattern = graph.excluding(r"Case|Keep", excluded)
    picked = [name for name in ["N.Fx.Case(1, 2)", "N.Fx.Case(3, 4)", "N.Whole.Keep", "N.Whole(1).Keep", "N.WholeOther.Keep", "N.Space.Nested.Keep", "N.Fx.Other"] if re.search(pattern, name)]
    expect("ignore: literal cases, boundaries, nested namespaces and positive selections", picked,
           ["N.Fx.Case(3, 4)", "N.WholeOther.Keep"])
    names = ['N.Fx', 'N.Fx.Case(1, 2)', 'N.Fx.Case(1, 3)', 'N.Fx+', 'Другой.#', 'N.Fx']
    compact = graph.ignore_pattern(names)
    original = r'^(?:' + '|'.join(re.escape(name) for name in dict.fromkeys(names)) + r')(?:$|[.(])'
    candidates = [name + tail for name in names for tail in ['', '.', '(', 'Other', '\n']]
    candidates += ['N.F', 'N.Fx.Case(1, 4)', 'ДругойX#', 'other']
    expect("ignore: compact prefixes retain literal and boundary semantics",
           [bool(re.search(compact, name)) for name in candidates],
           [bool(re.search(original, name)) for name in candidates])
    expect("ignore: shared prefixes shorten regex", len(compact) < len(original), True)
    deep = ['A' * count for count in range(1, 100)]
    expect("ignore: deeply nested prefixes remain valid", bool(re.search(graph.ignore_pattern(deep), 'A' * 99)), True)
    open(path, "w").write("N.Fx;Other\n")
    try:
        graph.ignored_tests(root)
        expect("ignore: reject filter separator", True, False)
    except SystemExit as error:
        expect("ignore: invalid config fails usage", ".kit-test-ignore" in str(error.code), True)

if not fails:
    print("✓ kit-test self-check")
sys.exit(fails)
