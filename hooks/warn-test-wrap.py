#!/usr/bin/env python3
"""Warn when a test wrapper would hide its verdict or process exit code."""
import re
from _common import payload, emit


def main():
    data = payload()
    cmd = data.get('tool_input', {}).get('command', '')
    flat = cmd.replace('2>&1', '')
    for tool in ('kit-unity', 'kit-test'):
        run = r'(^|[;&|()])\s*(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*(?:[^\s;&|()]*/)?' + tool + r'(?=$|[\s;&|()])'
        if re.search(run, flat) and (re.search(run + r'[^;&|]*\|\s*(tail|head|grep)', flat) or 'PIPESTATUS' in cmd):
            emit(f'{tool}: preserve the final verdict and exit code. Avoid piping into tail/head/grep; use the report command or redirect output. Read $? in POSIX shells or $LASTEXITCODE in PowerShell; PIPESTATUS is Bash-specific.')
            return
    if 'PIPESTATUS' in cmd:
        emit('PIPESTATUS is Bash-specific; use the exit-code mechanism of the active shell (PowerShell: $LASTEXITCODE).')


if __name__ == '__main__':
    main()
