"""Single-key terminal confirmation for prepared edits."""
import os
import sys


def _read_key(prompt, *, arrows=False):
    if os.name == "nt":
        import msvcrt

        def discard_pending_input():
            pending = msvcrt.kbhit()
            while msvcrt.kbhit():
                msvcrt.getwch()
            return pending

        if not arrows:
            discard_pending_input()
        print(prompt, end="", flush=True)
        key = msvcrt.getwch()
        if key in ("\x00", "\xe0"):
            scan = msvcrt.getwch()
            key = {"H": "up", "P": "down"}.get(scan, "unknown") if arrows else ""
        return "" if not arrows and discard_pending_input() else key

    import select
    import termios
    import tty
    fd = sys.stdin.fileno()
    original = termios.tcgetattr(fd)
    # A confirmation must not accept queued input or leave a pasted command for the shell.
    when = termios.TCSANOW if arrows else termios.TCSAFLUSH
    try:
        tty.setcbreak(fd, when)
        print(prompt, end="", flush=True)
        key = os.read(fd, 1)
        if arrows and key == b"\x1b":
            sequence = b""
            for _ in range(2):
                if not select.select([fd], [], [], 0.1)[0]:
                    break
                sequence += os.read(fd, 1)
            return {b"[A": "up", b"[B": "down", b"OA": "up", b"OB": "down"}.get(sequence, "unknown")
        if not arrows and select.select([fd], [], [], 0)[0]:
            return ""
        return key.decode("ascii", "replace")
    finally:
        termios.tcsetattr(fd, when, original)


def confirm(question):
    key = _read_key(f"{question} [y/N] ")
    print(key if key in ("y", "Y", "n", "N") else "")
    return key in ("y", "Y")
