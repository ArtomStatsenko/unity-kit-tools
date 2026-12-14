#!/usr/bin/env python3
"""The cached preview, interactive confirmation and direct fix share the branch plan."""
import contextlib
from concurrent.futures import ThreadPoolExecutor
import io
import os
import re
from pathlib import Path
import runpy
import sys
import tempfile
from unittest.mock import Mock, patch

script = Path(__file__).resolve().parents[1] / "bin/kit-asm"
asm = runpy.run_path(str(script))["check"].__globals__

with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
    source = Path("A/File.cs")
    source.parent.mkdir()
    original = "using Unused;\nclass A {}\n"
    source.write_text(original)
    path = source.as_posix()
    info = {n: {"dir": n, "path": n + "/test.asmdef"} for n in ("A", "B")}
    scans = Mock(side_effect=lambda *args: ([("A", path, 1)], {}) if source.read_text() == original else ([], {}))
    refs = Mock(return_value=({}, {}, {}))
    rebuild = Mock()

    def verify(paths):
        assert paths == [path]
        asm["EDITED"].clear()
        return True

    def invoke(command, answer=None, expected=0, *, base="base", details=False, expect_prompt=True):
        flags = [command, "--base", base] + (["--json"] if answer is None else [])
        if details:
            flags.append("--details")
        with contextlib.redirect_stdout(io.StringIO()) as out, patch.object(sys.stdin, "isatty", return_value=True), \
                patch.object(out, "isatty", return_value=True), patch.dict(os.environ, CI=""), \
                patch("kit_preview._read_key", side_effect=answer if callable(answer) else lambda _: answer) as prompt:
            try:
                asm["main"](flags)
            except SystemExit as stop:
                assert stop.code == expected, (stop.code, out.getvalue())
            else:
                raise AssertionError("missing command exit code")
            assert prompt.called == (answer is not None and expect_prompt)
        invoke.text = out.getvalue()
        return dict(asm["JSON_RESULT"])

    def changes(base):
        asm["LAST_BASE"] = base
        return [path], "test base"

    with patch.dict(asm, setup=lambda: None, load=lambda: (info, {}), branch_changes=changes,
                    touched=lambda *_: (["A", "B"], {path}), sdk_roslyn=lambda: ("sdk", "", []),
                    unity_version=lambda: "unity", template_note=lambda: "", rebuild=rebuild,
                    scan_usings=scans, scan=refs, missing_refs=lambda *_: {},
                    verify_edits=verify, input_snapshot=lambda _, **kwargs: {path: source.read_text()}):
        assert not invoke("check", expected=1)["cached"]
        assert "Check result · remove 1 import ·" in invoke.text and "0 refs" not in invoke.text
        assert invoke("check", "", expected=1)["cached"] and source.read_text() == original
        for answer in ("n", "N", "\r", "\n"):
            assert invoke("check", answer, expected=0)["cached"] and source.read_text() == original
        for stdin, stdout, ci in ((False, True, ""), (True, False, ""), (True, True, "true")):
            with patch.dict(asm, LIVE=None, CHECK_SUMMARY=None), contextlib.redirect_stdout(io.StringIO()) as out, \
                    patch.object(sys.stdin, "isatty", return_value=stdin), patch.object(out, "isatty", return_value=stdout), \
                    patch.dict(os.environ, CI=ci), patch("kit_preview._read_key") as prompt:
                assert asm["cli"](["check", "--base", "base"]) == 1
                assert not prompt.called and source.read_text() == original
        assert invoke("fix")["verified"] and source.read_text() == "class A {}\n"
        assert scans.call_count == 1 and [call.args[2] for call in refs.call_args_list] == [["A", "B"], ["A"]]
        assert not invoke("check")["cached"]  # the applied edit invalidated the old plan
        assert invoke("fix")["cached"] and not invoke("fix")["edited"]
        assert scans.call_count == 2 and refs.call_count == 3

        source.write_text(original)
        rebuilt = rebuild.call_count
        assert invoke("check", "y", base="other")["verified"]
        assert source.read_text() == "class A {}\n"
        assert rebuild.call_count == rebuilt + 1 and scans.call_count == 3
        source.write_text(original)
        def concurrent_edit(_):
            source.write_text("// user edit\n" + original)
            return "y"
        invoke("check", concurrent_edit, expected="✗ 1 C# file changed · nothing edited, rerun", base="other")
        assert source.read_text().startswith("// user edit")

        def change_during_analysis(*_):
            source.write_text("// user edit\n" + original)
            return {}, {}, {}

        for phase in ("rebuild", "scan"):
            source.write_text(original)
            cache_before = asm["read_cache"]()
            refs_before = refs.call_count
            with patch.dict(asm, {phase: Mock(side_effect=change_during_analysis)}):
                invoke("check", "y", base="stale", details=True, expect_prompt=False,
                       expected=f"✗ 1 C# file changed · nothing edited, rerun\n    modified  {path}")
            assert "➤ Removals" not in invoke.text
            assert refs.call_count == refs_before
            assert asm["read_cache"]() == cache_before
            assert source.read_text() == "// user edit\n" + original

        source.write_text("class A {}\n")
        refs.return_value = ({"B": ["Unused.Ref"]}, {}, {})
        refs_before = refs.call_count
        assert not invoke("check", expected=1, base="refs-only")["cached"]
        with patch.dict(asm, apply_removals=Mock(return_value=[]), verify_edits=lambda paths: paths == ["B/test.asmdef"]):
            result = invoke("fix", base="refs-only")
            assert result["cached"] and result["verified"] and refs.call_count == refs_before + 1
            asm["apply_removals"].assert_called_once_with(info, {}, {"B": ["Unused.Ref"]})

        refs.return_value = ({}, {}, {})
        source.write_text(original)
        for answer, expected, verdict in (("n", 0, "! remove 1 import"), ("y", 0, "1 file changed and verified")):
            with patch.dict(asm, CHECK_SUMMARY=None), contextlib.redirect_stdout(io.StringIO()) as out, \
                    patch.object(sys.stdin, "isatty", return_value=True), patch.object(out, "isatty", return_value=True), \
                    patch.dict(os.environ, CI="", NO_COLOR=""), patch("kit_preview._read_key", return_value=answer):
                assert asm["cli"](["check", "--base", "summary"]) == expected
                lines = out.getvalue().splitlines()
                assert lines[-3] == "Check result" and verdict in lines[-2], lines
                assert re.fullmatch(r"Total · (?:\d+m)?\d+s", lines[-1])
                assert len(re.findall(r"\b(?:\d+m)?\d+s\b", out.getvalue())) == 1
                assert "\x1b[" not in out.getvalue()

    with patch.dict(asm, TMP=tmp, required_usings_analyzer=lambda _: None, probe_usings=lambda *_: []):
        for imports in ("using A;", "using A;\nusing B;"):
            source.write_text(imports + "\nclass C {}\n")
            with contextlib.redirect_stdout(io.StringIO()) as report:
                asm["plan_remaining_usings"](info, ["A"], [path], {}, {})
            lines = report.getvalue().splitlines()
            assert len(lines) == 1 and lines[0].startswith("✓ Verify remaining imports · 0 safe removals ·"), lines

    conditional = "#if UNITY_EDITOR\nusing Safe;\n#endif\nusing Held;\n#if !UNITY_EDITOR\nclass A : OnlyOnMobile {}\n#endif\n"
    source.write_text(conditional)
    other = Path("A/Outside.cs")
    other.write_text("#if UNITY_EDITOR\nusing Outside;\n#endif\n")
    hits = [(path, 2, "using Safe;")]
    def apply_confirmed(plan):
        assert plan == {"A": [[path, 2, "using Safe;"]]}
        source.write_text(conditional.replace("using Safe;\n", ""))
    with patch.dict(asm, setup=lambda: None, load=lambda: (info, {}), branch_changes=changes,
                    touched=lambda *_: (["A"], {path}), sdk_roslyn=lambda: ("sdk", "", []),
                    unity_version=lambda: "unity", template_note=lambda: "", rebuild=rebuild,
                    scan_usings=lambda *_: ([("A", path, 2), ("A", path, 4), ("A", other.as_posix(), 2)], {}),
                    plan_remaining_usings=Mock(return_value={"A": hits}), apply_remaining_usings=apply_confirmed,
                    scan=lambda *_: ({}, {}, {}), missing_refs=lambda *_: {}, verify_edits=verify,
                    input_snapshot=lambda _, **kwargs: {path: source.read_text()}):
        preview = invoke("check", expected=1)
        assert sorted((u["line"], u["held"]) for u in preview["usings"]) == [(2, False), (4, True)]
        assert source.read_text() == conditional
        assert "Kept for #if · 1 import" in invoke.text
        assert "using Held;" not in invoke.text and "using Safe;" in invoke.text
        cache = asm["read_cache"]()
        # Older caches included held imports from other files in the same assembly.
        cache["check ['A']"]["with_if"].append([other.as_posix(), 2])
        asm["write_cache"](cache)
        assert invoke("check", expected=1, details=True)["cached"]
        assert "using Held;" in invoke.text and "Outside.cs" not in invoke.text
        assert "Kept for #if · 1 import" in invoke.text
        applied = invoke("fix")
        assert applied["cached"] and applied["verified"] and applied["usings"] == preview["usings"]
        assert "using Held;" in source.read_text() and "using Safe;" not in source.read_text()
        asm["plan_remaining_usings"].assert_called_once()

