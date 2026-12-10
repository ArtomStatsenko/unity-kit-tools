#!/usr/bin/env python3
"""The cached preview, interactive confirmation and direct fix share the branch plan."""
import contextlib
import io
import os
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

    def invoke(command, answer=None, expected=0, *, base="base"):
        flags = [command, "--base", base] + (["--json"] if answer is None else [])
        with contextlib.redirect_stdout(io.StringIO()) as out, patch.object(sys.stdin, "isatty", return_value=True), \
                patch.object(out, "isatty", return_value=True), patch.dict(os.environ, CI=""), \
                patch("kit_preview._read_key", side_effect=answer if callable(answer) else lambda _: answer) as prompt:
            try:
                asm["main"](flags)
            except SystemExit as stop:
                assert stop.code == expected, (stop.code, out.getvalue())
            else:
                raise AssertionError("missing command exit code")
            assert prompt.called == (answer is not None)
        return dict(asm["JSON_RESULT"])

    def changes(base):
        asm["LAST_BASE"] = base
        return [path], "test base"

    with patch.dict(asm, setup=lambda: None, load=lambda: (info, {}), branch_changes=changes,
                    touched=lambda *_: (["A", "B"], {path}), sdk_roslyn=lambda: ("sdk", "", []),
                    unity_version=lambda: "unity", template_note=lambda: "", rebuild=rebuild,
                    scan_usings=scans, scan=refs, missing_refs=lambda *_: {},
                    verify_edits=verify, fingerprint=lambda _, **kwargs: source.read_text()):
        assert not invoke("check", expected=1)["cached"]
        assert invoke("check", "", expected=1)["cached"] and source.read_text() == original
        assert invoke("check", "n", expected=1)["cached"] and source.read_text() == original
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
        invoke("check", concurrent_edit, expected="✗ " + asm["CHANGED"] + " · nothing edited, rerun", base="other")
        assert source.read_text().startswith("// user edit")

        source.write_text("class A {}\n")
        refs.return_value = ({"B": ["Unused.Ref"]}, {}, {})
        refs_before = refs.call_count
        assert not invoke("check", expected=1, base="refs-only")["cached"]
        with patch.dict(asm, apply_removals=Mock(return_value=[]), verify_edits=lambda paths: paths == ["B/test.asmdef"]):
            result = invoke("fix", base="refs-only")
            assert result["cached"] and result["verified"] and refs.call_count == refs_before + 1
            asm["apply_removals"].assert_called_once_with(info, {}, {"B": ["Unused.Ref"]})

    conditional = "#if UNITY_EDITOR\nusing Safe;\n#endif\nusing Held;\n#if !UNITY_EDITOR\nclass A : OnlyOnMobile {}\n#endif\n"
    source.write_text(conditional)
    hits = [(path, 2, "using Safe;")]
    def apply_confirmed(plan):
        assert plan == {"A": [[path, 2, "using Safe;"]]}
        source.write_text(conditional.replace("using Safe;\n", ""))
    with patch.dict(asm, setup=lambda: None, load=lambda: (info, {}), branch_changes=changes,
                    touched=lambda *_: (["A"], {path}), sdk_roslyn=lambda: ("sdk", "", []),
                    unity_version=lambda: "unity", template_note=lambda: "", rebuild=rebuild,
                    scan_usings=lambda *_: ([("A", path, 2), ("A", path, 4)], {}),
                    plan_remaining_usings=Mock(return_value={"A": hits}), apply_remaining_usings=apply_confirmed,
                    scan=lambda *_: ({}, {}, {}), missing_refs=lambda *_: {}, verify_edits=verify,
                    fingerprint=lambda _, **kwargs: source.read_text()):
        preview = invoke("check", expected=1)
        assert sorted((u["line"], u["held"]) for u in preview["usings"]) == [(2, False), (4, True)]
        assert source.read_text() == conditional
        applied = invoke("fix")
        assert applied["cached"] and applied["verified"] and applied["usings"] == preview["usings"]
        assert "using Held;" in source.read_text() and "using Safe;" not in source.read_text()
        asm["plan_remaining_usings"].assert_called_once()

print("✓ check confirmation, disk cache reuse, invalidation and reference rescans")
