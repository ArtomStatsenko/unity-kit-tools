"""Send Tab to an isolated zsh line editor; inspect the line without executing it."""
from pathlib import Path
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time

zsh = shutil.which("zsh")
if not zsh or os.name != "posix":
    print("skipped: zsh with a POSIX terminal is required")
    sys.exit(0)

import pty

source = Path(__file__).resolve().parents[1] / "completions"
sys.path.insert(0, str(source.parent / "bin"))
from kit_help import ROOTS, TOPICS

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    subprocess.run(["git", "init", "-q", "-b", "example-branch", tmp], check=True)
    subprocess.run(["git", "-c", "user.name=Example", "-c", "user.email=test@example.invalid",
                    "commit", "--allow-empty", "-qm", "fixture"], cwd=tmp, check=True)
    (root / "Assets").mkdir()
    (root / "Assets" / "Other.asmdef").write_text(json.dumps({"name": "Example.Tests"}), encoding="utf-8-sig")
    (root / "Assets" / "Broken.asmdef").write_text("{")
    (root / "Assets" / "Second.asmdef").write_text('{"name":"Second.Tests"}')
    (root / "input.txt").touch()
    pid, terminal = pty.fork()
    if pid == 0:
        os.chdir(root)
        os.environ["PATH"] = os.pathsep.join((str(source.parent / "bin"), str(Path(sys.executable).parent), os.environ["PATH"]))
        os.environ.update(COMPLETIONS=str(source), TERM="xterm", UT_SRC=str(root))
        os.execl(zsh, zsh, "-dfi")

    def until(marker):
        output = b""
        deadline = time.monotonic() + 10
        while marker not in output:
            if not select.select([terminal], [], [], max(0, deadline - time.monotonic()))[0]:
                raise AssertionError(("zsh timed out", output[-1000:]))
            output += os.read(terminal, 8192)
        return output

    try:
        os.write(terminal, b"""fpath=("$COMPLETIONS" $fpath); autoload -Uz compinit; compinit -D; KEYTIMEOUT=1; bindkey -e; bindkey '^I' complete-word; bindkey '^L' list-choices; capture() { print -rn -- "$BUFFER" > result; BUFFER=''; zle -R; print -rn -- $'\\036'; }; zle -N capture; bindkey '^X' capture; PS1=''; print -rn -- $'\\035'\n""")
        until(b"\x1d")
        cases = {
            "kit up": "kit update",
            "kit update --ch": "kit update --check",
            "kit --ver": "kit --version",
            "kit-asm nor": "kit-asm normalize-refs",
            "kit-asm normalize-refs g": "kit-asm normalize-refs guid",
            "kit-asm compile --ba": "kit-asm compile --base=",
            "kit-asm compile --base ex": "kit-asm compile --base example-branch",
            "kit-asm compile --base=ex": "kit-asm compile --base=example-branch",
            "kit-asm compile --ap": "kit-asm compile --ap",
            "kit-asm refs Ex": "kit-asm refs Example.Tests",
            "kit-unity Pl": "kit-unity PlayMode",
            "kit-unity --assembly Ex": "kit-unity --assembly Example.Tests,",
            "kit-unity --assembly Example.Tests,Se": "kit-unity --assembly Example.Tests,Second.Tests,",
            "kit-unity --names inp": "kit-unity --names input.txt",
            "kit-unity status --wa": "kit-unity status --wait",
            "kit-unity pool 3 --max-editors 4": "kit-unity pool 3 --max-editors 4",
            "kit-test aff": "kit-test affected",
            "kit-test affected --tra": "kit-test affected --transitive",
            "kit-test qui": "kit-test quick",
            "kit-test quick --pl": "kit-test quick --plan",
            "kit-test quick --plan --det": "kit-test quick --plan --details",
            "kit-test affected --base ex": "kit-test affected --base example-branch",
            "kit-test ignore --rem": "kit-test ignore --remove",
            "kit-csproj --dry-run --j": "kit-csproj --dry-run --json" if "--json" in ROOTS["kit-csproj"] else "kit-csproj --dry-run --j",
            "kit-csproj Ex": "kit-csproj Example.Tests",
            "kit-sub inp": "kit-sub input.txt",
            "kit-sub input.txt --dr": "kit-sub input.txt --dr",
            "kit-sub input.txt @inp": "kit-sub input.txt @input.txt",
            "kit-wait ma": "kit-wait mark",
        }
        menus = {
            "kit-asm normalize-refs ": {"string", "guid"},
            "kit-asm compile --": {"--base"},

        }
        if "--max-editors" in ROOTS["kit-unity"]:
            menus["kit-unity pool 3 --max-editors "] = {"1", "2", "3"}
        for tool in ("kit-asm", "kit-test", "kit-unity", "kit-wait"):
            menus[tool + " "] = {a for a in TOPICS[tool] if not a.startswith("-")}
        for line, expected in menus.items():
            os.write(terminal, line.encode() + b"\x0c\x18")
            display = until(b"\x1e").decode(errors="replace")
            display = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", " ", display)
            candidates = set(re.findall(r"[-\w]+", display))
            assert expected <= candidates, (line, expected - candidates, display)
        for line, expected in cases.items():
            os.write(terminal, line.encode() + b"\t\x18")
            output = until(b"\x1e")
            actual = (root / "result").read_text().rstrip(" ")
            assert actual == expected, (line, actual, expected, output[-500:])
    finally:
        os.close(terminal)
        os.waitpid(pid, 0)
print(f"✓ {len(menus)} candidate menus and {len(cases)} interactive zsh completions")