with ThreadPoolExecutor(1) as pool, contextlib.redirect_stdout(io.StringIO()) as report, patch.dict(asm, LIVE=report):
    asm["run_all"](pool, lambda ok: (ok, []), [True, False, None], "Compile baseline",
                   lambda row: row[0] is not True, hit_marker="✗", summary=asm["compiled_summary"])
assert "\033[31m✗\033[0m Compile baseline · \033[31m1 asm compiled · 1 failed · 1 skipped\033[0m" in report.getvalue()

for code, result, color in ((0, "✓ no verified removals", "32"), (1, "✗ remove 1 import", "31"),
                            (130, "! Interrupted", "33")):
    with contextlib.redirect_stdout(io.StringIO()) as out, patch.dict(asm, LIVE=True):
        summary = asm["CheckSummary"]()
        summary.result = result
        summary.show(code, None)
        assert f"\033[1;34mCheck result\033[0m\n\033[{color}m{result}\033[0m\nTotal · " in out.getvalue()

# Detailed rows keep each import location and assembly dependency list together.
locations = [(f"Assets/{folder}/Shared.cs", n, f"using N{n};")
             for folder in ("A", "B") for n in range(1, 77)]
held = {(p, n) for p, n, _ in locations}
for details in (False, True):
    with contextlib.redirect_stdout(io.StringIO()) as report:
        assert not asm["report_check"](False, {}, locations, held, {}, {}, {}, {"App": ["X", "Y"]}, False, details)
    lines = report.getvalue().splitlines()
    assert "152 imports · 2 refs in 1 asm" in lines[0]
    assert lines[-1].startswith("✓ Check result · no verified removals")
    if details:
        assert lines[1:-1] == ["  Imports", *(f"    {p}:{n}  {directive}" for p, n, directive in locations),
                               "  References", "    App → X, Y"]
    else:
        assert len(lines) == 2 and "--details" in lines[0]
    assert len(asm["JSON_RESULT"]["usings"]) == 152

for imports, refs, header in [(locations[:1], {}, "Imports"), ([], {"App": ["Y", "X"]}, "References")]:
    with contextlib.redirect_stdout(io.StringIO()) as report:
        asm["report_check"](False, {}, imports, {(p, n) for p, n, _ in imports}, {}, {}, {}, refs, False, True)
    lines = report.getvalue().splitlines()
    row = "    App → X, Y" if refs else "    Assets/A/Shared.cs:1  using N1;"
    assert lines[1:-1] == [f"  {header}", row]

print("✓ check confirmation, disk cache reuse, invalidation and reference rescans")
