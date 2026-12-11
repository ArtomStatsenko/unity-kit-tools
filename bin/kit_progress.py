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


def highlight_progress_result(marker, text):
    label, separator, outcome = text.partition(" · ")
    if separator:
        return phase_line(label, outcome, marker, color=True)
    return styled(marker, STATUS_COLORS[marker]) + f" {text}"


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
    """Animate unmarked rows and erase the status before regular output."""
    def __init__(self, stream):
        self.stream = stream
        self.visible = []
        self.line_start = True
        self.lock = threading.Lock()

    def _erase(self):
        if not self.visible:
            return ""
        erase = "\r\033[K" + "\033[A\r\033[K" * (len(self.visible) - 1)
        self.visible = []
        return erase

    def _redraw(self, lines):
        if len(lines) != len(self.visible):
            return self._erase() + "\r\033[K" + "\r\n".join(lines)
        bottom = cursor = len(lines) - 1
        updates = []
        for index, (shown, current) in enumerate(zip(self.visible, lines)):
            if shown == current:
                continue
            if index != cursor:
                direction = "A" if index < cursor else "B"
                updates.append(f"\033[{abs(index - cursor)}{direction}")
            updates.append("\r\033[K" + current)
            cursor = index
        if cursor != bottom:
            updates.append(f"\033[{bottom - cursor}B")
        return "".join(updates)

    def write(self, text):
        with self.lock:
            size = len(text)
            if text:
                if self.line_start and text[0] in STATUS_COLORS:
                    text = styled(text[0], STATUS_COLORS[text[0]]) + text[1:]
                self.line_start = text.endswith("\n")
            self.stream.write(self._erase() + text)
            return size

    def update(self, status, seconds, *, show_time=True):
        frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        frame = frames[int(seconds * 10) % len(frames)]
        if show_time:
            status += f" · {int(seconds)}s"
        with self.lock:
            if not self.line_start:
                return
            width, height = shutil.get_terminal_size()
            rows = (status.splitlines() or [""])[:max(1, height)]
            lines = []
            for row in rows:
                marker, _, label = row.partition(" ")
                if marker in STATUS_COLORS:
                    lines.append(highlight_progress_result(marker, label[:max(0, width - 3)]))
                else:
                    lines.append(styled(frame, "36") + f" {row}"[:max(0, width - 2)])
            redraw = self._redraw(lines)
            if redraw:
                self.stream.write(redraw)
                self.stream.flush()
            self.visible = lines

    def __getattr__(self, name):
        return getattr(self.stream, name)
