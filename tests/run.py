#!/usr/bin/env python3
"""Run every native self-check with the current Python, preserving every failure."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import subprocess
import sys
import time


def run_check(path):
    started = time.monotonic()
    result = subprocess.run([sys.executable, str(path)], capture_output=True, text=True, encoding='utf-8', errors='replace',
                            env=dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1'))
    return path.name, result.returncode, result.stdout + result.stderr, time.monotonic() - started


def main():
    root = Path(__file__).resolve().parent
    paths = sorted(root.glob('*-check.py'))
    if not paths:
        print('✗ no self-checks found')
        return 1
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run_check, paths))
    failed = 0
    for name, code, output, seconds in results:
        print(f'{"✓" if code == 0 else "✗"} {name} · {seconds:.2f}s · exit {code}')
        if code or 'skipped' in output:
            print(output.rstrip())
        failed += code != 0
    print(f'{"✗" if failed else "✓"} {len(results)} checks · {failed} failed · {time.monotonic() - started:.2f}s')
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
