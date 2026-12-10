#!/usr/bin/env python3
"""Unrelated Unity projects cannot inherit routing eligibility; Git worktrees may share it."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROBE = '''import importlib.machinery, importlib.util, json
loader = importlib.machinery.SourceFileLoader("isolation_probe", {tool!r})
graph = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(graph)
print(json.dumps({{"cache": graph.CACHE, "state": graph.read_json("state.json")}}))
'''.format(tool=str(ROOT / 'bin/kit-test'))


def git(project, *args):
    subprocess.run(['git', '-C', str(project), *args], check=True, capture_output=True)


def probe(project, cache):
    result = subprocess.run([sys.executable, '-c', PROBE], cwd=project, check=True, capture_output=True,
                            text=True, encoding='utf-8', env=dict(os.environ, KIT_CACHE_DIR=str(cache), PYTHONUTF8='1'))
    return json.loads(result.stdout)


with tempfile.TemporaryDirectory(prefix='kit-project-isolation-') as tmp:
    tmp = Path(tmp)
    cache = tmp / 'cache'
    projects = [tmp / 'project-a', tmp / 'project-b']
    for project in projects:
        project.mkdir()
        git(project, 'init', '-q')
        assets = project / 'Assets/Tests'
        assets.mkdir(parents=True)
        (assets / 'Game.Tests.asmdef').write_text('{"name":"Game.Tests"}', encoding='utf-8')
        (assets / 'Example.cs').write_text('namespace Example { public class Tests { [Test] public void T() { } } }', encoding='utf-8')
        git(project, 'add', 'Assets')
        git(project, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Fixture')
    a = probe(projects[0], cache)
    b = probe(projects[1], cache)
    assert a['cache'] != b['cache'], (a, b)
    assert a['state'] == b['state'] == {}, (a, b)
    trained = {'catalog': {'Example.Tests': {'asm': 'Game.Tests', 'tests': ['Example.Tests.T']}},
               'fixtures': {'Example.Tests': 2}, 'assemblies': {}}
    state_path = Path(a['cache']) / 'state.json'
    state_path.parent.mkdir(parents=True)
    state_path.write_text(json.dumps(trained), encoding='utf-8')
    assert probe(projects[0], cache)['state'] == trained
    assert probe(projects[1], cache)['state'] == {}, 'Unrelated project inherited Unity validation'
    # An installed wheel inside a project's venv must not report that project's Git revision as its own.
    installed = projects[0] / '.venv/lib/site-packages/kit_tools'
    installed.mkdir(parents=True)
    revision_probe = PROBE.split('print(json.dumps', 1)[0] + """import sys
original = graph.HERE
try:
    graph.HERE = sys.argv[1]
    revision = graph.tool_revision()
finally:
    graph.HERE = original
print(revision)
"""
    result = subprocess.run([sys.executable, '-c', revision_probe, str(installed)], cwd=projects[0], check=True,
                            capture_output=True, text=True, encoding='utf-8',
                            env=dict(os.environ, KIT_CACHE_DIR=str(cache), PYTHONUTF8='1'))
    revision = result.stdout.strip()
    project_revision = subprocess.check_output(['git', '-C', str(projects[0]), 'rev-parse', '--short', 'HEAD'], text=True).strip()
    assert revision.startswith('installed') and revision != project_revision, (revision, project_revision)
    worktree = tmp / 'project-a-worktree'
    git(projects[0], 'worktree', 'add', '--detach', '-q', str(worktree), 'HEAD')
    linked = probe(worktree, cache)
    assert linked['cache'] == a['cache'], (linked, a)
    assert linked['state'] == trained, 'Worktrees should share their project learning'

print('✓ project routing isolation, worktree sharing and installed tool revision provenance')
