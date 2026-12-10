#!/usr/bin/env python3
"""An unchanged Windows dependency copy is never replaced while a host may hold it open."""
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader('link_fallback_check', str(ROOT / 'bin/kit-test'))
graph = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(graph)

with tempfile.TemporaryDirectory(prefix='kit-link-fallback-') as tmp:
    root = Path(tmp)
    graph.OUT = str(root / 'out')
    graph.prune.BASE = str(root)
    graph.prune.UNITY = None
    source = root / 'references/Plugin.dll'
    target = root / 'out/bin/Plugin.dll'
    source.parent.mkdir()
    target.parent.mkdir(parents=True)
    source.write_bytes(b'old')
    shutil.copy2(source, target)
    flags = [f'-r:"{source}"']
    real_replace = os.replace
    with patch.object(graph.os, 'symlink', side_effect=OSError('symlink permission denied')):
        with patch.object(graph.os, 'replace', side_effect=PermissionError('DLL loaded by host')) as replace:
            graph.link(flags)
            replace.assert_not_called()
        stamp = source.stat()
        source.write_bytes(b'new')
        os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        with patch.object(graph.os, 'replace', wraps=real_replace) as replace:
            graph.link(flags)
            assert replace.call_count == 1
        assert target.read_bytes() == b'new' and not target.is_symlink()

    # Two first-time links race with a host starting as soon as either worker publishes its DLL.
    target.unlink()
    first_copy, release_first, second_blocked = threading.Event(), threading.Event(), threading.Event()
    copies, errors = [], []
    real_lock = graph.LINK_LOCK
    class ObservedLock:
        def __enter__(self):
            if not real_lock.acquire(blocking=False):
                second_blocked.set()
                real_lock.acquire()
            return self
        def __exit__(self, *args):
            real_lock.release()
    real_copy = shutil.copy2
    def paused_copy(*args, **kwargs):
        copies.append(1)
        if len(copies) == 1:
            first_copy.set()
            assert release_first.wait(5), "first copy was not released"
        return real_copy(*args, **kwargs)
    def host_locked_replace(src, dst):
        if Path(dst).exists():
            raise PermissionError('DLL loaded by host after first worker completed')
        return real_replace(src, dst)
    def worker():
        try:
            graph.link(flags)
        except BaseException as error:
            errors.append(error)
    with patch.object(graph, 'LINK_LOCK', ObservedLock()), \
            patch.object(graph.os, 'symlink', side_effect=OSError('symlink permission denied')), \
            patch.object(graph.shutil, 'copy2', side_effect=paused_copy), \
            patch.object(graph.os, 'replace', side_effect=host_locked_replace):
        first = threading.Thread(target=worker, daemon=True)
        second = threading.Thread(target=worker, daemon=True)
        first.start()
        assert first_copy.wait(5), "first worker never copied its dependency"
        try:
            second.start()
            contended = second_blocked.wait(5)
        finally:
            release_first.set()
        first.join(timeout=5)
        second.join(timeout=5)
    assert not first.is_alive() and not second.is_alive(), 'link workers did not finish'
    assert contended, 'second worker never attempted the held install lock'
    assert not errors and len(copies) == 1, (errors, len(copies))
    assert target.read_bytes() == b'new'

    # Equal bytes behind the wrong link must not keep that link; broken links must also be replaced.
    other = root / 'other/Plugin.dll'
    other.parent.mkdir()
    other.write_bytes(b'new')
    for link_target in (other, root / 'missing/Plugin.dll'):
        target.unlink()
        try:
            target.symlink_to(link_target)
        except OSError:
            print('· source-link cases skipped: OS denied symlink creation')
            break
        with patch.object(graph.os, 'symlink', side_effect=OSError('symlink permission denied')):
            graph.link(flags)
        assert target.read_bytes() == b'new' and not target.is_symlink()
        assert other.read_bytes() == b'new'

print('✓ unchanged fallback DLL stays in place; changed bytes and wrong/broken links are replaced')
