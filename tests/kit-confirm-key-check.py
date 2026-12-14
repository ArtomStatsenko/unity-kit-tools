"""A single key answers the confirmation prompt and restores the terminal."""
import os
from pathlib import Path
import subprocess
import sys

if os.name != "posix":
    print("skipped: pseudo-terminal checks require POSIX")
    raise SystemExit()

import pty
import select
import termios

bin_dir = Path(__file__).resolve().parents[1] / "bin"
command = [sys.executable, "-c", 'from kit_preview import confirm; raise SystemExit(0 if confirm("Apply?") else 1)']
for queued, keys, expected in [
    (b"", (b"y",), 0), (b"", (b"n",), 1), (b"", (b"\r",), 1), (b"", (b"\x04",), 1),
    (b"", (b"x", b"y"), 0),
    (b"", (b"local prompt % kit\nkit-test status\n", b"n"), 1),
    (b"", (b"y\nkit-test status\n", b"\r"), 1),
    (b"y\nkit-test status\n", (b"n",), 1),
]:
    master, slave = pty.openpty()
    try:
        flags = termios.ICANON | termios.ECHO | termios.ISIG
        original = termios.tcgetattr(slave)[3] & flags
        if queued:
            os.write(master, queued)
        with subprocess.Popen(command, cwd=bin_dir, stdin=slave, stdout=slave, stderr=slave) as proc:
            try:
                for key in keys:
                    output = b""
                    while b"[y/N] " not in output:
                        assert select.select([master], [], [], 5)[0], (keys, output)
                        output += os.read(master, 4096)
                    os.write(master, key)
                assert proc.wait(timeout=5) == expected, keys
            finally:
                if proc.poll() is None:
                    proc.kill()
        assert termios.tcgetattr(slave)[3] & flags == original
        assert not select.select([slave], [], [], 0)[0], (queued, keys, "input left for the shell")
    finally:
        os.close(master)
        os.close(slave)
print("✓ single-key confirmation and terminal restoration")
