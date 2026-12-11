"""Console entry points for extensionless source scripts on every native OS."""
from pathlib import Path
import runpy
import sys


def run(name):
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root))
    import kit_platform  # configure native UTF-8 streams before running a command
    sys.argv[0] = str(root / name)
    runpy.run_path(sys.argv[0], run_name='__main__')


def menu():
    run('kit')


def test():
    run('kit-test')


def unity():
    run('kit-unity')


def assembly():
    run('kit-asm')


def csproj():
    run('kit-csproj')


def wait():
    run('kit-wait')


def sub():
    run('kit-sub')
