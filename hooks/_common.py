"""JSON protocol and safe session files shared by optional agent hooks."""
import hashlib
import json
import os
import stat
import sqlite3
from pathlib import Path
import sys
import tempfile


def payload():
    try:
        data = json.load(sys.stdin)
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def emit(message, deny=False):
    fields = dict(hookEventName='PreToolUse')
    fields.update(dict(permissionDecision='deny', permissionDecisionReason=message) if deny else dict(additionalContext=message))
    print(json.dumps(dict(hookSpecificOutput=fields), ensure_ascii=True))


def session_file(data, create=True):
    token = hashlib.sha256(str(data.get('session_id', 'default')).encode()).hexdigest()[:24]
    user = str(os.getuid()) if hasattr(os, 'getuid') else hashlib.sha256(str(Path.home()).encode()).hexdigest()[:16]
    directory = Path(tempfile.gettempdir()) / f'kit-csharpier-user-{user}'
    if create:
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            pass
    try:
        info = directory.lstat()
    except FileNotFoundError:
        if not create:
            return directory / f'{token}.sqlite'
        raise
    if not stat.S_ISDIR(info.st_mode) or (hasattr(os, 'getuid') and
            (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077)):
        raise PermissionError('unsafe CSharpier session directory')
    return directory / f'{token}.sqlite'


def queue(data):
    db = sqlite3.connect(session_file(data), timeout=30)
    db.execute('CREATE TABLE IF NOT EXISTS edits (path TEXT PRIMARY KEY, version INTEGER NOT NULL)')
    return db
