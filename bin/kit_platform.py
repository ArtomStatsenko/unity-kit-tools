"""Shared native OS operations; no shell commands or project conventions."""
import contextlib
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import time

import psutil

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8')

LOCK_EX, LOCK_NB, LOCK_UN = 2, 4, 8


def flock(handle, operation):
    """fcntl-compatible lock operations for the tools' existing lock handles."""
    if os.name != 'nt':
        import fcntl
        return fcntl.flock(handle, operation)
    import msvcrt
    handle.seek(0)
    if operation & LOCK_UN:
        return msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    while True:
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError as error:
            if error.errno not in (13, 11, 36):
                raise
            if operation & LOCK_NB:
                raise BlockingIOError(str(error)) from error
            time.sleep(0.05)


@contextlib.contextmanager
def file_lock(handle, nonblocking=False):
    flock(handle, LOCK_EX | (LOCK_NB if nonblocking else 0))
    try:
        yield handle
    finally:
        flock(handle, LOCK_UN)


def command(path, *args):
    path = os.fspath(path)
    try:
        with open(path, 'rb') as stream:
            python = b'python' in stream.readline(128)
    except OSError:
        python = False
    return ([sys.executable, path] if python or path.endswith('.py') else [path]) + list(map(str, args))


def editor_path(version, override=None):
    override = override or os.environ.get('UT_UNITY')
    if override:
        path = Path(override).expanduser()
        if path.suffix == '.app':
            path /= 'Contents/MacOS/Unity'
        return str(path)
    if sys.platform == 'darwin':
        return f'/Applications/Unity/Hub/Editor/{version}/Unity.app/Contents/MacOS/Unity'
    if os.name == 'nt':
        return str(Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Unity/Hub/Editor' / version / 'Editor/Unity.exe')
    candidates = [Path.home() / 'Unity/Hub/Editor' / version / 'Editor/Unity',
                  Path('/opt/unity/Hub/Editor') / version / 'Editor/Unity']
    return str(next((path for path in candidates if path.is_file()), candidates[0]))


def editor_data(editor):
    # Accept Windows paths when validating layouts from another OS too.
    path = os.fspath(editor).replace('\\', '/')
    if '/Contents/' in path:
        return path.split('/Contents/', 1)[0] + '/Contents'
    if path.endswith('.app'):
        return path + '/Contents'
    return path.rsplit('/', 1)[0] + '/Data'


def editor_log():
    if os.environ.get('UT_EDITOR_LOG'):
        return os.environ['UT_EDITOR_LOG']
    if sys.platform == 'darwin':
        return str(Path.home() / 'Library/Logs/Unity/Editor.log')
    if os.name == 'nt':
        return str(Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'Unity/Editor/Editor.log')
    return str(Path.home() / '.config/unity3d/Editor.log')


def mirror_path(main):
    return str(Path.home() / 'UnityTests.noindex' / (Path(main).name + '.tests'))


POOL_MAX_EDITORS = Path('Logs') / 'max-editors'
POOL_MEMBER = Path('Logs') / '.kit-unity-pool-member'


def pool_primary(mirror):
    mirror = Path(mirror)
    name, _, slot = mirror.name.rpartition('-')
    if name and slot in tuple(map(str, range(2, 9))) and (mirror / POOL_MEMBER).is_file():
        primary = mirror.with_name(name)
        if (primary / 'Logs' / '.kit-unity-mirror').is_file():
            return primary
    return mirror


def configured_max_editors(primary):
    path = pool_primary(primary) / POOL_MAX_EDITORS
    invalid = f'{path} must be a small regular file containing a number from 1 to 8'
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError(invalid)
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOFOLLOW', 0))
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 3:
            raise ValueError(invalid)
        value = os.read(fd, 4).rstrip(b'\r\n')
    finally:
        os.close(fd)
    if len(value) != 1 or value not in b'12345678':
        raise ValueError(invalid)
    return int(value)


def max_editors(primary, configured=None):
    override = os.environ.get('UT_MAX_EDITORS')
    if override is not None:
        if not override.isdecimal() or int(override) < 1:
            raise ValueError('UT_MAX_EDITORS must be a positive integer')
        return int(override)
    return configured or configured_max_editors(primary) or 2


def process_command(pid):
    try:
        proc = psutil.Process(int(pid))
        if proc.status() == psutil.STATUS_ZOMBIE:
            return None
        args = proc.cmdline()
        return subprocess.list2cmdline(args) if os.name == 'nt' else shlex.join(args)
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return None
    except psutil.AccessDenied as error:
        raise OSError(f'cannot inspect process {pid}') from error


def process_identity(pid):
    try:
        proc = psutil.Process(int(pid))
        return None if proc.status() == psutil.STATUS_ZOMBIE else str(proc.create_time())
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return None
    except psutil.AccessDenied as error:
        raise OSError(f'cannot inspect process {pid}') from error


def processes():
    found = []
    own = psutil.Process().username()
    for proc in psutil.process_iter():
        try:
            # OS daemons can hide argv even from the same user; inspect names before private argv.
            name = proc.name().lower()
            override = Path(os.environ.get('UT_UNITY', '')).name.lower()
            if not (name.startswith('unity') or name.startswith('python') or override and name == override):
                continue
            if proc.username() != own or proc.status() == psutil.STATUS_ZOMBIE:
                continue
            args = proc.cmdline()
            found.append((proc.pid, proc.ppid(), subprocess.list2cmdline(args) if os.name == 'nt' else shlex.join(args)))
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except psutil.AccessDenied as error:
            # macOS can report AccessDenied instead of NoSuchProcess during an exit race.
            time.sleep(0.01)
            try:
                if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
                    continue
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
            except psutil.AccessDenied:
                pass
            raise OSError(f'cannot inspect process {proc.pid}') from error
    return found


def stop_process_tree(pid, identity=None):
    """Stop a verified process and descendants, escalating after a grace period."""
    try:
        parent = psutil.Process(int(pid))
        if identity is not None and str(parent.create_time()) != identity:
            return
        children = parent.children(recursive=True)
        for proc in [*reversed(children), parent]:
            with contextlib.suppress(psutil.NoSuchProcess):
                proc.terminate()
        _, alive = psutil.wait_procs([*children, parent], timeout=3)
        for proc in alive:
            with contextlib.suppress(psutil.NoSuchProcess):
                proc.kill()
        psutil.wait_procs(alive, timeout=3)
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        pass
    except psutil.AccessDenied as error:
        raise OSError(f'cannot stop process {pid}') from error


def memory_status():
    try:
        memory = psutil.virtual_memory()
        available = round(100 * memory.available / memory.total)
    except (OSError, psutil.Error):
        available = None
    try:
        swapouts = None if os.name == 'nt' else psutil.swap_memory().sout
    except (OSError, psutil.Error):
        swapouts = None
    return dict(pressure=None if available is None else 4 if available < 10 else 2 if available < 20 else 1,
                available=available, swapouts=swapouts, swap_unit='bytes')


def focus_editor():
    """Ask the OS to focus Unity; unavailable desktop integration stays explicit."""
    if sys.platform == 'darwin':
        result = subprocess.run(['osascript', '-e', 'tell application "Unity" to activate'], capture_output=True)
        return result.returncode == 0
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        found = []
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def visit(window, _):
            size = user32.GetWindowTextLengthW(window)
            title = ctypes.create_unicode_buffer(size + 1)
            user32.GetWindowTextW(window, title, size + 1)
            if user32.IsWindowVisible(window) and 'Unity' in title.value:
                user32.ShowWindow(window, 9)
                found.append(bool(user32.SetForegroundWindow(window)))
            return True
        user32.EnumWindows(callback_type(visit), 0)
        return any(found)
    # Wayland deliberately forbids arbitrary focus stealing; an optional X11 tool may provide it.
    import shutil
    if shutil.which('wmctrl'):
        return subprocess.run(['wmctrl', '-xa', 'unity'], capture_output=True).returncode == 0
    return False


def private_runtime_dir(create=False):
    """Stable per-user coordination directory; inspection does not create it."""
    root = Path.home() / ("AppData/Local/UnityKitTools/runtime" if os.name == "nt" else ".unity-kit-tools-runtime")
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        info = root.lstat()
    except FileNotFoundError:
        if create:
            raise
        return root
    if not stat.S_ISDIR(info.st_mode) or (os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise PermissionError(f"insecure private runtime directory: {root}")
    return root


def stop_request_path(pid, identity):
    import hashlib
    key = hashlib.sha256(f'{pid}:{identity}'.encode()).hexdigest()[:24]
    return private_runtime_dir() / f'kit-stop-{key}.request'


def request_stop(pid, identity):
    if identity is None or process_identity(pid) != identity:
        return False
    private_runtime_dir(create=True)
    path = stop_request_path(pid, identity)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    except FileExistsError:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or (os.name != 'nt' and info.st_uid != os.getuid()):
            raise PermissionError(f'insecure stop request: {path}')
    else:
        os.close(fd)
    return True


def stop_requested():
    identity = process_identity(os.getpid())
    path = stop_request_path(os.getpid(), identity)
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or (os.name != 'nt' and info.st_uid != os.getuid()):
            raise PermissionError(f'insecure stop request: {path}')
        path.unlink()
        return True
    except FileNotFoundError:
        return False


def cache_path(name):
    return str(Path(os.environ.get('KIT_CACHE_DIR', Path.home() / '.cache')).expanduser() / name)


def project_key(main):
    import hashlib
    return hashlib.sha256(os.path.normcase(os.path.realpath(main)).encode()).hexdigest()[:16]


def relative_path(path, base=None):
    """Use an absolute identity when Windows paths belong to different volumes."""
    try:
        return os.path.relpath(path, base)
    except ValueError:
        return os.path.abspath(path)


def _edit_stat(path):
    # On Windows, path.stat() and os.fstat() can report different ctimes for the same file.
    if os.name == 'nt':
        with path.open('rb') as handle:
            return os.fstat(handle.fileno())
    return path.stat()


def read_for_update(path):
    """Read a regular file and remember its identity for a later checked write."""
    path = Path(path).absolute()
    target = path.resolve(strict=True)
    if not stat.S_ISREG(target.stat().st_mode):
        raise OSError(f'not a regular file: {path}')
    flags = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)
    with os.fdopen(os.open(path, flags), 'rb') as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise OSError(f'not a regular file: {path}')
        data = handle.read()
        after = os.fstat(handle.fileno())
    if path.resolve(strict=True) != target or _file_version(_edit_stat(path)) != _file_version(after) or _file_version(before) != _file_version(after):
        raise OSError(f'file changed while reading: {path}')
    return path, (after, target), data


def _file_version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def write_checked(path, original, data):
    """Replace a file safely; Windows and hard links use non-atomic in-place writes."""
    import shutil
    import stat
    import tempfile
    path = Path(path)
    original, target = original
    def check():
        current = _edit_stat(path)
        if path.resolve(strict=True) != target or _file_version(current) != _file_version(original):
            raise OSError(f'file changed since reading: {path}')
        if not stat.S_ISREG(current.st_mode):
            raise OSError(f'not a regular file: {path}')
        if not current.st_mode & 0o222 or not os.access(path, os.W_OK):
            raise PermissionError(f'file is not writable: {path}')
    check()
    if sys.platform == 'win32' or original.st_nlink > 1:
        with path.open('r+b') as handle:
            if _file_version(os.fstat(handle.fileno())) != _file_version(original):
                raise OSError(f'file changed since reading: {path}')
            handle.seek(0)
            handle.write(data)
            handle.truncate()
        written = _edit_stat(target)
        if not os.path.samestat(written, original):
            raise OSError(f'file replaced immediately after writing: {path}')
        return written, target
    if sys.platform == 'darwin':
        acl = subprocess.run(['/bin/ls', '-lde', str(target)], capture_output=True, text=True, check=True).stdout
        if any(line.lstrip().startswith('0:') for line in acl.splitlines()[1:]):
            raise OSError(f'cannot safely preserve file ACL: {path}')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.kit-write-', delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
        modified = temporary.stat().st_mtime_ns
        shutil.copystat(target, temporary)
        os.utime(temporary, ns=(temporary.stat().st_atime_ns, modified))
        if hasattr(os, 'listxattr'):
            for name in os.listxattr(target):
                if os.getxattr(target, name) != os.getxattr(temporary, name):
                    raise OSError(f'cannot safely preserve file metadata: {path}')
        info = temporary.stat()
        if hasattr(os, 'chown') and (info.st_uid, info.st_gid) != (original.st_uid, original.st_gid):
            os.chown(temporary, original.st_uid, original.st_gid)
        check()
        os.replace(temporary, target)
        written = target.stat()
        if not os.path.samestat(written, info):
            raise OSError(f'file replaced immediately after writing: {path}')
        return written, target
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
