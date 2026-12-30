#!/usr/bin/env python3
"""Prove installed entry points work from outside the source checkout."""
from pathlib import Path
import os
import tomllib
import subprocess
import sys
import sysconfig
import tempfile

with tempfile.TemporaryDirectory(prefix='kit-install-') as tmp:
    env = dict(os.environ, PYTHONUTF8='1')
    for name in ('kit','kit-test','kit-unity','kit-asm','kit-csproj','kit-wait','kit-sub'):
        # Prefer this interpreter's scripts directory, not an unrelated globally installed copy.
        path = Path(sysconfig.get_path('scripts')) / (name + ('.exe' if os.name == 'nt' else ''))
        assert path.is_file(), f'Install the package first: missing {path}'
        result = subprocess.run([str(path), '--help'], cwd=tmp, env=env, capture_output=True, text=True, encoding='utf-8')
        assert result.returncode == 0 and result.stdout.strip(), (name, result.returncode, result.stdout, result.stderr)
        assert str(Path(__file__).resolve().parent.parent) not in result.stderr
        if name == 'kit':
            with (Path(__file__).resolve().parents[1] / 'pyproject.toml').open('rb') as stream:
                version = tomllib.load(stream)['project']['version']
            actual = subprocess.check_output([str(path), '--version'], cwd=tmp, env=env, text=True)
            assert actual.strip() == f'Unity Kit Tools v{version}', actual
print('✓ installed entry points work outside the checkout')
