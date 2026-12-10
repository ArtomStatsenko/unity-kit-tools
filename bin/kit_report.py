#!/usr/bin/env python3
"""What a finished Unity test run left behind, for kit-unity report / log --errors and kit-test --report.

  kit-report failures XML [regex …]   each failed test (or fixture) with its message and stack, paths from Assets/;
                                      the count last
  kit-report errors LOG [limit]       the compile errors in a Unity log, each once

Exit: 0 nothing failed / no error · 2 some · 1 the file is missing or unreadable.
"""
import json
import re
import sys
import xml.etree.ElementTree as ET

ERROR = re.compile(r"error CS\d+|Compilation failed|Assembly.*will not be loaded|another Unity instance")
FRAME_NOISE = re.compile(r" \[0x[0-9a-f]+\]")
NO_SOURCE = re.compile(r" in <[0-9a-f]+>:0$|^at \(wrapper ")
ARGS = re.compile(r"^(at \S+) \([^()]*\)")  # a frame's parameter types: the file and line say where
ROOT = re.compile(r"(?<= in )\S*?/(?=(?:Assets|Packages|Library)/)")  # the mirror's root: a path as in the checkout


def failures(path):
    """{full name: (message, stack)} of the failed test cases, and of the fixtures that failed on their own (a
    OneTimeSetUp or TearDown: site is not Child), in the file's order."""
    found = {}
    root = ET.parse(path).getroot()
    if root.tag != "test-run":
        raise ValueError("expected NUnit test-run XML")
    for node in root.iter():
        own_suite = node.tag == "test-suite" and node.get("site") != "Child" and (
            node.find("failure") is not None or node.get("site") is not None)
        if node.get("result") in ("Failed", "Inconclusive") and (node.tag == "test-case" or own_suite):
            name = node.get("fullname") or node.get("name") or "?"
            found[name] = (node.findtext("failure/message") or node.findtext("reason/message") or "",
                           node.findtext("failure/stack-trace") or "")
    if not found and root.get("result") in ("Failed", "Inconclusive"):
        found[root.get("fullname") or "test-run"] = (root.findtext("failure/message") or root.get("result"), "")
    if not found and any(int(root.get(key, "0")) > 0 for key in ("failed", "inconclusive")):
        raise ValueError("NUnit reports failures without any failure details")
    return found


def show(name, message, stack):
    out = sys.stdout  # as it is now: a caller may have redirected it
    out.write(f"✗ {name}\n")
    for line in message.strip().splitlines():
        out.write(f"    {line.rstrip()}\n")
    frames = [ARGS.sub(r"\1()", ROOT.sub("", FRAME_NOISE.sub("", line.strip()))) for line in stack.strip().splitlines()]
    ours = [frame for frame in frames if not NO_SOURCE.search(frame)]  # a library's frames (NSubstitute, NUnit, reflection) say nothing
    for frame in ours or frames[:1]:
        out.write(f"      {frame}\n")


def errors(path):
    """The log's compile errors, each once (Unity repeats each as plain text and as a ##utp: event)."""
    seen = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        if ERROR.search(line) and not line.startswith("##utp:"):
            seen.setdefault(line.rstrip(), None)
    return list(seen)


def json_result(tool, action, code, **fields):
    print(json.dumps(dict(schema_version=1, tool=tool, action=action, exit_code=code, **fields), allow_nan=False))
    return code


def main(args, as_json=False):
    if len(args) < 2 or args[0] not in ("failures", "errors"):
        sys.exit(__doc__.strip())
    try:
        if args[0] == "errors":
            lines, limit = errors(args[1]), int(args[2]) if len(args) > 2 else 0
            for line in lines[:limit or None]:
                print(line)
            if limit and len(lines) > limit:
                print(f"… and {len(lines) - limit} more")
            return 2 if lines else 0
        found = failures(args[1])
    except (OSError, ET.ParseError, ValueError) as error:
        if as_json:
            return json_result("kit-unity", "report", 1, status="unreadable", path=args[1], error=str(error))
        print(f"✗ {args[1]}: {error}")
        return 1
    patterns = []
    for each in args[2:]:  # a name typed is a regex, or a literal when it is none: a failure's name has parentheses
        try:
            patterns.append(re.compile(each))
        except re.error:
            patterns.append(re.compile(re.escape(each)))
    picked = {name: record for name, record in found.items() if not patterns or any(p.search(name) for p in patterns)}
    if as_json:
        return json_result("kit-unity", "report", 2 if picked else 0, path=args[1],
                           total_failures=len(found), failures=[dict(name=name, message=message, stack=stack)
                                                               for name, (message, stack) in picked.items()])
    for name, (message, stack) in picked.items():
        show(name, message, stack)
    which = f" of {len(found)} failed match" if patterns else " failed"
    print(f"{'✗' if picked else '✓'} {len(picked) or 'none'}{which} · {args[1]}")
    return 2 if picked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
