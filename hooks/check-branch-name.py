#!/usr/bin/env python3
"""Enforce a project's opt-in KIT_BRANCH_PATTERN; no branch policy by default."""
import os
import re
import subprocess
from _common import payload, emit


def main():
    pattern = os.environ.get('KIT_BRANCH_PATTERN')
    if not pattern:
        return
    data = payload()
    cmd = data.get('tool_input', {}).get('command', '')
    if re.search(r'(^|[;&|(])\s*cd\s|\s(--repo|-R|--head|-H)(\s|=)', cmd):
        return
    boundary = r'(?=$|[\s;&|()])'
    pr = bool(re.search(r'(^|[;&|()])\s*gh\s+pr\s+create' + boundary, cmd))
    push = bool(re.search(r'(^|[;&|()])\s*git\s+push' + boundary, cmd))
    if not (pr or push):
        return
    if push and re.search(r'\s\S+:\S+', cmd):
        return  # explicit refspec may target another branch
    try:
        allowed = re.compile(pattern)
    except re.error:
        emit('KIT_BRANCH_PATTERN is not a valid regular expression; correct the hook configuration.', deny=pr)
        return
    try:
        result = subprocess.run(['git', 'branch', '--show-current'], cwd=data.get('cwd') or None,
                                capture_output=True, text=True, encoding="utf-8")
    except OSError:
        return
    branch = result.stdout.strip()
    if result.returncode == 0 and branch and not allowed.fullmatch(branch):
        emit(f"Branch '{branch}' does not match KIT_BRANCH_PATTERN={pattern}. Rename the branch or update this project's policy.", deny=pr)


if __name__ == '__main__':
    main()
