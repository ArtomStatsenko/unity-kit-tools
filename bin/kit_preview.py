"""Single-key terminal confirmation for prepared edits."""
import os
import sys


def _read_key(prompt, *, arrows=False):
    if os.name == "nt":
        import msvcrt
        print(prompt, end="", flush=True)
        key = msvcrt.getwch()
        if key in ("\x00", "\xe0"):
            scan = msvcrt.getwch()
            return {"H": "up", "P": "down"}.get(scan, "unknown") if arrows else ""
        return key

    import termios
    import tty
    fd = sys.stdin.fileno()
    original = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd, termios.TCSANOW)
        print(prompt, end="", flush=True)
        key = os.read(fd, 1)
        if arrows and key == b"\x1b":
            import select
            sequence = b""
            for _ in range(2):
                if not select.select([fd], [], [], 0.1)[0]:
                    break
                sequence += os.read(fd, 1)
            return {b"[A": "up", b"[B": "down", b"OA": "up", b"OB": "down"}.get(sequence, "unknown")
        return key.decode("ascii", "replace")
    finally:
        termios.tcsetattr(fd, termios.TCSANOW, original)


def confirm(question):
    key = _read_key(f"{question} [y/N] ")
    print(key if key in ("y", "Y", "n", "N") else "")
    return key in ("y", "Y")
