#!/usr/bin/env python3
"""Content and output validation for the two compiler caches; no Unity or real project."""
import contextlib
import importlib.machinery
import importlib.util
import os
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def module(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    value = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(value)
    return value


asm = module("kit_asm_cache_check", f"{ROOT}/bin/kit-asm")
fails = []


def check(label, got, want):
    if got != want:
        fails.append(f"{label}: got {got!r}, want {want!r}")

with tempfile.TemporaryDirectory() as root:
    src, dep, cache_root = f"{root}/A.cs", f"{root}/dep.dll", f"{root}/cache"
    open(src, "w").write("class A { }")
    open(dep, "wb").write(b"dep1")
    old = {key: getattr(asm, key) for key in ("TMP", "BASE", "CSC", "DOTNET", "FRESH") if hasattr(asm, key)}
    old_rsp, old_run = asm.rsp_lines, asm.subprocess.run
    open(f"{root}/csc.dll", "wb").write(b"compiler")
    os.makedirs(f"{root}/ref")
    analyzer, extra = f"{root}/an.dll", [[]]
    open(analyzer, "wb").write(b"an1")
    asm.TMP, asm.BASE, asm.CSC, asm.DOTNET, asm.FRESH = root, root, f"{root}/csc.dll", "dotnet", {}
    calls, version, define = [0], ["1.0"], ["X"]
    asm.rsp_lines = lambda _name, _drop=(): ([f'-r:"{dep}"', f'/additionalfile:"{analyzer}"', f"-define:{define[0]}"] + extra[0], [src])

    def fake_run(args, **kwargs):
        if args[-1] == "-version":
            return SimpleNamespace(returncode=0, stdout=version[0], stderr="")
        calls[0] += 1
        rsp = open(args[-1][1:]).read().splitlines()
        for flag in rsp:
            if flag.startswith("-out:"):
                open(flag.split('"')[1], "wb").write(f"ref-{calls[0]}".encode())
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    asm.subprocess.run = fake_run
    with contextlib.chdir(root), patch.dict(os.environ, KIT_CACHE_DIR=cache_root):
        check("kit-asm first ref build", asm.compile_run("A", refonly=True)[0], True)
        check("kit-asm unchanged ref skips", asm.compile_run("A", refonly=True)[0], True)
        check("kit-asm run count", calls[0], 1)
        open(src, "w").write("class A { int Value; }")
        asm.compile_run("A", refonly=True)
        check("kit-asm source content invalidates", calls[0], 2)
        open(dep, "wb").write(b"dep2")
        asm.compile_run("A", refonly=True)
        check("kit-asm reference content invalidates", calls[0], 3)
        define[0] = "Y"
        asm.compile_run("A", refonly=True)
        check("kit-asm define invalidates", calls[0], 4)
        version[0] = "2.0"
        asm.CSC_VERSIONS.clear()
        asm.compile_run("A", refonly=True)
        check("kit-asm compiler version invalidates", calls[0], 5)
        asm.compile_run("B", refonly=True)
        check("kit-asm assembly identity is part of cache key", calls[0], 6)
        open(analyzer, "wb").write(b"an2")
        asm.compile_run("B", refonly=True)
        check("kit-asm additional file content invalidates", calls[0], 7)
        asm.compile_run("B", refonly=True)
        check("kit-asm warm again", calls[0], 7)
        entry = asm.FRESH["B"]
        open(entry, "wb").write(b"X")
        asm.compile_run("B", refonly=True)
        check("kit-asm an entry that is not what its name says is rebuilt, not served", (calls[0], os.path.exists(entry), open(asm.FRESH["B"], "rb").read() != b"X"), (8, False, True))
        open(f"{root}/nested.rsp", "w").write("-define:Z")
        extra[0] = [f"@{root}/nested.rsp"]
        asm.compile_run("B", refonly=True); asm.compile_run("B", refonly=True)
        check("kit-asm a response file is never cached", calls[0], 10)
        extra[0] = []
        asm.compile_run("B", refonly=True)
        old_entry, stale_dir = asm.FRESH["B"], os.path.join(asm.platform.cache_path("kit-asm"), "ref", "tmpkilled")
        legacy = os.path.join(os.path.dirname(stale_dir), "old-flat.dll")
        open(legacy, "wb").close()
        os.utime(legacy, (1, 1))
        os.makedirs(stale_dir)
        os.utime(old_entry, (1, 1)); os.utime(stale_dir, (1, 1))
        os.utime(os.path.dirname(old_entry), (1, 1))
        asm.prune_refs()
        check("old flat entries expire, bucket directories survive", (os.path.exists(legacy), os.path.isdir(os.path.dirname(old_entry))), (False, True))
        check("kit-asm an entry unused for two weeks and a killed compile's folder are pruned", (os.path.exists(old_entry), os.path.exists(stale_dir)), (False, False))
    asm.rsp_lines, asm.subprocess.run = old_rsp, old_run
    for key, value in old.items():
        setattr(asm, key, value)


if fails:
    raise SystemExit("\n".join(f"✗ {failure}" for failure in fails))
print("✓ kit-asm ref cache content keys and warm skips")
