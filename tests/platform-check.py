#!/usr/bin/env python3
from pathlib import Path
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'bin'))
import kit_platform as platform

assert platform.editor_data('/Applications/Unity/Unity.app/Contents/MacOS/Unity') == '/Applications/Unity/Unity.app/Contents'
assert platform.editor_data('C:\\Program Files\\Unity\\Editor\\Unity.exe') == 'C:/Program Files/Unity/Editor/Data'
assert platform.editor_data('/opt/unity/Editor/Unity') == '/opt/unity/Editor/Data'
assert platform.command('/tmp/editor.py', '--arg') == [sys.executable, '/tmp/editor.py', '--arg']
assert platform.process_identity(os.getpid()) and platform.process_command(os.getpid())
assert platform.process_identity(999999999) is None
assert platform.memory_status()['swap_unit'] == 'bytes'
with tempfile.TemporaryDirectory(prefix='kit-platform-') as tmp:
    lock = Path(tmp) / 'lock'
    child = Path(tmp) / 'child.py'
    child.write_text('''import sys
sys.path.insert(0, sys.argv[1])
import kit_platform as p
try:
    with open(sys.argv[2], 'a') as handle, p.file_lock(handle, nonblocking=True):
        sys.exit(0)
except BlockingIOError:
    sys.exit(7)
''',encoding='utf-8')
    args = [sys.executable, str(child), str(Path(platform.__file__).parent), str(lock)]
    with lock.open('a') as handle, platform.file_lock(handle):
        assert subprocess.run(args).returncode == 7
    assert subprocess.run(args).returncode == 0
    sleeper = subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'])
    try:
        identity=platform.process_identity(sleeper.pid)
        platform.stop_process_tree(sleeper.pid, identity='wrong')
        assert sleeper.poll() is None
        platform.stop_process_tree(sleeper.pid, identity=identity)
        sleeper.wait(timeout=5)
        assert platform.process_identity(sleeper.pid) is None
    finally:
        if sleeper.poll() is None:
            sleeper.kill()
            sleeper.wait()

# Hidden argv in an unrelated daemon does not block Unity discovery; an editor remains fail-closed.
from unittest.mock import patch
class HiddenProcess:
    pid = 424242
    def name(self): return self.label
    def username(self): return platform.psutil.Process().username()
    def status(self): return platform.psutil.STATUS_RUNNING
    def is_running(self): return True
    def cmdline(self): raise platform.psutil.AccessDenied(self.pid)

hidden = HiddenProcess()
hidden.label = 'unrelated-daemon'
with patch.object(platform.psutil, 'process_iter', return_value=[hidden]):
    assert platform.processes() == []
hidden.label = 'Unity'
with patch.object(platform.psutil, 'process_iter', return_value=[hidden]):
    try:
        platform.processes()
    except OSError:
        pass
    else:
        raise AssertionError('Cannot ignore an unreadable editor process')
hidden.label = 'custom-editor'
with patch.dict(os.environ, UT_UNITY='/custom/custom-editor'), patch.object(platform.psutil, 'process_iter', return_value=[hidden]):
    try:
        platform.processes()
    except OSError:
        pass
    else:
        raise AssertionError('Explicit custom editors must remain fail-closed')

# An editor that has definitely exited during argv collection is not an inaccessible live owner.
hidden.label = 'Unity'
hidden.is_running = lambda: False
with patch.object(platform.psutil, 'process_iter', return_value=[hidden]):
    assert platform.processes() == []

print('✓ native editor layouts, process identities, locks, safe process visibility and verified cleanup')

with tempfile.TemporaryDirectory() as tmp, patch.object(platform.os.path, 'relpath', side_effect=ValueError('different drives')):
    assert platform.relative_path(tmp, '/other-volume') == os.path.abspath(tmp)
if os.name == 'nt':
    assert platform.relative_path('C:/package/Source.cs', 'D:/project').lower().startswith('c:')

