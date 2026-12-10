#!/usr/bin/env python3
"""Terminal confirmation applies the displayed plan once and preserves machine-readable previews."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
from unittest.mock import Mock, patch

asm = runpy.run_path(str(Path(__file__).resolve().parents[1] / "bin/kit-asm"))["main"].__globals__
source = Path("Assets/A/Test.cs")
definition = Path("Assets/A/A.asmdef")
meta = Path("Assets/B/B.asmdef.meta")
code = "using B;\nusing C;\nclass Test {}\n"
guid = "b" * 32
initial = json.dumps({"name": "A", "references": ["B", "C"]}, indent=2) + "\n"

with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
    source.parent.mkdir(parents=True)
    for name in ("B", "C"):
        path = Path(f"Assets/{name}/{name}.asmdef")
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"name": name}))
        Path(str(path) + ".meta").write_text("guid: " + name.lower() * 32)
    scans = Mock(return_value=({"A": ["B", "C"]}, {}, {}))
    usings = Mock(return_value=([("A", source.as_posix(), 1), ("A", source.as_posix(), 2)], {}))
    rewrite = Mock(wraps=asm["rewrite_references"])

    def verify(paths):
        assert len(paths) == 1
        asm["EDITED"].clear()
        return True

    def invoke(args, answer=None, *, stdin=True, stdout=True, ci="", stale=False):
        asm["REPORT"] = None
        output = io.StringIO()
        def respond(question):
            assert question.endswith("[y/N] ") and output.getvalue()
            if answer is EOFError:
                return ""
            if callable(answer):
                return answer()
            return answer
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()), \
                patch.object(sys.stdin, "isatty", return_value=stdin), patch.object(output, "isatty", return_value=stdout), \
                patch.dict(os.environ, CI=ci), patch("kit_preview._read_key", side_effect=respond) as prompt:
            try:
                asm["main"](args)
            except SystemExit as stop:
                if stale:
                    assert "changed" in str(stop.code), stop.code
                else:
                    assert stop.code == 0, (stop.code, output.getvalue())
            else:
                assert not stale
            assert prompt.call_count == int(answer is not None), (args, prompt.call_count)

    with patch.dict(asm, setup=lambda: None, template_root=lambda: None, template_note=lambda: "",
                    unity_version=lambda: "test", sdk_roslyn=lambda: ("test", "", []), DAG=tmp, REPO=tmp, BASE=tmp,
                    branch_changes=lambda _: ([source.as_posix()], "base main"), rebuild=lambda _: None,
                    read_cache=lambda: {}, cache_result=lambda *args: None, verify_edits=Mock(side_effect=verify),
                    scan=scans, scan_usings=usings, rewrite_references=rewrite):
        for args, plan, file, original in [
            (["refs", "--only", "B"], scans, definition, initial),
            (["usings", "--only", "B"], usings, source, code),
            (["normalize-refs", "guid"], rewrite, definition, initial),
        ]:
            source.write_text(code)
            definition.write_text(initial)
            for answer in ("n", "", EOFError, "Y"):
                file.write_text(original)
                plan.reset_mock()
                asm["verify_edits"].reset_mock()
                invoke(args, answer)
                assert plan.call_count == 1, (args, "analysis repeated")
                if answer == "Y":
                    if args[0] == "normalize-refs":
                        assert json.loads(file.read_text())["references"] == ["GUID:" + guid, "GUID:" + "c"*32]
                    elif args[0] == "refs":
                        assert json.loads(file.read_text())["references"] == ["C"]
                    else:
                        assert file.read_text() == "using C;\nclass Test {}\n"
                else:
                    assert file.read_text() == original
                assert asm["verify_edits"].call_count == int(answer == "Y" and args[0] != "normalize-refs")

            file.write_text(original)
            for flags, mode in [(["--json"], {}), ([], {"stdin": False}), ([], {"stdout": False}), ([], {"ci": "1"})]:
                invoke(args + flags, **mode)
                assert file.read_text() == original
            if args[0] == "usings":
                invoke(args + ["--list"])
                assert file.read_text() == original
            def modify():
                if args[0] == "normalize-refs":
                    meta.write_text("guid: " + "d"*32)
                else:
                    source.write_text(code + "// concurrent edit\n")
                return "y"
            invoke(args, modify, stale=True)
            assert file.read_text() == (code + "// concurrent edit\n" if file == source else original)
            meta.write_text("guid: " + guid)
            invoke(args + ["--apply"])

        scans.return_value = ({}, {}, {})
        usings.return_value = ([], {})
        definition.write_text(json.dumps({"name": "A", "references": []}))
        for command in (["refs"], ["usings"], ["normalize-refs", "guid"]):
            invoke(command)

print("✓ refs, usings and normalize-refs confirmation, scope, stale input and non-interactive modes")
