#!/usr/bin/env python3
"""A reader failure cooperatively cleans a native child before propagating, including Windows termination semantics."""
from pathlib import Path
import importlib.machinery
import importlib.util
import os
import signal
import subprocess
import sys
import tempfile
import time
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

if os.name == "posix":
    with tempfile.TemporaryDirectory(prefix="kit-interrupt-") as tmp:
        root = Path(tmp)
        entry = ROOT / "bin" / "kit-test"
        ready = root / "joining"
        harness = root / "interrupt.py"
        wait_for_editor = f"""
def graph_run(argv, json_to=None):
    global OUT, CACHE
    OUT = {str(root / 'out')!r}
    CACHE = {str(root / 'cache')!r}
    platform.process_identity = lambda pid: str(pid)
    platform.process_command = lambda pid: "kit-test"
    platform.psutil.Process = lambda: type("Process", (), {{"children": lambda self: []}})()
    mark_running(argv)
    worker = threading.Thread(target=threading.Event().wait, daemon=True)
    worker.start()
    Path({str(ready)!r}).touch()
    worker.join()
"""
        harness.write_text(
            f"__file__ = {str(entry)!r}\n"
            f"source = open(__file__, encoding='utf-8').read().replace("
            f"'if __name__ == \"__main__\":', {wait_for_editor!r} + '\\nif __name__ == \"__main__\":', 1)\n"
            "exec(compile(source, __file__, 'exec'))\n",
            encoding="utf-8",
        )
        env = dict(os.environ, UT_STATUS_FILE="", UT_HISTORY_FILE="")
        with subprocess.Popen([sys.executable, str(harness), "affected"], cwd=root, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            try:
                deadline = time.monotonic() + 5
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                assert ready.exists(), "CLI did not reach its Unity join"
                process.send_signal(signal.SIGINT)
                stdout, stderr = process.communicate(timeout=10)
                assert process.returncode == 130 and "interrupted" in stdout, (process.returncode, stdout, stderr)
                assert "Traceback" not in stderr and stdout.count("Total · ") == 1, (stdout, stderr)
                assert not (root / "out" / "run.json").exists()
            finally:
                if process.poll() is None:
                    process.kill()

print('✓ reader failures and Ctrl+C use cooperative shutdown')
