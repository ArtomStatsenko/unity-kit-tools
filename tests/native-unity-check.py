#!/usr/bin/env python3
"""Native kit-unity regression checks; fake editor processes, no Unity installation."""
import contextlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
loader = importlib.machinery.SourceFileLoader('native_unity', str(ROOT / 'bin' / 'kit-unity'))
ut = importlib.util.module_from_spec(importlib.util.spec_from_loader('native_unity', loader))
loader.exec_module(ut)


def check(condition, message):
    assert condition, message


def wait_for(path, process=None, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if path.exists(): return
        if process and process.poll() is not None:
            raise AssertionError('process ended before marker: ' + process.communicate()[0])
        time.sleep(.05)
    raise AssertionError('timed out waiting for ' + str(path))


with tempfile.TemporaryDirectory(prefix='native-unity-check-') as directory:
    root = Path(directory)
    source = root / 'source with spaces'
    source.mkdir()
    (source / 'ProjectSettings').mkdir()
    (source / 'ProjectSettings' / 'ProjectVersion.txt').write_text('m_EditorVersion: 6000.0.0f1\n')
    (source / 'Assets').mkdir()
    (source / 'Assets' / 'A.cs').write_text('AAA')
    subprocess.run(['git', 'init', '-q', str(source)], check=True)
    subprocess.run(['git', '-C', str(source), 'add', '.'], check=True)
    commit_env = dict(os.environ, GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
                      GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid',
                      GIT_COMMITTER_DATE='2020-01-02T03:04:05Z')
    subprocess.run(['git', '-C', str(source), 'commit', '-qm', 'initial'], env=commit_env, check=True)
    # Git's cached stat tuple can remain unchanged on Windows after a same-size edit and restored mtime.
    collision_repo = root / 'stat-collision'
    collision_repo.mkdir()
    subprocess.run(['git', 'init', '-q', str(collision_repo)], check=True)
    for key, value in [('core.trustctime', 'false'), ('core.checkstat', 'minimal')]:
        subprocess.run(['git', '-C', str(collision_repo), 'config', key, value], check=True)
    tracked = collision_repo / 'tracked.cs'
    tracked.write_text('AAA')
    os.utime(tracked, (1577934245, 1577934245))
    (collision_repo / '.gitignore').write_text('ignored.cs\n')
    subprocess.run(['git', '-C', str(collision_repo), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(collision_repo), 'commit', '-qm', 'baseline'], env=commit_env, check=True)
    tracked.write_text('BBB')
    os.utime(tracked, (1577934245, 1577934245))
    # Force the staging operation to hash the BBB bytes before installing our stat-cache collision.
    subprocess.run(['git', '-C', str(collision_repo), 'add', '--renormalize', 'tracked.cs'], check=True)
    (collision_repo / 'ignored.cs').write_text('forced staged file')
    subprocess.run(['git', '-C', str(collision_repo), 'add', '-f', 'ignored.cs'], check=True)
    before_index = (collision_repo / '.git' / 'index').read_bytes()
    tracked.write_text('CCC')
    os.utime(tracked, (1577934245, 1577934245))
    collision_tree = ut.snapshot(collision_repo)
    check(ut.git(collision_repo, 'show', collision_tree + ':tracked.cs').stdout == 'CCC', 'snapshot hashes bytes when size/mtime/ctime stat checks cannot detect edits')
    check(ut.git(collision_repo, 'show', collision_tree + ':ignored.cs').stdout == 'forced staged file', 'snapshot keeps explicitly staged ignored files')
    check((collision_repo / '.git' / 'index').read_bytes() == before_index, 'snapshot leaves the real index byte-for-byte unchanged')
    check(ut.git(collision_repo, 'show', ':tracked.cs').stdout == 'BBB', 'snapshot preserves staged bytes distinct from working bytes')
    head_tree = ut.git(collision_repo, 'rev-parse', 'HEAD^{tree}').stdout.strip()
    check(ut.checkout_dirty(collision_repo, head_tree, 'valid stamp'), 'a staged-only difference is still reported')

    with patch.dict(os.environ, {'KIT_CACHE_DIR': str(root / 'snapshot-cache')}):
        first = ut.snapshot(collision_repo)
        assert ut.snapshot(collision_repo) == first
        if ut.snapshot_stamp(collision_repo, collision_repo / '.git/index'):
            with patch.object(ut, 'build_snapshot', side_effect=AssertionError('unchanged tree rehashed')):
                assert ut.snapshot(collision_repo) == first
        tracked.write_text('DDD')
        os.utime(tracked, (1577934245, 1577934245))
        updated = ut.snapshot(collision_repo)
        assert updated != first and ut.git(collision_repo, 'show', updated + ':tracked.cs').stdout == 'DDD'
        (collision_repo / 'untracked').write_text('new')
        assert ut.snapshot(collision_repo) != updated

    unborn = root / 'unborn'
    unborn.mkdir()
    subprocess.run(['git', 'init', '-q', str(unborn)], check=True)
    (unborn / 'New.cs').write_text('new source')
    unborn_tree = ut.snapshot(unborn)
    check(ut.git(unborn, 'show', unborn_tree + ':New.cs').stdout == 'new source', 'unborn checkout snapshots through an empty temporary index')
    check(not (unborn / '.git' / 'index').exists(), 'unborn snapshot does not create the real index')

    editor = root / 'fake editor.py'
    editor.write_text('''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
args = sys.argv[1:]
def value(flag): return args[args.index(flag) + 1]
log = Path(value('-logFile'))
log.write_text('Executing IPrebuildSetup for: fixture\\n')
if os.environ.get('FAKE_READY'):
    Path(os.environ['FAKE_READY']).write_text(str(os.getpid()))
time.sleep(float(os.environ.get('FAKE_HOLD', '.05')))
if os.environ.get('FAKE_MIXED'):
    Path(value('-testResults')).write_text('<test-run total="3" passed="1" failed="1" skipped="1">' + ''.join('<test-case fullname="Example.Tests.'+state+'" result="'+state+'"/>' for state in ['Passed','Failed','Skipped']) + '</test-run>')
elif os.environ.get('FAKE_BROKEN'):
    Path(value('-testResults')).write_text('not XML')
else:
    total = os.environ.get('FAKE_TOTAL', '1')
    Path(value('-testResults')).write_text('<test-run total="'+total+'" passed="'+total+'" failed="0" skipped="0" duration="0.125">' + ('<test-case fullname="Example.Tests.Pass" result="Passed"/>' if total != '0' else '') + '</test-run>')
log.write_text(log.read_text() + 'Saving results to fixture\\n')
sys.exit(int(os.environ.get('FAKE_EXIT', '0')))
''', encoding='utf-8')
    mirror = root / 'mirror with spaces'
    results = root / 'results'
    env = dict(os.environ, UT_SRC=str(source), UT_MIRROR=str(mirror), UT_RUN_DIR=str(results), UT_UNITY=str(editor),
               UT_STATUS_FILE=str(root / 'board.json'), UT_HISTORY_FILE=str(root / 'history.jsonl'))
    env.pop('GT_RUN_ID', None)

    def cli(*args, extra=None):
        return subprocess.run([sys.executable, str(ROOT / 'bin' / 'kit-unity'), *args], env=dict(env, **(extra or {})),
                              capture_output=True, text=True, encoding='utf-8', timeout=30)

    def options(*args): return ut.Options(args)
    scope = ut.Scope(options('A,B', '-n', 'Example.Tests'), results)
    check(scope.unity_filter == '(?:A)|(?:B)|(?:^Example\\.Tests\\.)', scope.unity_filter)
    scoped = cli('EditMode', '-a', 'Example.Tests', 'SlotAddressesTests', '--dry-run', '--json')
    argv = json.loads(scoped.stdout)['arguments']
    check(scoped.returncode == 0 and argv[argv.index('-assemblyNames') + 1] == 'Example.Tests'
          and argv[argv.index('-testFilter') + 1] == 'SlotAddressesTests', scoped.stdout)
    fixture = cli('--fixture', 'Example.Tests.SlotAddressesTests', '--dry-run', '--json')
    argv = json.loads(fixture.stdout)['arguments']
    check(fixture.returncode == 0 and '-assemblyNames' not in argv
          and argv[argv.index('-testFilter') + 1] == 'Example.Tests.SlotAddressesTests', fixture.stdout)
    generic = ut.Scope(options('--fixture', 'Example.Tests.GenericTests`1'), results)
    check(generic.unity_filter == 'Example.Tests.GenericTests', 'generic CLR fallback searches NUnit display names')
    check(cli('PlayMode', '--fixture', 'SlotAddressesTests', '--dry-run').returncode == 1, 'CLR fixture requires EditMode')
    check(ut.name_pattern('Foo(1') == 'Foo\\(1', 'invalid regex is literal')
    check(ut.name_pattern('a;b') == r'a\x3Bb', 'semicolon stays within one filter')
    for pattern in (r'^a;b$', r'^a\;b$', r'^a\\;b$'):
        with patch.dict(os.environ, {'GT_TEST_FILTER': pattern, 'GT_TEST_EXCLUDE': ''}):
            selected = ut.Scope(ut.Options(['EditMode', '-a', 'Example.Tests']), results).unity_filter
        assert ';' not in selected
        for name in ('a;b', r'a\;b', 'a', 'b'):
            assert bool(ut.re.search(selected, name)) == bool(ut.re.search(pattern, name))
    check(ut.parts('Foo(True,False)') == ['Foo(True,False)'], 'case arguments retain comma')
    check(ut.parts('Foo(1,2),Bar') == ['Foo(1,2)', 'Bar'], 'split commas outside argument groups')
    check(ut.parts('A{1,3},[a,b],Bar') == ['A{1,3}', '[a,b]', 'Bar'], 'regex quantifiers and classes retain commas')
    check(ut.Scope(options('-c', 'Integration'), results).category == 'Integration', 'explicit Integration lifts default exclusion')
    for args in [('kill', '--dry-run'), ('pool', '2', '--dry-run'), ('status', '--all'), ('pool', '2', '--all'), ('kill', 'Example'), ('report', '--timeout', '1'), ('log', '--dry-run')]:
        answer = cli(*args, '--json')
        check(answer.returncode == 1 and json.loads(answer.stdout)['action'] == args[0], (args, answer.stdout, answer.stderr))
        check(not mirror.exists() and not results.exists(), 'invalid action must not create files')
    answer = cli('--dry-run', '--exact', '--json')
    for preview in ([], ['--dry-run']):
        invalid = cli('EditMode', *preview, '--json')
        check(invalid.returncode == 1 and 'no scope' in json.loads(invalid.stdout)['error'], invalid.stdout)
    check(answer.returncode == 0 and not answer.stdout.lstrip().startswith('{'), 'literal --json is not an output flag')
    check(cli('--dry-run', '--progress', '-a', 'Example.Tests').returncode == 0, 'dry-run needs no mirror/editor')
    answer = cli('--dry-run', '--json', '-a', 'Example.Tests')
    check(answer.returncode == 0 and '-testPlatform' in json.loads(answer.stdout)['arguments'], 'JSON dry-run returns argument array')
    check('-perfTestResults' not in json.loads(answer.stdout)['arguments'], 'standalone Unity keeps its performance output location')
    parallel = cli('--dry-run', '--json', '--all', extra={'GT_RUN_ID': 'test-run'})
    args = json.loads(parallel.stdout)['arguments']
    check(args[args.index('-perfTestResults') + 1] == str(results / 'performance-EditMode.json'),
          'concurrent kit-test runs write performance results to their own directories')
    answer = cli('--dry-run', '--json', '--exact', 'N.F.Case(1, 2)')
    preview = json.loads(answer.stdout)
    planned_list = Path(preview['arguments'][preview['arguments'].index('-orderedTestListFile') + 1])
    check(preview['ordered_names'] == ['N.F.Case(1, 2)'] and not planned_list.exists(), 'JSON preview describes the names without writing them')
    check('-automated' not in cli('--dry-run', '--progress', 'Pass').stdout, 'no automated events')
    check(cli('--dry-run', '-a', 'A', '-n', 'Example').returncode == 1, 'assembly + namespace rejected')
    check(cli('--dry-run', '--names', str(root / 'missing')).returncode == 1, 'missing names file rejected')
    check(cli('EditMode').returncode == 1, 'whole run requires --all')

    original_stamp = (source / 'Assets' / 'A.cs').stat().st_mtime_ns
    answer = cli('--all')
    check((source / 'Assets' / 'A.cs').stat().st_mtime_ns == original_stamp, 'empty mirror skips history dating')
    check(answer.returncode == 0 and '✓ 1/1 passed\n' in answer.stdout, answer.stdout + answer.stderr)
    check('unity   ' not in answer.stdout and answer.stdout.splitlines()[-1].startswith('Total · '), 'redirected runs show only permanent output')
    check((mirror / 'Assets' / 'A.cs').read_text() == 'AAA', 'source copied')
    check((mirror / 'Logs' / 'last-tree').read_text().strip() == ut.snapshot(source),
          'fresh mirror records the verified source tree before Editor startup')
    check(not (mirror / 'Logs' / '.run.lock').exists() and not (results / '.source.lock').exists(), 'locks released')
    check(json.loads((root / 'board.json').read_text())['exit'] == 0, 'board final exit')
    check(cli('status', '--wait').returncode == 0, 'wait returns saved summary')
    answer = cli('status', '--wait', '--json')
    check(answer.returncode == 0 and json.loads(answer.stdout)['summary'], 'JSON wait returns saved summary')
    with patch.object(ut, 'editor_records', return_value=[1234]), patch('sys.stdout', new_callable=__import__('io').StringIO) as output:
        check(ut.Run(options('status', '--json')).status() == 1 and json.loads(output.getvalue())['mirrors'][0]['pid'] == 1234, 'status detects editor without a lock')
    check(cli('report').returncode == 0, 'clean report')
    check(cli('log').stdout.strip() == str(results / 'unity-EditMode.log'), 'log path')
    check(json.loads(cli('log', '--json').stdout)['path'] == str(results / 'unity-EditMode.log'), 'JSON log path')
    (results / 'unity-EditMode.log').write_text('Assets/A.cs(1,1): error CS0103: missing\n' * 2)
    answer = cli('log', '--errors')
    check(answer.returncode == 2 and answer.stdout.count('error CS0103') == 1, 'compile errors deduplicated')
    answer = cli('Typo')
    check(answer.returncode == 4 and 'matched nothing' in answer.stdout, answer.stdout)
    answer = cli('--all', extra={'FAKE_TOTAL': '0'})
    check(answer.returncode == 4, 'zero-test whole run is not green')
    answer = cli('--all', extra={'FAKE_BROKEN': '1'})
    check(answer.returncode == 3 and '  results:' not in answer.stdout and answer.stdout.splitlines()[-1].startswith('Total · '), 'compact malformed result')
    answer = cli('--details', '--all', extra={'FAKE_BROKEN': '1'})
    check(answer.returncode == 3 and '  results:' in answer.stdout and 'Test result' in answer.stdout, 'detailed malformed result')
    answer = cli('--all', extra={'FAKE_EXIT': '17'})
    check(answer.returncode == 3, 'nonzero editor exit with green leaves is not green')
    mixed = cli('--all', extra={'FAKE_MIXED': '1'})
    check(mixed.returncode == 2 and '✗ 1/3 passed · 1 failed · 1 skipped\n' in mixed.stdout, mixed.stdout)
    answer = cli('--timeout', '1', '--all', extra={'FAKE_HOLD': '30'})
    check(answer.returncode == 5, answer.stdout)
    check(not (mirror / 'Logs' / '.run.lock').exists(), 'timeout frees mirror only after stopping editor')

    assert ut.Scope(options('--exact', 'N.F.Case(1, 2)'), results).ordered == ['N.F.Case(1, 2)']
    answer = cli('--exact', 'Example.Tests.Pass', '--exact', 'Example.Tests.Absent', '--json')
    check(answer.returncode == 4 and json.loads(answer.stdout)['exit_code'] == 4, 'partially matched literal selection')
    answer = cli('--failed', '--json')
    check(answer.returncode != 0 and 'reliable fail list' in json.loads(answer.stdout)['error'], 'partial match cannot claim last run was clean')
    answer = cli('--all', '--json')
    result = json.loads(answer.stdout)
    check(answer.returncode == 0 and result['exit_code'] == 0 and result['counts']['passed'] == 1,
          'JSON run reports the actual passing XML')
    answer = cli('--failed', '--json')
    check(answer.returncode == 0 and json.loads(answer.stdout).get('reason') == 'no_recorded_failures', 'reliable clean retry is a JSON outcome')
    answer = cli('--all', '--json', extra={'FAKE_EXIT': '17'})
    result = json.loads(answer.stdout)
    check(answer.returncode == 3 and result['exit_code'] == 3 and result['unity_exit_code'] == 17,
          'JSON run does not hide a failed editor process')
    answer = cli('--all', '--json', extra={'FAKE_BROKEN': '1'})
    check(answer.returncode == 3 and json.loads(answer.stdout)['counts'] is None,
          'JSON run does not report unreadable XML as successful')
    answer = cli('--timeout', '1', '--all', '--json', extra={'FAKE_HOLD': '30'})
    check(answer.returncode == 5 and json.loads(answer.stdout)['timed_out'], 'JSON run reports timeout')
    answer = cli('--all', '--json', extra={'UT_UNITY': str(root / 'missing-editor')})
    check(answer.returncode == 1 and json.loads(answer.stdout)['exit_code'] == 1,
          'JSON run reports setup failures')
    names = root / 'report'
    names.write_text('Example.Tests.Pass\n')
    answer = cli('--names', str(names), '--json')
    check(answer.returncode == 0 and json.loads(answer.stdout)['action'] == 'run', 'names file is a run')
    answer = cli('--namespace', 'report', '--json')
    check(answer.returncode != 0 and json.loads(answer.stdout)['action'] == 'run', 'namespace value is a run')
    answer = cli('EditMode', 'report', '--json')
    check('action' not in json.loads(answer.stdout) or json.loads(answer.stdout)['action'] != 'run',
          'platform before report selects report JSON')

    # Refuse unrelated directories, source overlap, Git checkouts, and symbolic-link roots.
    precious = root / 'precious'
    precious.mkdir()
    (precious / 'keep').write_text('keep')
    answer = cli('--all', extra={'UT_MIRROR': str(precious)})
    check(answer.returncode == 1 and (precious / 'keep').read_text() == 'keep', 'unmarked directory is preserved')
    check(cli('--all', extra={'UT_MIRROR': str(source)}).returncode == 1, 'source itself rejected')
    check(cli('--all', extra={'UT_MIRROR': str(source / 'mirror')}).returncode == 1, 'nested source mirror rejected')
    (precious / 'Logs' / '.run.lock').mkdir(parents=True)
    check(cli('kill', extra={'UT_MIRROR': str(precious)}).returncode == 1 and (precious / 'Logs' / '.run.lock').exists(), 'kill preserves unmarked directories')
    (precious / '.git').mkdir()
    check(cli('--all', extra={'UT_MIRROR': str(precious)}).returncode == 1, 'Git checkout rejected')

    # Same size and timestamp versions still reach the mirror; stable bytes retain timestamps.
    before = (mirror / 'ProjectSettings' / 'ProjectVersion.txt').stat().st_mtime_ns
    stamp = (mirror / 'Assets' / 'A.cs').stat().st_mtime_ns
    (source / 'Assets' / 'A.cs').write_text('BBB')
    os.utime(source / 'Assets' / 'A.cs', ns=(stamp, stamp))
    answer = cli('--all')
    check(answer.returncode == 0, answer.stdout)
    check((mirror / 'Assets' / 'A.cs').read_text() == 'BBB', 'same-size same-time changes synced')
    check((mirror / 'Assets' / 'A.cs').stat().st_mtime_ns != stamp, 'changed mirror timestamp advances')
    check((mirror / 'ProjectSettings' / 'ProjectVersion.txt').stat().st_mtime_ns == before, 'unchanged timestamp retained')
    changed_stamp = (mirror / 'Assets' / 'A.cs').stat().st_mtime_ns
    version = source / 'ProjectSettings' / 'ProjectVersion.txt'
    os.utime(version, (1600000000, 1600000000))
    answer = cli('--all')
    check(answer.returncode == 0 and (mirror / 'Assets' / 'A.cs').stat().st_mtime_ns == changed_stamp,
          'a second run must not trigger another import of identical bytes')
    check(int(version.stat().st_mtime) == 1600000000 and (mirror / 'ProjectSettings' / version.name).stat().st_mtime_ns == before,
          'a warm sync skips history and retains the mirror timestamp for unchanged source bytes')
    # Unity compiles generated/ignored source too; a Git-tree cache cannot decide it is unchanged.
    (source / '.gitignore').write_text('Assets/Generated.cs\n')
    generated = source / 'Assets' / 'Generated.cs'
    generated.write_text('AAA')
    os.utime(generated, (1577934245, 1577934245))
    answer = cli('--all')
    check(answer.returncode == 0, answer.stdout)
    generated_stamp = generated.stat().st_mtime_ns
    generated.write_text('BBB')
    os.utime(generated, ns=(generated_stamp, generated_stamp))
    answer = cli('--all')
    check(answer.returncode == 0 and (mirror / 'Assets' / 'Generated.cs').read_text() == 'BBB', 'Git-ignored source collision synced by content: ' + answer.stdout)

    (source / 'Assets/Build').mkdir()
    (source / 'Assets/Build/Nested.cs').write_text('class Nested {}')
    outputs = ('build', 'BuILDS')
    for name in outputs:
        (source / name).mkdir()
        (source / name / 'Output').touch()
    shared = root / 'shared package'
    shared.mkdir()
    manifest = source / 'Packages/manifest.json'
    manifest.parent.mkdir(exist_ok=True)
    deps = {'external': 'file:../../shared package', 'embedded': 'file:local'}
    manifest.write_text(json.dumps({'dependencies': deps}))
    ut.sync_mirror(source, mirror)
    check((mirror / 'Assets/Build/Nested.cs').is_file(), 'nested Build is project content')
    for name in outputs:
        check(not (mirror / name).exists(), f'root {name} is private')
        (mirror / name).mkdir()
        (mirror / name / 'Local').touch()
    mirrored = json.loads((mirror / 'Packages/manifest.json').read_text())['dependencies']
    check(Path(mirrored['external'][5:]).resolve() == shared.resolve() and mirrored['embedded'] == deps['embedded'], 'mirror package paths')
    check(json.loads(manifest.read_text())['dependencies'] == deps and ut.sync_mirror(source, mirror) == 0, 'stable mirror manifest')

    # Only a compatible built-in package may be substituted in a disposable mirror.
    framework = 'com.unity.test-framework'
    builtin = root / 'editor-data/Resources/PackageManager/BuiltInPackages' / framework
    runtime = builtin / ut.FILTER_SOURCE
    runtime.parent.mkdir(parents=True)
    original = ('            AddFilters(filters, groupNames, OptimizedGroupFilter);\n'
                '            AddFilters(filters, assemblyNames, s => new AssemblyNameFilter(s));\n')
    runtime.write_text(original)
    task = builtin / ut.TREE_SOURCE
    task.parent.mkdir(parents=True)
    task.write_text(ut.TREE_BUILD)
    (builtin / 'package.json').write_text(json.dumps({'version': '1.6.0'}))
    lock = source / 'Packages/packages-lock.json'
    lock.write_text(json.dumps({'dependencies': {framework: {'version': '1.6.0', 'source': 'builtin'}}}))
    deps[framework] = '1.6.0'
    manifest.write_text(json.dumps({'dependencies': deps}))
    with patch.dict(os.environ, {'GT_RUN_ID': 'test'}), patch.object(ut.platform, 'editor_data', return_value=root / 'editor-data'):
        assert ut.assembly_first_framework(source, mirror, 'editor', False) is None
        staged = ut.assembly_first_framework(source, mirror, 'editor', True)
        assert staged.is_relative_to(mirror) and runtime.read_text() == original
        assert (staged / ut.FILTER_SOURCE).read_text().splitlines() == original.splitlines()[::-1]
        assert (staged / ut.TREE_SOURCE).read_text() == ut.SCOPED_DISCOVERY + ut.TREE_BUILD
        assert task.read_text() == ut.TREE_BUILD
        assert ut.assembly_first_framework(source, mirror, 'editor', False) == staged
        ut.sync_mirror(source, mirror, framework=staged)
        assert json.loads((mirror / 'Packages/manifest.json').read_text())['dependencies'][framework] == 'file:' + staged.as_posix()
        assert json.loads(manifest.read_text())['dependencies'] == deps
        runtime.write_text(original + '        private static FullNameFilter OptimizedGroupFilter(string s)\n')
        task.write_text(ut.TREE_BUILD + '\n            var testList = enumerator.Current;\n' + ut.TREE_RESULT)
        settings = builtin / ut.SETTINGS_SOURCE
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text('        internal ITestFilter BuildNUnitFilter()')
        clr = ut.assembly_first_framework(source, mirror, 'editor', True)
        assert clr != staged and 'new ClrFixtureFilter(KitFixtureType)' in (clr / ut.FILTER_SOURCE).read_text()
        assert 'KitFixture.ContainsKitFixture(testList, fixture)' in (clr / ut.TREE_SOURCE).read_text()
        runtime.write_text('a different framework implementation')
        assert ut.assembly_first_framework(source, mirror, 'editor', True) is None
        runtime.write_text(original)
        lock.write_text(json.dumps({'dependencies': {framework: {'version': '1.6.0', 'source': 'registry'}}}))
        assert ut.assembly_first_framework(source, mirror, 'editor', True) is None

    progress_log = root / 'phases.log'
    phases = ut.log_phases(progress_log)
    check(next(phases) == 'running', 'waiting for log')
    progress_log.write_bytes(b'Executing IPre')
    check(next(phases) == 'running', 'partial marker')
    with progress_log.open('ab') as stream:
        stream.write(b'buildSetup')
    check(next(phases) == 'running tests', 'marker spanning polls')
    with progress_log.open('ab') as stream:
        stream.write(b'Saving results to')
    check(next(phases) == 'saving results', 'results phase')
    progress_log.write_bytes(b'new log')
    check(next(phases) == 'running', 'truncated log resets progress')
    ut.sync_mirror(source, mirror, '')
    check(not (mirror / 'Logs' / 'last-tree').exists(), 'unknown snapshot invalidates previous known-tree marker')

    # A source edit after synchronization must invalidate the snapshot before Editor starts.
    race_mirror = root / 'race-mirror'
    raced = source / 'Assets' / 'A.cs'
    sync = ut.sync_mirror
    attempts = []
    def edit_after_sync(*args, **kwargs):
        result = sync(*args, **kwargs)
        attempts.append(result)
        if len(attempts) == 1:
            stamp = raced.stat().st_mtime_ns
            raced.write_text('CCC')
            os.utime(raced, ns=(stamp, stamp))
            generated_stamp = generated.stat().st_mtime_ns
            generated.write_text('ZZZ')
            os.utime(generated, ns=(generated_stamp, generated_stamp))
        return result
    with patch.object(ut, 'sync_mirror', side_effect=edit_after_sync):
        ut.sync_current_mirror(source, race_mirror, lambda *_: None)
    check(len(attempts) == 2 and (race_mirror / 'Assets' / 'A.cs').read_text() == 'CCC'
          and (race_mirror / 'Assets' / 'Generated.cs').read_text() == 'ZZZ', 'retry synchronizes late tracked and ignored edits')

    verify_source = ut.source_is_current
    def edit_after_validation(*args, **kwargs):
        verified = verify_source(*args, **kwargs)
        if verified and generated.read_text() == 'ZZZ':
            stamp = generated.stat().st_mtime_ns
            generated.write_text('YYY')
            os.utime(generated, ns=(stamp, stamp))
        return verified
    with patch.object(ut, 'source_is_current', side_effect=edit_after_validation):
        ut.sync_current_mirror(source, race_mirror, lambda *_: None)
    check((race_mirror / 'Assets' / 'Generated.cs').read_text() == 'YYY',
          'the handoff rechecks ignored files after verifying the Git snapshot')

    def keep_editing_ignored(*args, **kwargs):
        copied = sync(*args, **kwargs)
        stamp = generated.stat().st_mtime_ns
        generated.write_text('YYY' if generated.read_text() == 'ZZZ' else 'ZZZ')
        os.utime(generated, ns=(stamp, stamp))
        return copied
    with patch.object(ut, 'sync_mirror', side_effect=keep_editing_ignored) as unstable:
        try:
            ut.sync_current_mirror(source, race_mirror, lambda *_: None)
        except ValueError as error:
            check('Editor was not started' in str(error) and unstable.call_count == 3
                  and not (race_mirror / 'Logs' / 'last-tree').exists(), 'continuing ignored edits prevent Editor launch')
        else:
            raise AssertionError('accepted a mirror while ignored source was changing')

    normalized = root / 'normalized'
    normalized.mkdir()
    (normalized / '.gitattributes').write_text('Tracked.cs text\n')
    normalized_source = normalized / 'Tracked.cs'
    normalized_source.write_bytes(b'a\r\nb\n')
    for command in (['init', '-q'], ['add', '.'], ['commit', '-qm', 'normalized text']):
        subprocess.run(['git', '-C', str(normalized), *command], env=commit_env, check=True)
    normalized_mirror = root / 'normalized-mirror'
    with patch.object(ut, 'local_apfs_devices', return_value=set()):
        normalized_tree, _ = ut.sync_current_mirror(normalized, normalized_mirror, lambda *_: None)
        stamp = normalized_source.stat().st_mtime_ns
        normalized_source.write_bytes(b'a\nb\r\n')
        os.utime(normalized_source, ns=(stamp, stamp))
        check(ut.snapshot(normalized) == normalized_tree, 'Git normalizes the edited line endings to the same tree')
        ut.sync_current_mirror(normalized, normalized_mirror, lambda *_: None)
    check((normalized_mirror / 'Tracked.cs').read_bytes() == b'a\nb\r\n', 'the mirror checks bytes hidden by Git normalization')

    if os.name == 'posix':
        source_alias = root / 'source-alias'
        source_alias.symlink_to(source, target_is_directory=True)
        alias_mirror = root / 'alias-mirror'
        ut.sync_current_mirror(source_alias, alias_mirror, lambda *_: None)
        check((alias_mirror / 'Assets' / 'A.cs').read_text() == 'CCC', 'a symlink to the checkout remains a valid source')

        # On a filesystem with reliable ctime, changing the mirror bytes invalidates equality even if mtime is restored.
        mirrored_race = race_mirror / 'Assets' / 'A.cs'
        stamp = mirrored_race.stat().st_mtime_ns
        with patch.object(ut, 'local_apfs_devices', return_value={raced.stat().st_dev, mirrored_race.stat().st_dev}):
            ut.sync_current_mirror(source, race_mirror, lambda *_: None)
            mirrored_race.write_text('OLD')
            os.utime(mirrored_race, ns=(stamp, stamp))
            ut.sync_current_mirror(source, race_mirror, lambda *_: None)
        check(mirrored_race.read_text() == 'CCC', 'cached mirror equality invalidates when the destination changes')

        original_manifest = manifest.read_bytes()
        target = root / 'external-manifest.json'
        target.write_text(json.dumps({'dependencies': {'external': 'file:../../before'}}))
        manifest.unlink()
        manifest.symlink_to(target)
        def edit_link_target(*args, **kwargs):
            copied = sync(*args, **kwargs)
            if 'before' in target.read_text():
                target.write_text(json.dumps({'dependencies': {'external': 'file:../../after'}}))
            return copied
        try:
            with patch.object(ut, 'sync_mirror', side_effect=edit_link_target):
                ut.sync_current_mirror(source, race_mirror, lambda *_: None)
            mirrored = json.loads((race_mirror / 'Packages/manifest.json').read_text())['dependencies']['external']
            check(Path(mirrored[5:]).name == 'after', 'sync verifies the contents read through the manifest link')
        finally:
            manifest.unlink()
            manifest.write_bytes(original_manifest)

    (mirror / 'Assets' / 'deleted.cs').write_text('stale')
    (mirror / 'Library').mkdir(exist_ok=True)
    (mirror / 'Library' / 'keep').write_text('cache')
    answer = cli('--all')
    check(answer.returncode == 0 and not (mirror / 'Assets' / 'deleted.cs').exists(), 'deleted source content removed: ' + answer.stdout + answer.stderr)
    check((mirror / 'Library' / 'keep').read_text() == 'cache', 'Library is private to mirror')

    # A planted destination link must be replaced, never followed into an external directory.
    outside = root / 'outside'
    outside.mkdir()
    (outside / 'keep').write_text('external')
    link = mirror / 'Assets' / 'Linked'
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        print('· destination symlink check skipped: OS denied symlink creation')
    else:
        (source / 'Assets' / 'Linked').mkdir()
        (source / 'Assets' / 'Linked' / 'new').write_text('new')
        answer = cli('--all')
        check(answer.returncode == 0 and not link.is_symlink(), answer.stdout)
        check((outside / 'keep').read_text() == 'external' and not (outside / 'new').exists(), 'destination link does not expose external content')

    answer = cli('pool', '2', '--json')
    sibling = Path(str(mirror) + '-2')
    check(answer.returncode == 0 and json.loads(answer.stdout)['created'] == [str(sibling)] and sibling.is_dir(), answer.stdout)
    for name in outputs:
        check((mirror / name / 'Local').is_file(), f'sync preserves mirror-local {name}')
        check(not (sibling / name).exists(), f'pool skips root {name}')
    check((sibling / 'Assets/Build/Nested.cs').is_file(), 'pool copies nested Build')
    check(not (sibling / 'Logs' / '.run.lock').exists(), 'pool clone contains no live lock')
    (sibling / 'Library' / 'keep').write_text('second')
    check((mirror / 'Library' / 'keep').read_text() == 'cache', 'mirror files can change independently')
    answer = cli('pool', '2', '--json')
    pool_result = json.loads(answer.stdout)
    check(answer.returncode == 0 and pool_result['requested_size'] == 2 and pool_result['size'] == 2 and pool_result['created'] == [] and str(Path(str(mirror) + '-2')) in pool_result['existing'], 'JSON pool uses existing mirrors')
    cap = mirror / ut.platform.POOL_MAX_EDITORS
    check(not cap.exists() and pool_result['configured_max_editors'] is None, 'legacy pools keep their default')
    (sibling / ut.platform.POOL_MEMBER).unlink()  # migrate an existing pool created without member markers
    for bad in (('pool', '2', '--max-editors', '0'), ('pool', '2', '--max-editors=3'), ('--all', '--max-editors=1')):
        answer = cli(*bad, '--json')
        check(answer.returncode == 1 and 'error' in json.loads(answer.stdout) and not cap.exists(), 'invalid cap did not change the pool')
    answer = cli('pool', '2', '--max-editors=2', '--json', extra={'UT_MAX_EDITORS': '1'})
    pool_result = json.loads(answer.stdout)
    check(answer.returncode == 0 and pool_result['configured_max_editors'] == 2 and pool_result['max_editors'] == 1
          and cap.read_text().strip() == '2' and not (Path(str(mirror) + '-2') / ut.platform.POOL_MAX_EDITORS).exists(),
          'pool persists its own cap and reports the overriding environment')
    answer = cli('pool', '2', '--max-editors=1', '--json', extra={'UT_MIRROR': str(sibling)})
    check(answer.returncode == 1 and 'primary mirror' in json.loads(answer.stdout)['error']
          and cap.read_text().strip() == '2' and not Path(str(sibling) + '-2').exists(), 'pinned member cannot create a nested pool')
    unsafe = Path(str(mirror) + '-3')
    unsafe.mkdir()
    (unsafe / 'unrelated').touch()
    answer = cli('pool', '3', '--max-editors', '3', '--json')
    check(answer.returncode == 1 and cap.read_text().strip() == '2', 'incomplete pool creation leaves the previous cap')
    (unsafe / 'unrelated').unlink()
    unsafe.rmdir()
    check(cli('pool', '2', '--max-editors=1').returncode == 0, 'configure a single editor across both mirrors')
    answer = cli('kill', '--json')
    check(answer.returncode == 0 and json.loads(answer.stdout)['scope'] == 'checkout' and json.loads(answer.stdout)['mirrors'] == [], 'JSON kill reports idle')
    answer = cli('kill', '--json', extra={'UT_MIRROR': str(precious)})
    check(answer.returncode == 1 and json.loads(answer.stdout)['mirrors'][0]['status'] == 'unsafe_mirror' and (precious / 'Logs' / '.run.lock').exists(), 'JSON kill preserves unmarked directories')
    (precious / 'Logs' / '.run.lock').rmdir()

    # An active wrapper owns a pinned mirror; --no-wait never swaps it for the free copy.
    ready = root / 'ready'
    held = subprocess.Popen([sys.executable, str(ROOT / 'bin' / 'kit-unity'), '--all'],
                            env=dict(env, FAKE_HOLD='30', FAKE_READY=str(ready)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8')
    try:
        wait_for(ready, held)
        invalid = cli('kill', '--dry-run', '--json')
        check(invalid.returncode == 1 and json.loads(invalid.stdout)['action'] == 'kill' and held.poll() is None, 'dry-run cannot kill a live run')
        invalid = cli('pool', '3', '--dry-run', '--json')
        check(invalid.returncode == 1 and not Path(str(mirror) + '-3').exists(), 'dry-run cannot create a mirror')
        busy = cli('pool', '2', '--max-editors', '2', '--json')
        check(busy.returncode == 1 and cap.read_text().strip() == '1', 'busy pool keeps its configured cap')
        pin = {'UT_MIRROR': str(sibling), 'UT_RUN_DIR': str(root / 'pinned-results')}
        blocked = cli('--all', '--no-wait', '--json', extra=pin)
        check(blocked.returncode == 1 and 'free mirror' in json.loads(blocked.stdout)['error'], 'pinned sibling respects the primary cap when it is occupied')
        check(cli('--all', '--no-wait', '--json', extra=pin | {'UT_MAX_EDITORS': '2'}).returncode == 0,
              'environment can raise the cap and let the pinned sibling run alongside the primary')
        answer = cli('--no-wait', '--all', extra={'UT_RUN_DIR': str(root / 'other-results')})
        check(answer.returncode == 1 and not (Path(str(mirror) + '-2') / 'Logs' / '.run.lock').exists(), 'pinned mirror waits instead of swapping')
        answer = cli('status')
        check(answer.returncode == 1 and 'running' in answer.stdout, answer.stdout)
        answer = cli('kill', extra={'UT_SRC': str(root / 'other-source')})
        check(answer.returncode == 0 and held.poll() is None and "another checkout's run" in answer.stdout, answer.stdout)
        answer = cli('kill', '--all', '--json')
        stopped = json.loads(answer.stdout)
        check(answer.returncode == 0 and stopped['scope'] == 'all' and stopped['mirrors'][0]['status'] == 'stopped' and stopped['mirrors'][0]['pid'] == held.pid, answer.stdout)
        held.wait(timeout=15)
        child_pid = int(ready.read_text())
        check(ut.platform.process_command(child_pid) is None, 'kill stops editor process')
    finally:
        if held.poll() is None: ut.platform.stop_process_tree(held.pid)
        held.communicate(timeout=15)

    # A forcibly terminated wrapper leaves an independent watchdog to stop the editor and free its locks.
    ready.unlink()
    crashed = subprocess.Popen([sys.executable, str(ROOT / 'bin' / 'kit-unity'), '--all'],
                               env=dict(env, FAKE_HOLD='30', FAKE_READY=str(ready)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8')
    try:
        wait_for(ready, crashed)
        child_pid = int(ready.read_text())
        crashed.kill()
        crashed.wait(timeout=5)
        end = time.monotonic() + 15
        while time.monotonic() < end and ((mirror / 'Logs' / '.run.lock').exists() or (results / '.source.lock').exists() or ut.platform.process_command(child_pid) is not None):
            time.sleep(.1)
        check(ut.platform.process_command(child_pid) is None, 'watchdog stops editor after wrapper crash')
        check(not (mirror / 'Logs' / '.run.lock').exists() and not (results / '.source.lock').exists(), 'watchdog removes only locks owned by crashed run')
    finally:
        if crashed.poll() is None: ut.platform.stop_process_tree(crashed.pid)
        crashed.communicate(timeout=15)

    # Cooperative stop works without SIGTERM handlers, including native Windows TerminateProcess semantics.
    ready.unlink()
    cooperative = subprocess.Popen([sys.executable, str(ROOT / 'bin' / 'kit-unity'), '--all'],
                                   env=dict(env, FAKE_HOLD='30', FAKE_READY=str(ready)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8')
    sibling = None
    try:
        wait_for(ready, cooperative)
        child_pid = int(ready.read_text())
        sibling = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        sibling_lock = root / 'sibling' / 'Logs' / '.run.lock'
        sibling_lock.mkdir(parents=True)
        ut.write(sibling_lock / 'owner.json', json.dumps(dict(pid=sibling.pid, identity=ut.platform.process_identity(sibling.pid), token='sibling')))
        check(ut.platform.request_stop(cooperative.pid, ut.platform.process_identity(cooperative.pid)), 'cooperative request verifies owner identity')
        output = cooperative.communicate(timeout=10)[0]
        check(cooperative.returncode == 143 and 'editor stopped' in output, output)
        check(ut.platform.process_command(child_pid) is None, 'cooperative stop ends editor process')
        check(not (mirror / 'Logs' / '.run.lock').exists() and not (results / '.source.lock').exists(), 'cooperative stop immediately releases both owned locks')
        check((results / 'unity-EditMode.log').exists() and not (results / 'results-EditMode.xml').exists(), 'interrupted run retains its own log and no stale successful XML')
        check(sibling.poll() is None and sibling_lock.exists(), 'cooperative stop preserves sibling process and lock')
        check(cli('status', '--wait').returncode == 143, 'wait exposes cooperative stop verdict')
    finally:
        if cooperative.poll() is None: ut.platform.stop_process_tree(cooperative.pid)
        cooperative.communicate(timeout=15)
        if sibling is not None:
            ut.platform.stop_process_tree(sibling.pid)
            sibling.wait(timeout=10)
        if 'sibling_lock' in locals(): ut.remove(sibling_lock)

    # A queued request also releases its source lock and waiting marker without disturbing the holder.
    ready.unlink()
    holder = subprocess.Popen([sys.executable, str(ROOT / 'bin' / 'kit-unity'), '--all'],
                              env=dict(env, FAKE_HOLD='30', FAKE_READY=str(ready)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8')
    queued = None
    try:
        wait_for(ready, holder)
        queued_dir = root / 'queued-results'
        queued = subprocess.Popen([sys.executable, str(ROOT / 'bin' / 'kit-unity'), '--all'],
                                  env=dict(env, UT_RUN_DIR=str(queued_dir)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8')
        mark = mirror.parent / '.waiting' / str(queued.pid)
        wait_for(mark, queued)
        check(ut.platform.request_stop(queued.pid, ut.platform.process_identity(queued.pid)), 'request queued wrapper stop')
        output = queued.communicate(timeout=10)[0]
        check(queued.returncode == 143 and not mark.exists() and not (queued_dir / '.source.lock').exists(), output)
        check(holder.poll() is None and (mirror / 'Logs' / '.run.lock').exists(), 'queued stop preserves current holder and mirror lock')
    finally:
        if queued is not None:
            if queued.poll() is None: ut.platform.stop_process_tree(queued.pid)
            queued.communicate(timeout=15)
        if holder.poll() is None:
            ut.platform.request_stop(holder.pid, ut.platform.process_identity(holder.pid))
        holder.communicate(timeout=15)

    # Reused/uninspectable PIDs never cause deletion or killing.
    stale = root / 'stale-lock'
    stale.mkdir()
    ut.write(stale / 'owner.json', json.dumps(dict(pid=12345, identity='old', token='old')))
    os.utime(stale, (1, 1))
    with patch.object(ut.platform, 'process_identity', return_value='new'), patch.object(ut.platform, 'process_command', return_value='another program'):
        ut.write(stale / 'wrapper', 12345)
        os.utime(stale, (1, 1))
        check(not ut.reclaim(stale), 'reused PID keeps lock for manual resolution')
    with patch.object(ut.platform, 'process_identity', side_effect=OSError('denied')):
        try: ut.reclaim(stale)
        except OSError: pass
        else: raise AssertionError('inaccessible process must fail closed')
        check(stale.exists(), 'uninspectable lock retained')
    with patch.object(ut.platform, 'process_identity', return_value=None), patch.object(ut.platform, 'process_command', return_value=None):
        check(ut.reclaim(stale), 'dead old lock is reclaimable')

    # Large Git subprocesses and file transfers also poll cancellation, rather than waiting for OS signals.
    replies = [subprocess.CompletedProcess([], 0, stdout=s) for s in ('clean\0', '', '\0' + '123\nold1\nold2\nclean')]
    with patch.object(ut, 'git', side_effect=replies), patch.object(ut, 'time') as clock, patch.object(ut, 'check_stop', side_effect=[None, ut.StopRequested]):
        clock.monotonic.side_effect = [1.0, 1.02, 1.04, 1.11]
        try: ut.date_sources(root)
        except ut.StopRequested: pass
        else: raise AssertionError('dating sources ignored a pending stop')
        check(clock.monotonic.call_count == 4, 'stop polling in history uses elapsed time rather than line count')
    with patch.object(ut.platform, 'stop_requested', side_effect=[False, True]), patch.object(ut.platform, 'stop_process_tree', wraps=ut.platform.stop_process_tree) as stop:
        try: ut.checked_process([sys.executable, '-c', 'import time; time.sleep(30)'])
        except ut.StopRequested: pass
        else: raise AssertionError('long-running subprocess ignored cooperative stop')
        check(stop.call_count == 1 and ut.platform.process_command(stop.call_args.args[0]) is None, 'cancelled Git-like subprocess is stopped before returning')
    large = root / 'large-source'
    large.write_bytes(b'x' * (3 * 1024 * 1024))
    independent = root / 'independent-copy'
    ut.copy_content(large, independent)
    independent.write_bytes(b'changed mirror')
    check(large.read_bytes() == b'x' * (3 * 1024 * 1024), 'mirror writes keep the source independent')
    partial = root / 'partial-copy'
    with patch.object(ut, 'clone_file', return_value=False), patch.object(ut.platform, 'stop_requested', side_effect=[False, True]):
        try: ut.copy_content(large, partial)
        except ut.StopRequested: pass
        else: raise AssertionError('file sync ignored cooperative stop')
    check(large.stat().st_size == 3 * 1024 * 1024 and partial.stat().st_size == 1024 * 1024, 'copy cancellation leaves source unchanged')

    # Independent summary parsing protects suite failures even when every leaf passed.
    suite = results / 'suite.xml'
    suite.write_text('<test-run total="1" passed="1" failed="0" skipped="0" result="Failed"><test-suite result="Failed"><test-case fullname="A.Pass" result="Passed"/></test-suite></test-run>')
    check(ut.summarize(suite, ut.Scope(options('--all'), results), results / 'last-failed', 0, .1)[0] == 2, 'failed suite cannot become green')
    check(cli('--failed', '--json').returncode != 0, 'suite failure cannot make retry green')
    suite.write_text('<test-run total="0" passed="0" failed="0" result="Failed"/>')
    check(ut.summarize(suite, ut.Scope(options('--all'), results), results / 'last-failed', 2, .1)[0] == 2, 'zero tests and fixture failure is failure')
    suite.write_text('<test-run total="0" passed="0" failed="0"/>')
    check(ut.summarize(suite, ut.Scope(options('--all'), results), results / 'last-failed', 17, .1)[0] == 3, 'zero tests and editor failure is runner error')
    suite.write_text('<other total="1" passed="1" failed="0"><test-case result="Passed"/></other>')
    check(ut.summarize(suite, ut.Scope(options('--all'), results), results / 'last-failed', 0, .1)[0] == 3, 'wrong root rejected')
    check(cli('--failed', '--json').returncode != 0, 'invalid results cannot reuse old failures')
    suite.write_text('<test-run total="1" passed="0" failed="1"><test-case fullname="A.Fail" result="Failed"/></test-run>')
    check(ut.summarize(suite, ut.Scope(options('--all'), results), results / 'last-failed', 2, .1)[0] == 2 and ut.Scope(options('--failed'), results).ordered == ['A.Fail'], 'reliable failed leaf remains retryable')
    suite.write_text('<test-run total="1" passed="0" failed="0" inconclusive="1"><test-case fullname="A.Inconclusive" result="Inconclusive"/></test-run>')
    check(ut.summarize(suite, ut.Scope(options('--all'), results), results / 'last-failed', 0, .1)[0] == 2 and ut.Scope(options('--failed'), results).ordered == ['A.Inconclusive'], 'inconclusive leaf remains retryable')
    check(ut.summarize(suite, ut.Scope(options('--all'), results), results / 'last-failed', 0, .1, timed_out=True)[0] == 5 and cli('--failed', '--json').returncode != 0, 'timeout invalidates prior fail list')
    suite.write_text('<test-run total="1" passed="0" failed="0" skipped="0"/>')
    check(ut.summarize(suite, ut.Scope(options('--all'), results), results / 'failed', 0, .1)[0] == 3, 'unaccounted tests cannot become green')
    suite.write_text('<test-run total="2" passed="2" failed="0"><test-case fullname="A.Pass" result="Passed"/></test-run>')
    check(ut.summarize(suite, ut.Scope(options('--all'), results), results / 'failed', 0, .1)[0] == 3, 'missing test cases cannot become green')

print('✓ native kit-unity: filters, sync, safety, fake editor lifecycle, reports, timeout, pool and PID ownership')

# kit-test's restriction must reach every Unity selection mode, including assembly and ordered runs.
with tempfile.TemporaryDirectory() as directory:
    run_dir = Path(directory)
    restriction = r'^N\.Fx\.'
    excluded = r'^N\.Fx\.Bad(?:$|[.(])'
    with patch.dict(os.environ, {'GT_TEST_FILTER': restriction, 'GT_TEST_EXCLUDE': excluded}):
        for argv in (['--all'], ['-a', 'Tests'], ['N.Fx']):
            scope = ut.Scope(ut.Options(argv), run_dir)
            args = scope.arguments(run_dir, run_dir)
            pattern = args[args.index('-testFilter') + 1]
            check('!' + excluded in pattern.split(';'), 'Unity must receive an independent NUnit exclusion')
            check(any(ut.re.search(part, 'N.Fx.Good') for part in pattern.split(';') if not part.startswith('!')),
                  'included test disappeared')
        names = run_dir / 'names.txt'
        names.write_text('N.Fx.Bad\nN.Fx.Good\n')
        scope = ut.Scope(ut.Options(['--names', str(names)]), run_dir)
        check(scope.ordered == ['N.Fx.Good'], 'ordered names must exclude ignored tests')
        names.write_text('N.Fx.Bad\n')
        scope = ut.Scope(ut.Options(['--names', str(names)]), run_dir)
        check(scope.ordered == [] and scope.unity_filter == '(?!)', 'empty ordered selection must not broaden scope')
