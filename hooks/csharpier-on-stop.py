#!/usr/bin/env python3
"""Format recorded C# edits using each project's installed dotnet csharpier tool."""
import collections
import os
from pathlib import Path
import subprocess
from _common import payload, queue, session_file


def project(path):
    parents = Path(path).parent, *Path(path).parents[1:]
    for parent in parents:
        if (parent / '.config' / 'dotnet-tools.json').is_file() or (parent / '.git').exists():
            return parent
    return Path(path).parent


def main():
    data = payload()
    pending = session_file(data, create=False)
    if not pending.is_file():
        return
    lock_path = pending.with_suffix('.lock')
    with lock_path.open('a+b') as lock:
        try:
            if os.name == 'nt':
                import msvcrt
                lock.seek(0, os.SEEK_END)
                if not lock.tell():
                    lock.write(b'0')
                    lock.flush()
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return
        with queue(data) as db:
            entries = db.execute('SELECT path, version FROM edits').fetchall()
        groups = collections.defaultdict(list)
        for file, version in entries:
            if Path(file).is_file():
                groups[project(file)].append((file, version))
        missing = [(file, version) for file, version in entries if not Path(file).is_file()]
        if missing:
            with queue(data) as db:
                db.executemany('DELETE FROM edits WHERE path=? AND version=?', missing)
        for cwd, items in groups.items():
            try:
                result = subprocess.run(['dotnet', 'csharpier', *(file for file, _ in items)], cwd=cwd, capture_output=True)
            except OSError:
                continue
            if result.returncode == 0:
                with queue(data) as db:
                    db.executemany('DELETE FROM edits WHERE path=? AND version=?', items)


if __name__ == '__main__':
    main()
