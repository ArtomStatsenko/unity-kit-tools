#!/usr/bin/env python3
"""Strict compile stops before a stale template DLL can stand in for a reference build that failed."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
loader = importlib.machinery.SourceFileLoader("kit_asm_strict_check", f"{ROOT}/bin/kit-asm")
asm = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(asm)

fails = []

REAL_COMPILE_RUN = asm.compile_run


def check(label, got, want):
    if got != want:
        fails.append(f"{label}: got {got!r}, want {want!r}")


def install(root, graph):
    os.environ["KIT_CACHE_DIR"] = os.path.join(root, "cache")
    ours, deps = {}, {}
    for name, (references, scripted) in graph.items():
        folder = os.path.join(root, name)
        os.makedirs(folder, exist_ok=True)
        if scripted:
            with open(os.path.join(folder, f"{name}.cs"), "w", encoding="utf-8") as stream:
                stream.write(f"namespace {name.replace('.', '_')} {{ public class Type {{ }} }}\n")
        ours[name] = folder
        deps[name] = set(references)
    asm.REPO, asm.TMP = root.replace("\\", "/"), os.path.join(root, "tmp")
    os.makedirs(asm.TMP, exist_ok=True)
    asm.OURS.clear()
    asm.OURS.update(ours)
    asm.DEPS.clear()
    asm.DEPS.update(deps)
    asm.FRESH.clear()
    asm.SCRIPT_CACHE.clear()
    asm.ASMREF_DIRS.clear()
    asm.LAST_BASE = "main"
    info = {name: {"dir": folder, "path": os.path.join(folder, name + ".asmdef"), "d": {}} for name, folder in ours.items()}
    asm.setup = lambda: None
    asm.load = lambda: (info, {})
    asm.branch_changes = lambda base: (["A.cs"], "base main")
    return ours, info


def targets(names):
    asm.touched = lambda changed, info: (list(names), [])


def compiler(outcome, calls):
    def run(name, drop_refs=(), drop_engine=False, refonly=False, csc=None, extra=(), parts=None, output=None):
        calls.append(name)
        return outcome(name, refonly)
    return run


def invoke(*argv):
    asm.JSON_RESULT.clear()
    output = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(output):
        try:
            asm.main(list(argv))
        except SystemExit as stop:
            code = stop.code if isinstance(stop.code, int) else 1
    return code, output.getvalue(), dict(asm.JSON_RESULT)


def invoke_json():
    asm.JSON_RESULT.clear()
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
        code = asm.cli(["compile", "--json"])
    return code, json.loads(output.getvalue())


CHAIN = {"Top": (["Mid"], True), "Mid": (["Base"], True), "Base": ([], True)}
BROKEN = "Base.cs(3,5): error CS1002: ; expected"


with tempfile.TemporaryDirectory() as root:
    install(root, {"A": ([], True), "B": ([], True)})
    targets(["A", "B"])
    located = f"{root}\\shared file.cs(3,5,3,7): error CS1002: ; expected"
    unlocated = "error CS0006: Metadata file missing 'B.cs(3,4): error CS1002: example'"
    command_line = "CSC : error CS2001: Source file missing 'B.cs(3,4): error CS1002: example'"
    warning = "A.cs(1,2): warning CS1030: #warning: 'B.cs(3,4): error CS1002: example'"
    outer_error = "A.cs(1,2): error CS1234: 'B.cs(3,4): error CS1002: example'"
    for failing_reference in (True, False):
        asm.FRESH.clear()
        calls = []
        asm.compile_run = compiler(
            lambda name, refonly: (False, located + "\n" + unlocated + "\n" + command_line + "\n" + warning + "\n" + outer_error)
            if refonly == failing_reference else (True, ""), calls)
        code, payload = invoke_json()
        stage = "reference" if failing_reference else "compile"
        expected = [entry for name in ("A", "B") for entry in (
            {"assembly": name, "stage": stage, "code": "CS1002", "file": "shared file.cs", "line": 3,
             "column": 5, "end_line": 3, "end_column": 7, "message": "; expected"},
            {"assembly": name, "stage": stage, "code": "CS0006", "file": None, "line": None,
             "column": None, "message": "Metadata file missing 'B.cs(3,4): error CS1002: example'"},
            {"assembly": name, "stage": stage, "code": "CS2001", "file": None, "line": None,
             "column": None, "message": "Source file missing 'B.cs(3,4): error CS1002: example'"},
            {"assembly": name, "stage": stage, "code": "CS1234", "file": "A.cs", "line": 1,
             "column": 2, "message": "'B.cs(3,4): error CS1002: example'"})]
        check(f"{stage} failure exit", code, 2)
        check(f"{stage} legacy errors deduplicated", payload["errors"], [located, unlocated, command_line, warning, outer_error])
        check(f"{stage} diagnostics retain assembly", payload.get("diagnostics"), expected)
        check(f"{stage} failed assemblies", payload["failed"], ["A", "B"])
    asm.FRESH.clear()
    asm.compile_run = compiler(lambda name, refonly: (True, "" if refonly else warning), [])
    code, payload = invoke_json()
    check("successful compile with warning exits 0", code, 0)
    check("warning text is not a diagnostic", payload.get("diagnostics"), [])


def chain_outcome(name, refonly):
    return (False, BROKEN) if name == "Base" else (True, "")


with tempfile.TemporaryDirectory() as root:
    install(root, CHAIN)
    targets(["Mid", "Top"])
    calls = []
    asm.compile_run = compiler(chain_outcome, calls)
    code, text, payload = invoke("compile")
    check("strict exit code is a compiler failure", code, 2)
    check("strict status is failed", payload["status"], "failed")
    check("strict names the failed reference build", payload["failed"], ["Base"])
    check("strict claims no compiled assembly", payload["compiled"], [])
    check("strict names the assemblies it did not build", payload.get("blocked"), ["Mid", "Top"])
    check("strict never compiles above the failure", calls, ["Base"])
    check("strict carries the compiler diagnostics", payload["errors"], [BROKEN])
    check("strict human text has the diagnostics", BROKEN in text, True)
    for name in ("Base", "Mid", "Top"):
        check(f"strict human text names {name}", name in text, True)
    check("strict does not describe a template DLL as used", "using template DLLs" in text, False)
    check("strict does not claim a compile count", " of 2 compile" in text, False)

with tempfile.TemporaryDirectory() as root:
    install(root, {"Top": (["Mid"], True), "Mid": (["Base", "Side"], True), "Base": ([], True), "Side": ([], True)})
    targets(["Mid", "Top"])
    calls = []
    asm.compile_run = compiler(chain_outcome, calls)
    code, text, payload = invoke("compile")
    check("strict builds the rest of the failed level", "Side" in calls, True)
    check("strict keeps the sibling's reference build", "Side" in asm.FRESH, True)
    check("strict stops the level above", "Mid" in calls, False)
    check("strict names the blocked level", payload.get("blocked"), ["Mid", "Top"])

with tempfile.TemporaryDirectory() as root:
    install(root, CHAIN)
    targets(["Mid", "Top"])
    calls = []
    asm.compile_run = compiler(lambda name, refonly: (None, "") if name == "Base" else (True, ""), calls)
    code, text, payload = invoke("compile")
    check("a missing rsp is an incomplete run", code, 1)
    check("a missing rsp status is incomplete", payload["status"], "incomplete")
    check("a missing rsp is named", payload["no_response"], ["Base"])
    check("a missing rsp blocks its dependents", payload.get("blocked"), ["Mid", "Top"])
    check("a missing rsp compiles nothing above it", calls, ["Base"])

with tempfile.TemporaryDirectory() as root:
    install(root, {"A": (["B"], True), "B": (["A"], True), "C": (["A"], True)})
    targets(["C"])
    calls = []
    asm.compile_run = compiler(lambda name, refonly: (True, ""), calls)
    code, text, payload = invoke("compile")
    check("a cycle is an incomplete run", code, 1)
    check("a cycle status is incomplete", payload["status"], "incomplete")
    check("a cycle compiles no member", calls, [])
    check("a cycle names its members", payload.get("cycle"), ["A", "B"])
    check("a cycle does not name its dependents as members", payload.get("blocked"), ["C"])
    check("a cycle reports nothing compiled", payload["compiled"], [])

with tempfile.TemporaryDirectory() as root:
    install(root, {"Top": (["Dep"], True), "Dep": (["Leaf"], False), "Leaf": ([], True)})
    targets(["Top"])
    calls = []
    asm.compile_run = compiler(lambda name, refonly: (True, ""), calls)
    with contextlib.redirect_stdout(io.StringIO()):
        report = asm.rebuild(["Top"], strict=True)
    check("a scriptless node is no dependency", report, ([], [], [], [], []))
    check("a scriptless node needs no rsp", calls, ["Top"])
    check("a scriptless node is not traversed", "Leaf" in calls, False)

with tempfile.TemporaryDirectory() as root:
    install(root, CHAIN)
    targets(["Mid", "Top"])
    calls = []
    asm.compile_run = compiler(lambda name, refonly: (True, ""), calls)
    code, text, payload = invoke("compile")
    check("strict success exits 0", code, 0)
    check("strict success status is passed", payload["status"], "passed")
    check("strict success compiles every affected assembly", payload["compiled"], ["Mid", "Top"])
    check("strict success reports no failure", payload["failed"], [])
    check("strict success reports no diagnostics", payload.get("diagnostics"), [])
    check("strict success reports no cycle", "cycle" in payload, False)
    check("strict success says nothing about a stale DLL", "template DLL" in text, False)

with tempfile.TemporaryDirectory() as root:
    install(root, CHAIN)
    targets([])
    asm.touched = lambda changed, info: ([], [])
    calls = []
    asm.compile_run = compiler(lambda name, refonly: (True, ""), calls)
    code, text, payload = invoke("compile")
    check("empty scope exits 0", code, 0)
    check("empty scope status is empty", payload["status"], "empty")
    check("empty scope compiles nothing", calls, [])
    check("empty scope reports no diagnostics", payload.get("diagnostics"), [])

with tempfile.TemporaryDirectory() as root:
    install(root, {"A": ([], True)})
    asm.compile_run = REAL_COMPILE_RUN
    source = os.path.join(asm.OURS["A"], "A.cs")
    compiler_file, reference, cache_root = os.path.join(root, "csc.dll"), os.path.join(root, "dep.dll"), os.path.join(root, "cache")
    open(compiler_file, "wb").write(b"compiler")
    open(reference, "wb").write(b"dep")
    saved = {key: getattr(asm, key) for key in ("rsp_lines", "BASE", "CSC", "DOTNET")}
    saved_run = asm.subprocess.run
    runs = []
    asm.BASE, asm.CSC, asm.DOTNET = root, compiler_file, "dotnet"
    asm.rsp_lines = lambda name, drop=(): ([f'-r:"{reference}"'], [source])

    def fake_run(args, **kwargs):
        if args[-1] == "-version":
            return SimpleNamespace(returncode=0, stdout="1.0", stderr="")
        runs.append(args)
        for flag in open(args[-1][1:]).read().splitlines():
            if flag.startswith("-out:"):
                open(flag.split('"')[1], "wb").write(b"ref")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    asm.subprocess.run = fake_run
    with contextlib.chdir(root), patch.dict(os.environ, KIT_CACHE_DIR=cache_root):
        with contextlib.redirect_stdout(io.StringIO()):
            cold = asm.rebuild(["A"], strict=True)
            warm = asm.rebuild(["A"], strict=True)
    check("strict cold build compiles once", len(runs), 1)
    check("strict cold build reports no failure", cold, ([], [], [], [], []))
    check("strict warm cache reuses the entry", warm, ([], [], [], [], []))
    check("strict keeps the verified reference path", os.path.isfile(asm.FRESH.get("A") or ""), True)
    for key, value in saved.items():
        setattr(asm, key, value)
    asm.subprocess.run = saved_run

help_text = asm.kit_help.render("kit-asm", ["compile"], color=False)
check("compile help explains reference failures", "reference build" in help_text, True)
root_help = asm.kit_help.render("kit-asm", color=False)
check("root help keeps its width", max(map(len, root_help.splitlines())) <= 100, True)
capabilities = asm.kit_help.capabilities("kit-asm")
check("compile usage", capabilities["actions"]["compile"]["usage"], "kit-asm compile [--base REF] [--json]")
check("compile machine output", "compile [--base REF] --json" in capabilities["machine_output"], True)

if fails:
    raise SystemExit("\n".join(f"✗ {failure}" for failure in fails))
print("✓ kit-asm strict compile stops before a stale template DLL; cycle, missing rsp and scriptless cases")
