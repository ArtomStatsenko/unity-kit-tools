"""Stable GitHub releases. Only an explicit, confirmed update may change the installation."""
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import kit_platform

REPO = "ArtomStatsenko/unity-kit-tools"
URL = f"https://github.com/{REPO}"
ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(__file__).resolve().parent.name == "bin"
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")


def version():
    if SOURCE:
        import tomllib
        with (ROOT / "pyproject.toml").open("rb") as stream:
            return tomllib.load(stream)["project"]["version"]
    from importlib.metadata import version as installed
    return installed("unity-kit-tools")


def newer(latest, current):
    if not VERSION.fullmatch(latest) or not VERSION.fullmatch(current):
        raise ValueError("Expected X.Y.Z version numbers")
    return tuple(map(int, latest.split("."))) > tuple(map(int, current.split(".")))


def release():
    import json
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    request = Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                      headers={"User-Agent": "unity-kit-tools"})
    try:
        with urlopen(request, timeout=5) as response:
            data = json.loads(response.read(1024 * 1024))
    except HTTPError as error:
        if error.code == 404:
            return "", ""
        raise
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if (not isinstance(tag, str) or not tag.startswith("v") or not VERSION.fullmatch(tag[1:])
            or data.get("draft") or data.get("prerelease")):
        raise ValueError("Expected a stable vX.Y.Z release")
    return tag[1:], data["body"] if isinstance(data.get("body"), str) else ""


def cache():
    return Path(kit_platform.cache_path("unity-kit-tools")) / "latest"


def refresh():
    import tempfile
    latest, notes = release()
    path = cache()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            staged = Path(folder) / "latest"
            staged.write_text(latest, encoding="ascii")
            staged.replace(path)
    except OSError:
        pass  # A read-only cache must not prevent a manual update.
    return latest, notes


def interactive():
    return (all(stream and stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))
            and not any(os.environ.get(name) for name in (
                "CI", "UT_STATUS_FILE", "CODEX_THREAD_ID", "CODEX_CI", "CLAUDECODE", "CURSOR_AGENT", "AI_AGENT")))


def due(path, interval=86400):
    try:
        return not 0 <= time.time() - path.stat().st_mtime < interval
    except FileNotFoundError:
        return True


def start():
    if not interactive() or os.environ.get("KIT_NO_UPDATE_CHECK"):
        return False
    try:
        path = cache()
        if due(path) and due(path.with_suffix(".lock"), 3600):
            # A short command can exit before the request finishes.
            subprocess.Popen([sys.executable, str(Path(__file__).resolve())],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=os.name != "nt",
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        return True
    except OSError:
        return False


def available():
    try:
        latest = cache().read_text(encoding="ascii")
        if latest and newer(latest, version()):
            return latest
    except (OSError, ValueError, ImportError, KeyError):
        pass
    return ""


def notify():
    if any(arg in ("--json", "--progress=jsonl", "--list", "--capabilities", "--help", "-h", "--help-all", "help")
           or arg.startswith("--_") for arg in sys.argv[1:]):
        return
    if start():
        import atexit

        @atexit.register
        def notice():
            if latest := available():
                print(f"↑ Update available · v{latest} · Run kit update", file=sys.stderr)


def install(latest):
    if SOURCE:
        # Never inherit a Unity project's Git directory or index from a hook.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=ROOT, env=env, text=True).strip()

        if not (ROOT / ".git").exists() or git("branch", "--show-current") != "main":
            raise ValueError("Update the tools from their main branch")
        if git("remote", "get-url", "origin").removesuffix(".git") not in (URL, f"git@github.com:{REPO}"):
            raise ValueError(f"Expected origin to point to {URL}")
        if git("status", "--porcelain", "--untracked-files=all"):
            raise ValueError("Local changes in the tools checkout. Commit or stash them before updating")
        subprocess.run(["git", "pull", "--ff-only", "--no-rebase", "origin", f"refs/tags/v{latest}"],
                       cwd=ROOT, env=env, check=True)
    else:
        subprocess.run([sys.executable, "-P", "-m", "pip", "install", "--upgrade",
                        f"{URL}/archive/refs/tags/v{latest}.zip"], check=True)
    if version() != latest:
        raise ValueError(f"Could not verify v{latest}. Check the installation with kit --version")


def update(check=False):
    from http.client import HTTPException
    from kit_preview import confirm
    try:
        current = version()
        latest, notes = refresh()
        if not latest:
            print(f"Unity Kit Tools v{current} · No published release yet")
        elif not newer(latest, current):
            print(f"Unity Kit Tools v{current} · Up to date")
        else:
            print(f"Update available · v{current} → v{latest}")
            print(f"{URL}/releases/tag/v{latest}")
            if check:
                print("Run kit update to install")
                return 0
            if notes:
                print("".join(c for c in notes if c.isprintable() or c == "\n")[:2000])
            if not interactive():
                raise ValueError("Run kit update in an interactive terminal to confirm")
            if confirm(f"Update {ROOT if SOURCE else sys.executable} to v{latest}?"):
                install(latest)
                print(f"✓ Updated to v{latest}")
            else:
                print("Update cancelled")
        return 0
    except (OSError, HTTPException, ValueError, ImportError, KeyError, subprocess.CalledProcessError) as error:
        print(f"✗ kit update · {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    path = cache()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a+b") as lock, kit_platform.file_lock(lock, nonblocking=True):
        if due(path):
            path.with_suffix(".lock").touch()  # Back off for an hour even when offline.
            refresh()