# Checked writes preserve links and permissions, and never replace stale data.
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    target = root / 'target'
    target.write_bytes(b'old')
    target.chmod(0o640)
    os.utime(target, (1577934245, 1577934245))
    path, version, _ = platform.read_for_update(target)
    written = platform.write_checked(path, version, b'new')
    written = platform.write_checked(path, written, b'old')
    replacement = root / 'replacement'
    replacement.write_bytes(b'old')
    os.utime(replacement, ns=(target.stat().st_atime_ns, target.stat().st_mtime_ns))
    os.replace(replacement, target)
    try: platform.write_checked(path, written, b'wrong file')
    except OSError as error: assert 'changed' in str(error)
    else: raise AssertionError('replacement with the same bytes and mtime accepted')
    target.chmod(0o640)
    path, version, data = platform.read_for_update(target)
    if os.name != 'nt':
        with patch.object(platform.os, 'replace', side_effect=OSError('simulated failure')):
            try: platform.write_checked(path, version, b'new')
            except OSError: pass
            else: raise AssertionError('replace failure was ignored')
        assert target.read_bytes() == b'old' and not list(root.glob('.kit-write-*'))
    path, version, _ = platform.read_for_update(target)
    target.write_bytes(b'changed')
    try: platform.write_checked(path, version, b'new')
    except OSError as error: assert 'changed' in str(error)
    else: raise AssertionError('stale input overwritten')
    assert target.read_bytes() == b'changed'
    target.chmod(0o440)
    path, version, _ = platform.read_for_update(target)
    try: platform.write_checked(path, version, b'new')
    except PermissionError: pass
    else: raise AssertionError('readonly file overwritten')
    target.chmod(0o640)
    link = root / 'symbolic'
    try: link.symlink_to(target)
    except OSError: pass
    else:
        path, version, _ = platform.read_for_update(link)
        platform.write_checked(path, version, b'linked')
        assert link.is_symlink() and target.read_bytes() == b'linked'
        if os.name != 'nt': assert target.stat().st_mode & 0o777 == 0o640
    hard = root / 'hard'
    try: os.link(target, hard)
    except OSError: pass
    else:
        path, version, _ = platform.read_for_update(target)
        platform.write_checked(path, version, b'hardlink')
        assert hard.read_bytes() == b'hardlink' and target.stat().st_ino == hard.stat().st_ino

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    target = root / 'target'
    target.write_bytes(b'old')
    os.utime(target, (1, 1))
    path, version, _ = platform.read_for_update(target)
    platform.write_checked(path, version, b'new')
    assert target.read_bytes() == b'new' and target.stat().st_mtime_ns > 1_000_000_000
    link = root / 'link'
    other = root / 'other'
    try:
        link.symlink_to(target)
        os.link(target, other)
    except OSError:
        pass
    else:
        path, version, _ = platform.read_for_update(link)
        link.unlink()
        link.symlink_to(other)
        try: platform.write_checked(path, version, b'bad')
        except OSError as error: assert 'changed' in str(error)
        else: raise AssertionError('redirected symlink accepted')
        other.unlink()
        link.unlink()
        link.symlink_to(target)
        path, version, _ = platform.read_for_update(link)
        acl = subprocess.CompletedProcess([], 0, stdout='target\n 0: user allow read\n')
        with patch.object(platform.sys, 'platform', 'darwin'), patch.object(platform.subprocess, 'run', return_value=acl) as ls:
            try: platform.write_checked(path, version, b'bad')
            except OSError as error: assert 'ACL' in str(error)
            else: raise AssertionError('target ACL ignored')
            assert ls.call_args.args[0][-1] == str(target.resolve())
        assert target.read_bytes() == b'new'
    if hasattr(os, 'setxattr'):
        name = 'com.apple.quarantine' if sys.platform == 'darwin' else 'user.kit-test'
        try: os.setxattr(target, name, b'kit-test')
        except OSError: pass
        else:
            path, version, _ = platform.read_for_update(target)
            platform.write_checked(path, version, b'attrs')
            assert os.getxattr(target, name) == b'kit-test'
    path, version, _ = platform.read_for_update(target)
    inode = target.stat().st_ino
    with patch.object(platform.sys, 'platform', 'win32'), patch.object(platform.os, 'replace', side_effect=AssertionError('Windows must preserve ACL')):
        platform.write_checked(path, version, b'windows')
    assert target.stat().st_ino == inode and target.read_bytes() == b'windows'

if hasattr(os, 'mkfifo'):
    with tempfile.TemporaryDirectory() as tmp:
        fifo = Path(tmp) / 'fifo'
        os.mkfifo(fifo)
        try: platform.read_for_update(fifo)
        except OSError as error: assert 'regular file' in str(error)
        else: raise AssertionError('FIFO accepted as a file')
