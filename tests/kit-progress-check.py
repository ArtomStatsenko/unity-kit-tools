"""Exercise the installed menu's keyboard workflow and kit-test's two output channels."""
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
from kit_progress import LiveProgress

with tempfile.TemporaryDirectory() as tmp:
    def run(*args):
        return subprocess.run([sys.executable, str(BIN / "kit-test"), *args], cwd=tmp,
                              capture_output=True, encoding="utf-8", timeout=10)

    plain = run()
    assert plain.returncode == 1 and plain.stdout.splitlines()[-1].startswith("Total · ")
    assert "\x1b" not in plain.stdout
    baseline = run("--json")
    for flags in ([], ["--json"]):
        result = run("--progress=jsonl", *flags)
        assert "\x1b" not in result.stdout + result.stderr
        assert result.returncode == baseline.returncode == 1
        events = [json.loads(line) for line in result.stderr.splitlines()]
        assert events[0]["event"] == "started" and events[-1]["event"] == "finished", events
        assert events[-1]["exit_code"] == result.returncode
        assert any("ProjectVersion.txt" in event.get("message", "") for event in events)
        assert [e["elapsed_sec"] for e in events] == sorted(e["elapsed_sec"] for e in events)
        if flags:
            assert json.loads(result.stdout) == json.loads(baseline.stdout)
        else:
            assert result.stdout == ""

    if os.name == "posix":
        import pty
        import select
        import termios

        root = Path(tmp)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        (root / "Assets").mkdir()
        (root / "Assets" / "Menu.asmdef").write_text('{"name":"Menu"}', encoding="utf-8")
        (root / "Assets" / "Added.cs").touch()
        project = root / "Menu.csproj"
        project.write_text('<Project>\n  <ItemGroup>\n    <Compile Include="Assets/Old.cs" />\n  </ItemGroup>\n</Project>\n',
                           encoding="utf-8")
        master, slave = pty.openpty()
        try:
            mode_flags = termios.ICANON | termios.ECHO | termios.ISIG
            original = termios.tcgetattr(slave)[3] & mode_flags
            env = dict(os.environ, TERM="xterm", KIT_NO_UPDATE_CHECK="1")
            env.pop("NO_COLOR", None)
            asm_selected = "➤ 2. Assemblies".encode()
            sync_selected = "➤ 3. Sync C# projects".encode()
            for steps, command, expected_code, expected_output in (
                ([(b"Q  Quit", b"1"), (b"Quick check", b"\r")], b"kit-test quick", 1, b"ProjectVersion.txt"),
                ([(b"Q  Quit", b"1"), (b"0  Back", b"1")], b"kit-test quick", 1, b"ProjectVersion.txt"),
                ([(b"Q  Quit", b"1"), (b"Thorough check", b"2")], b"kit-test\r\n", 1, b"ProjectVersion.txt"),
                ([(b"Q  Quit", b"1"), (b"Preview test plan", b"3")], b"kit-test --plan", 1, b"ProjectVersion.txt"),
                ([(b"Q  Quit", b"2"), (b"0  Back", b"\r")], b"kit-asm check", 1, b"ProjectVersion.txt"),
                ([(b"Q  Quit", b"2"), (b"0  Back", b"0\x1b[B"), (sync_selected, b"\r")],
                 b"kit-csproj", 0, b"\033[1;36m" + sync_selected),
                ([(b"Q  Quit", b"2"), (b"Esc / 0  Back", b"\x1b"), (asm_selected, b"3")],
                 b"kit-csproj", 0, b"\033[1;36m" + asm_selected),
            ):
                with subprocess.Popen([sys.executable, str(BIN / "kit")], cwd=tmp, env=env,
                                      stdin=slave, stdout=slave, stderr=slave) as menu:
                    output = b""
                    try:
                        for marker, key in steps:
                            while marker not in output:
                                assert select.select([master], [], [], 5)[0], output
                                output += os.read(master, 8192)
                            os.write(master, key)
                        code = menu.wait(timeout=5)
                        while select.select([master], [], [], 0)[0]:
                            output += os.read(master, 8192)
                        assert code == expected_code and expected_output in output, output
                        assert b"\x1b[?1049l" in output and command in output
                    finally:
                        if menu.poll() is None:
                            menu.kill()
            assert 'Compile Include="Assets/Added.cs"' in project.read_text(encoding="utf-8")
            assert termios.tcgetattr(slave)[3] & mode_flags == original

            files = {
                "ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 6000.0.1f1\n",
                "Editor/Data/Resources/Scripting/DotNetSdkRoslyn/csc.dll": "",
                "Library/Bee/artifacts/Editor.dag/Menu.rsp": '-r:"/example/nunit.framework.dll"\n',
                "Assets/Menu.asmdef": json.dumps({"name": "Menu", "includePlatforms": ["Editor"]}),
                "Assets/Added.cs": "class MenuTests\n{\n    [Test]\n    public void Check() {}\n}\n",
                "tools/git": '#!/bin/sh\nif [ "$*" = "add --renormalize ." ]; then sleep 0.4; fi\nexec "$PLAN_GIT" "$@"\n',
            }
            for file, content in files.items():
                path = root / file
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            (root / "tools/git").chmod(0o755)
            env.update(UT_UNITY=str(root / "Editor/Unity"), KIT_CACHE_DIR=str(root / "cache"),
                       PLAN_GIT=shutil.which("git"), PATH=str(root / "tools") + os.pathsep + env["PATH"])
            command = [sys.executable, str(BIN / "kit-test"), "--plan", "--all"]
            subprocess.run(command, cwd=tmp, env=env, stdout=slave, stderr=slave, check=True, timeout=10)
            output = b""
            while select.select([master], [], [], 0)[0]:
                output += os.read(master, 8192)
            assert len(set(re.findall(rb"\x1b\[36m(.{3})\x1b\[0m Check cache", output))) >= 2, output
            completed = [output.index(b"\x1b[32m" + "✓".encode() + b"\x1b[0m " + phase)
                         for phase in (b"Read asmdefs", b"Select tests", b"Check cache", b"Estimate tests", b"plan")]
            assert completed == sorted(completed), output
            command.append("--net")
            plain = subprocess.run(command, cwd=tmp, env=env, capture_output=True, text=True, check=True, timeout=10)
            assert plain.stdout.splitlines() == [
                "✓ plan · ≈1 test · 0 test asm cached · 1 on .NET · no Unity run · nothing ran"
            ], plain.stdout
            structured = subprocess.run([*command, "--json"], cwd=tmp, env=env, stdout=subprocess.PIPE, stderr=slave,
                                        text=True, check=True, timeout=10)
            assert json.loads(structured.stdout)["counts"]["estimated_tests"] == 1
            assert not (root / "Library/kit-test").exists()
        finally:
            os.close(master)
            os.close(slave)

