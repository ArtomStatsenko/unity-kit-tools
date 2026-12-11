#!/usr/bin/env python3
"""A reader failure cooperatively cleans a native child before propagating, including Windows termination semantics."""
from pathlib import Path
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
loader=importlib.machinery.SourceFileLoader('cancel_graph',str(ROOT/'bin/kit-test'))
graph=importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name,loader))
loader.exec_module(graph)
original_popen=subprocess.Popen
with tempfile.TemporaryDirectory(prefix='kit-reader-cancel-') as tmp:
    root=Path(tmp)
    lock=root/'owned.lock'
    fake=root/'kit-unity'
    fake.write_text(
        '#!/usr/bin/env python3\nimport sys,time\nfrom pathlib import Path\n'
        + f'sys.path.insert(0,{str(ROOT/"bin")!r})\nimport kit_platform as p\nlock=Path({str(lock)!r})\n'
        + "lock.mkdir()\nprint('trigger-reader-error',flush=True)\n"
        + "try:\n    while not p.stop_requested(): time.sleep(.02)\nfinally:\n    lock.rmdir()\n",encoding='utf-8')
    graph.EVENTS=True
    graph.HERE=graph.OUT=tmp
    graph.say=lambda line: (_ for _ in ()).throw(RuntimeError('reader failed')) if 'trigger-reader-error' in line else None
    spawned=[]
    def popen(*args,**kwargs):
        process=original_popen(*args,**kwargs)
        # Windows TerminateProcess runs no Python finally or SIGTERM cleanup.
        process.terminate=process.kill
        spawned.append(process)
        return process
    try:
        with patch.object(graph.subprocess,'Popen',side_effect=popen):
            try:
                graph.unity_run(['--all'],'reader')
            except RuntimeError as error:
                assert str(error)=='reader failed'
            else:
                raise AssertionError('Reader failure was swallowed')
        assert len(spawned)==1 and spawned[0].poll() is not None
        assert not lock.exists(),'The child was terminated before its cooperative cleanup ran'
    finally:
        for process in spawned:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            if process.stdout:process.stdout.close()
# Inspection is read-only, while requests share one private directory across cache overrides.
with tempfile.TemporaryDirectory(prefix='kit-private-runtime-') as tmp:
    home = Path(tmp)
    with patch.object(graph.platform.Path, 'home', return_value=home):
        first = graph.platform.private_runtime_dir()
        assert not first.exists()
        with patch.dict(os.environ, {'KIT_CACHE_DIR': str(home / 'cache-a')}):
            first = graph.platform.private_runtime_dir(create=True)
        with patch.dict(os.environ, {'KIT_CACHE_DIR': str(home / 'cache-b')}):
            assert graph.platform.private_runtime_dir() == first
        if os.name != 'nt':
            assert first.stat().st_mode & 0o777 == 0o700
        pid = os.getpid()
        identity = graph.platform.process_identity(pid)
        assert graph.platform.request_stop(pid, identity)
        assert graph.platform.stop_requested() and not graph.platform.stop_requested()
        assert not graph.platform.request_stop(pid, 'wrong identity')
        if os.name != 'nt':
            first.chmod(0o755)
            try:
                graph.platform.private_runtime_dir()
                raise AssertionError('insecure permissions accepted')
            except PermissionError:
                pass
            first.chmod(0o700)
print('✓ reader failure waits for cooperative child cleanup before propagating')
