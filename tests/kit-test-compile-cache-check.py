#!/usr/bin/env python3
"""Content and output validation for the two compiler caches; no Unity or real project."""
import contextlib
import importlib.machinery
import importlib.util
import os
import subprocess
import tempfile
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def module(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    value = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(value)
    return value


asm = module("kit_asm_cache_check", f"{ROOT}/bin/kit-asm")
test = module("kit_test_cache_check", f"{ROOT}/bin/kit-test")
fails = []


def check(label, got, want):
    if got != want:
        fails.append(f"{label}: got {got!r}, want {want!r}")

with tempfile.TemporaryDirectory() as root:
    src, dep = f"{root}/A.cs", f"{root}/dep.dll"
    open(src, "w").write("class A { int Value => 1; }")
    open(dep, "wb").write(b"dep1")
    out = f"{root}/Library/kit-test"
    os.makedirs(out)
    old = {key: getattr(test, key) for key in ("OUT",)}
    old_rsp, old_link, old_run, old_base, old_csc = test.prune.rsp_lines, test.link, test.subprocess.run, test.prune.BASE, test.prune.CSC
    count, version, define = [0], ["1.0"], ["X"]
    open(f"{root}/csc.dll", "wb").write(b"compiler")
    analyzer, extra = f"{root}/an.dll", [[]]
    open(analyzer, "wb").write(b"an1")
    test.OUT, test.prune.BASE, test.prune.CSC = out, root, f"{root}/csc.dll"
    test.prune.rsp_lines = lambda _name: ([f'-r:"{dep}"', f'-analyzer:"{analyzer}"', f"-define:{define[0]}", "/nowarn:1,2 /debug:portable"] + extra[0], [src])
    test.link = lambda _flags: None

    def fake_run(args, **kwargs):
        if args[-1] == "-version":
            return SimpleNamespace(returncode=0, stdout=version[0], stderr="")
        count[0] += 1
        rsp = open(args[-1][1:]).read().splitlines()
        for flag in rsp:
            if flag.startswith(("-out:", "-refout:")):
                path = flag.split('"')[1]
                open(path, "wb").write(f"built-{count[0]}".encode())
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    test.subprocess.run = fake_run
    with contextlib.chdir(root):
        check("kit-test initial compile", test.compile_node("A")[0], True)
        check("kit-test unchanged node skips", test.compile_node("A")[0], True)
        check("kit-test run count", count[0], 1)
        open(src, "w").write("class A { int Value => 2; }")
        test.compile_node("A")
        check("kit-test source content invalidates", count[0], 2)
        open(dep, "wb").write(b"dep2")
        test.compile_node("A")
        check("kit-test reference content invalidates", count[0], 3)
        define[0] = "Y"
        test.compile_node("A")
        check("kit-test define invalidates", count[0], 4)
        version[0] = "2.0"
        test.prune.CSC_VERSIONS.clear()
        test.compile_node("A")
        check("kit-test compiler version invalidates", count[0], 5)
        open(f"{out}/bin/A.dll", "wb").write(b"")
        test.compile_node("A")
        check("kit-test partial output invalidates", count[0], 6)
        open(analyzer, "wb").write(b"an2")
        test.compile_node("A")
        check("kit-test analyzer content invalidates", count[0], 7)
        open(f"{root}/csc.dll", "wb").write(b"another compiler")
        test.compile_node("A")
        check("kit-test compiler bytes invalidate", count[0], 8)
        test.compile_node("A")
        check("kit-test warm again", count[0], 8)
        open(f"{root}/nested.rsp", "w").write("-define:Z")
        extra[0] = [f"@{root}/nested.rsp"]
        test.compile_node("A"); test.compile_node("A")
        check("kit-test a response file is never cached", count[0], 10)
        extra[0] = [f'-keyfile:"{root}/k.snk"']
        test.compile_node("A"); test.compile_node("A")
        check("kit-test a flag it does not know is never cached", count[0], 12)
        extra[0] = [f'-r:alias="{dep}"']
        test.compile_node("A"); test.compile_node("A")
        check("kit-test an aliased reference is never cached", count[0], 14)
        version[0], extra[0] = "", []
        test.prune.CSC_VERSIONS.clear()
        test.compile_node("A"); test.compile_node("A")
        check("kit-test a compiler that does not say its version is never cached", count[0], 16)
        if os.name != "nt":
            alias = f"{root}/alias.dll"
            flags = [f'-r:"{alias}"']
            os.symlink(dep, alias)
            check("reference alias has the same content key", test.prune.flag_inputs(flags),
                  test.prune.flag_inputs([f'-r:"{dep}"']))
            previous = test.prune.flag_inputs(flags)
            os.unlink(alias)
            os.symlink(analyzer, alias)
            check("retargeting a reference alias invalidates its key", test.prune.flag_inputs(flags) != previous, True)
    test.OUT = old["OUT"]
    test.prune.rsp_lines, test.link, test.subprocess.run, test.prune.BASE, test.prune.CSC = old_rsp, old_link, old_run, old_base, old_csc

if fails:
    raise SystemExit("\n".join(f"✗ {failure}" for failure in fails))
print("✓ kit-test compile cache content keys and warm skips")