output = io.StringIO()
live = LiveProgress(output)
live.update(".NET 1/3", 2)
live.update(".NET 1/3", 2.15)
live.write("✓ done\n")
live.write("✗ failed\n")
assert ".NET 1/3 · 2s" in output.getvalue()
assert "\033[36m⠋" in output.getvalue() and "\033[36m⠙" in output.getvalue()
assert "\033[32m✓\033[0m done\n" in output.getvalue() and "\033[31m✗\033[0m failed\n" in output.getvalue()

output = io.StringIO()
live = LiveProgress(output)
live.update(".NET active\nUnity group 1\nUnity group 2", 2, show_time=False)
live.update("Unity group 2\nUnity group 3", 2.15, show_time=False)
live.write("Total · 2s\n")
frames = output.getvalue()
assert " .NET active\r\n\033[36m⠋\033[0m Unity group 1\r\n" in frames
assert " Unity group 2\r\033[K" + "\033[A\r\033[K" * 2 in frames
assert " Unity group 3\r\033[K\033[A\r\033[KTotal · 2s\n" in frames

output = io.StringIO()
live = LiveProgress(output)
for seconds, spinner in ((2, "⠋"), (2.15, "⠙")):
    offset = output.tell()
    live.update("✓ .NET · 71/71 asm done\nUnity group 1", seconds, show_time=False)
    frame = output.getvalue()[offset:]
    assert f"\033[36m{spinner}\033[0m Unity group 1" in frame
    assert (".NET" in frame) == (seconds == 2)
assert "\033[32m✓\033[0m .NET · \033[36m71/71 asm done\033[0m" in output.getvalue()
offset = output.tell()
live.update("✓ .NET · 71/71 asm done\n✗ Unity group 1 · 1 failed", 2.3, show_time=False)
assert output.getvalue()[offset:] == "\r\033[K\033[31m✗\033[0m Unity group 1 · \033[31m1 failed\033[0m"
offset = output.tell()
live.update("✓ .NET · 71/71 asm done\n✗ Unity group 1 · 1 failed", 2.5, show_time=False)
assert output.tell() == offset
print("✓ menu, terminal progress and JSON Lines diagnostics")
