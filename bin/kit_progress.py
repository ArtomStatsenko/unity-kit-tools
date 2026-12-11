"""Terminal presentation and JSON Lines progress for the kit commands."""
import json
import os
import shutil
import sys
import threading
import time


def supports_live_output(stream):
    return (stream.isatty() and os.environ.get("TERM") != "dumb" and "NO_COLOR" not in os.environ
            and (os.name != "nt" or bool(os.environ.get("WT_SESSION") or os.environ.get("ANSICON"))))


def styled(text, sgr):
    return f"\033[{sgr}m{text}\033[0m"


STATUS_COLORS = {"✓": "32", "✗": "31", "!": "33", "➤": "36"}


def phase_line(label, outcome, marker="✓", *, color=None):
    if color is None:
        color = supports_live_output(sys.stdout)
    if color:
        outcome = styled(outcome, "36" if marker == "✓" else STATUS_COLORS[marker])
        marker = styled(marker, STATUS_COLORS[marker])
    return f"{marker} {label} · {outcome}"


def total_line(seconds):
    seconds = round(seconds)
    duration = f"{seconds // 60}m{seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"
    return f"Total · {duration}"


def result_lines(heading, verdict, *, color):
    if color:
        heading = styled(heading, "1;34")
        verdict = styled(verdict, STATUS_COLORS.get(verdict[:1], "33"))
    return "", heading, verdict


class JsonProgress:
    def __init__(self, capture_stdout):
        self.started = time.monotonic()
        self.lock = threading.Lock()
        self.finished = False
        self.events = os.fdopen(os.dup(2), "w", encoding="utf-8")
        self.emit("started")
        # Native children can write directly to the inherited descriptors. Frame
        # their diagnostics too, so every line on the original stderr is JSON.
        reader, writer = os.pipe()
        self.captured = (1, 2) if capture_stdout else (2,)
        for fd in self.captured:
            os.dup2(writer, fd)
        os.close(writer)
        self.reader = threading.Thread(target=self.read_logs, args=(reader,), daemon=True)
        self.reader.start()

    def read_logs(self, fd):
        with os.fdopen(fd, encoding="utf-8", errors="replace") as stream:
            for line in stream:
                self.emit("log", message=line.rstrip("\r\n"))

    def emit(self, event, **fields):
        with self.lock:
            if self.finished:
                return
            self.finished = event == "finished"
            record = dict(schema_version=1, event=event, elapsed_sec=round(time.monotonic() - self.started, 3), **fields)
            print(json.dumps(record), file=self.events, flush=True)

    def finish(self, code):
        sys.stdout.flush()
        sys.stderr.flush()
        with open(os.devnull, "w") as sink:
            for fd in self.captured:
                os.dup2(sink.fileno(), fd)
        self.reader.join(timeout=2)
        self.emit("finished", exit_code=code)


class LiveProgress:
    """Erase the transient status before regular output, including the final verdict."""
    def __init__(self, stream):
        self.stream = stream
        self.visible = False
        self.line_start = True
        self.lock = threading.Lock()

    def write(self, text):
        with self.lock:
            if self.visible:
                self.stream.write("\r\033[K")
                self.visible = False
            size = len(text)
            if text:
                if self.line_start and text[0] in STATUS_COLORS:
                    text = styled(text[0], STATUS_COLORS[text[0]]) + text[1:]
                self.line_start = text.endswith("\n")
            self.stream.write(text)
            return size

    def update(self, status, seconds, *, show_time=True):
        frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        frame = frames[int(seconds * 10) % len(frames)]
        label = f" {status}"
        if show_time:
            label += f" · {int(seconds)}s"
        with self.lock:
            if not self.line_start:
                return
            width = shutil.get_terminal_size().columns
            self.stream.write("\r\033[K" + styled(frame, "36") + label[:max(0, width - 2)])
            self.stream.flush()
            self.visible = True

    def __getattr__(self, name):
        return getattr(self.stream, name)
