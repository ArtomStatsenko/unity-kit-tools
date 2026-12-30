"""Release discovery, quiet automation, confirmation and real fast-forward updates without network access."""
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from unittest.mock import patch
from urllib.error import HTTPError

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
import kit_update as updates

menu = runpy.run_path(str(BIN / "kit"))["menu"]
current = updates.version()
assert updates.newer("0.10.0", "0.9.9")
assert not updates.newer("1.0.0", "1.0.0") and not updates.newer("1.0.0", "2.0.0")
assert subprocess.check_output([sys.executable, str(BIN / "kit"), "--version"], text=True).strip() == f"Unity Kit Tools v{current}"

with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, KIT_CACHE_DIR=tmp):
    cache = updates.cache()
    with patch("urllib.request.urlopen", side_effect=HTTPError("test", 404, "", {}, None)):
        assert updates.refresh() == ("", "") and not updates.available()
    for data in ({"tag_name": "v2.0.0", "draft": True}, {"tag_name": "v2.0.0", "prerelease": True},
                 {"tag_name": "v1.0.0/../../file"}, {"tag_name": "v1.2.3-beta"}, {}, []):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(data).encode())):
            try:
                updates.release()
            except ValueError:
                pass
            else:
                raise AssertionError(data)

    with patch("urllib.request.urlopen", return_value=io.BytesIO(b'{"tag_name":"v99.1.0","body":"notes"}')):
        assert updates.refresh() == ("99.1.0", "notes")
    assert updates.available() == "99.1.0"
    with patch.object(updates, "interactive", return_value=True), patch("subprocess.Popen") as launch, \
            patch.dict(os.environ, KIT_NO_UPDATE_CHECK=""):
        assert updates.start() and not launch.called
        os.utime(cache, (1, 1))
        assert updates.start() and launch.call_count == 1
        cache.with_suffix(".lock").touch()
        assert updates.start() and launch.call_count == 1
        with patch.dict(os.environ, KIT_NO_UPDATE_CHECK="1"):
            assert not updates.start()
        with patch("atexit.register") as register, patch.object(sys, "argv", ["kit-test", "quick"]):
            updates.notify()
            notice = register.call_args.args[0]
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                notice()
            assert "v99.1.0" in stderr.getvalue() and "kit update" in stderr.getvalue()
    with patch.object(updates, "start") as start:
        for arg in ("--json", "--progress=jsonl", "--help", "--capabilities", "--list"):
            with patch.object(sys, "argv", ["kit-test", arg]):
                updates.notify()
        start.assert_not_called()
    with patch.dict(os.environ, {}, clear=True), patch.object(sys.stdin, "isatty", return_value=True), \
            patch.object(sys.stdout, "isatty", return_value=True), patch.object(sys.stderr, "isatty", return_value=True):
        assert updates.interactive()
        for marker in ("UT_STATUS_FILE", "CI", "CODEX_THREAD_ID", "CLAUDECODE", "CURSOR_AGENT"):
            with patch.dict(os.environ, {marker: "1"}):
                assert not updates.interactive()

    output = io.StringIO()
    with contextlib.redirect_stdout(output), patch.object(sys.stdin, "isatty", return_value=True), \
            patch.object(output, "isatty", return_value=True), patch.object(sys, "argv", ["kit"]), \
            patch.object(updates, "start", return_value=True), patch.dict(menu.__globals__, _read_key=lambda *a, **kw: "u"), \
            patch.object(updates, "update", return_value=0) as update:
        assert menu() == 0
        update.assert_called_once_with()
        assert "Update available · v99.1.0" in output.getvalue()

    output = io.StringIO()
    with patch.object(updates, "release", return_value=("99.1.0", "Changes\x1b[31m")), \
            patch.object(updates, "interactive", return_value=True), patch.object(updates, "install") as install, \
            patch("kit_preview.confirm", side_effect=[False, True]) as confirm, contextlib.redirect_stdout(output):
        with patch.object(sys, "argv", ["kit", "update", "--check"]):
            assert menu() == 0
            confirm.assert_not_called()
        assert updates.update() == 0
        install.assert_not_called()
        assert updates.update() == 0
        install.assert_called_once_with("99.1.0")
        assert "Changes" in output.getvalue() and "\x1b" not in output.getvalue()
    with patch.object(updates, "release", side_effect=TimeoutError("offline")), contextlib.redirect_stderr(io.StringIO()):
        assert updates.update(check=True) == 1 and updates.available() == "99.1.0"

    with patch.object(updates, "SOURCE", False), patch("subprocess.run") as pip, \
            patch.object(updates, "version", return_value="1.0.1"):
        updates.install("1.0.1")
        assert pip.call_args.args[0] == [sys.executable, "-P", "-m", "pip", "install", "--upgrade",
                                        updates.URL + "/archive/refs/tags/v1.0.1.zip"]
        assert pip.call_args.kwargs["check"]

    origin, checkout = Path(tmp) / "origin", Path(tmp) / "checkout"
    origin.mkdir()
    def git(*args, cwd=origin):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=cwd, check=True, capture_output=True,
                       env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})

    git("init", "-b", "main")
    def commit(version):
        (origin / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
        git("add", "pyproject.toml")
        git("commit", "-m", version)

    commit("1.0.0")
    git("clone", origin.as_uri(), str(checkout), cwd=Path(tmp))
    commit("1.0.1")
    git("tag", "v1.0.1")
    commit("1.0.2")
    with patch.object(updates, "ROOT", checkout), patch.object(updates, "URL", origin.as_uri()):
        def refused():
            try:
                updates.install("1.0.1")
            except ValueError:
                assert updates.version() == "1.0.0"
            else:
                raise AssertionError("Unsafe update allowed")
        changed = checkout / "local.txt"
        changed.write_text("keep")
        refused()
        assert changed.read_text() == "keep"
        changed.unlink()
        git("switch", "-c", "work", cwd=checkout)
        refused()
        git("switch", "main", cwd=checkout)
        with patch.object(updates, "URL", "https://example.invalid/other"):
            refused()
        updates.install("1.0.1")
        assert updates.version() == "1.0.1"
print("✓ stable releases, quiet notifications, update confirmation and protected fast-forward")
