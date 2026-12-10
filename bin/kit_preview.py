"""Single-key terminal confirmation for prepared edits."""
import os
import sys


def _read_key(prompt):
    if os.name == "nt":
        import msvcrt
        print(prompt, end="", flush=True)
        key = msvcrt.getwch()
        if key in ("\x00", "\xe0"):
            msvcrt.getwch()  # consume the scan code for a function or arrow key
            return ""
        return key

    import termios
    import tty
    fd = sys.stdin.fileno()
    original = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd, termios.TCSANOW)
        print(prompt, end="", flush=True)
        return os.read(fd, 1).decode("ascii", "replace")
    finally:
        termios.tcsetattr(fd, termios.TCSANOW, original)


def confirm(question):
    key = _read_key(f"{question} [y/N] ")
    print(key if key in ("y", "Y", "n", "N") else "")
    return key in ("y", "Y")
