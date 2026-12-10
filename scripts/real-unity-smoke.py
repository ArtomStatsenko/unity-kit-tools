#!/usr/bin/env python3
"""Validate an installed wheel against a locally activated Unity 6000.3.21f1 editor."""
import argparse
import contextlib
from importlib import metadata
import json
import math
import os
from pathlib import Path
import platform as system
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
import xml.etree.ElementTree as ET

UNITY_VERSION = '6000.3.21f1'
TEST_FRAMEWORK = '1.6.0'
PHASE_TIMEOUT = 600
TEST_NAME = 'Acme.Example.CalculatorTests.Adds'
TEST_SOURCE = '''using NUnit.Framework;
namespace Acme.Example
{
    public class CalculatorTests
    {
        [Test] public void Adds() => Assert.That(Calculator.Add(2, 3), Is.EqualTo(5));
    }
}
'''


class SmokeFailure(Exception):
    """Only static diagnostic codes enter the shareable report."""


def require(condition, code):
    if not condition:
        raise SmokeFailure(code)


def xml_counts(path, passed, failed):
    try:
        root = ET.parse(path).getroot()
        counts = {key: int(root.get(key, '-1')) for key in ('total', 'passed', 'failed', 'skipped')}
        cases = list(root.iter('test-case'))
    except (OSError, ET.ParseError, ValueError):
        raise SmokeFailure('missing_or_invalid_result_xml') from None
    require(counts == dict(total=1, passed=passed, failed=failed, skipped=0), 'unexpected_xml_counts')
    require(len(cases) == 1 and cases[0].get('fullname') == TEST_NAME, 'unexpected_xml_test_selection')
    require(cases[0].get('result') == ('Passed' if passed else 'Failed'), 'unexpected_xml_test_result')
    try:
        test_sec = float(root.get('duration', 'nan'))
    except ValueError:
        raise SmokeFailure('invalid_xml_duration') from None
    require(math.isfinite(test_sec) and test_sec >= 0, 'invalid_xml_duration')
    return dict(counts, test_sec=test_sec)


def summary_counts(text):
    match = re.search(r'^[✓✗] (\d+) tests · (\d+) passed on \.NET · (\d+) passed in Unity(.*)$', text, re.M)
    require(match is not None, 'missing_runner_verdict')
    total, net, unity = map(int, match.groups()[:3])
    tail = match.group(4)
    failure = re.search(r' · (\d+) failed · (\d+) skipped', tail)
    require(failure is not None, 'missing_runner_failure_counts')
    cached = re.search(r' · (\d+) cached', tail)
    provisional = re.search(r' · (\d+) provisional', tail)
    return dict(total=total, passed_net=net, passed_unity=unity, failed=int(failure[1]), skipped=int(failure[2]),
                cached=int(cached[1]) if cached else 0, provisional=int(provisional[1]) if provisional else 0)


def journal_records(cache):
    paths = list((cache / 'kit-test').glob('*/runs.jsonl'))
    require(len(paths) <= 1, 'unexpected_multiple_project_journals')
    if not paths:
        return []
    try:
        return [json.loads(line) for line in paths[0].read_text(encoding='utf-8').splitlines() if line.strip()]
    except (OSError, ValueError):
        raise SmokeFailure('invalid_run_journal') from None


def sanitized_journal(record):
    require(isinstance(record, dict) and record.get('schema_version') == 2, 'unexpected_journal_schema')
    require(record.get('code') == 0 and record.get('cached') == 0 and record.get('flaky') == 0, 'unexpected_journal_verdict')
    result = {}
    for key in ('schema_version', 'code', 'cached', 'flaky', 'total_sec', 'plan_sec', 'net_sec', 'unity_sec'):
        value = record.get(key)
        require(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0,
                'missing_or_invalid_journal_metric')
        result[key] = value
    runs = record.get('unity_runs', [])
    require(isinstance(runs, list), 'invalid_unity_run_metrics')
    result['unity_runs'] = []
    for run in runs:
        require(isinstance(run, dict), 'invalid_unity_run_metrics')
        metrics = {}
        for key in ('sec', 'sync_sec', 'unity_sec', 'tests_sec'):
            value = run.get(key)
            require(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0,
                    'missing_or_invalid_unity_metric')
            metrics[key] = value
        result['unity_runs'].append(metrics)
    return result


class Smoke:
    def __init__(self, root, editor, report, native):
        self.root, self.editor, self.report, self.native = root, editor, report, native
        self.project, self.mirror, self.cache = root / 'project', root / 'mirror', root / 'cache'
        self.child = None
        self.child_identity = None
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(('UT_', 'GT_', 'KIT_', 'GIT_')) and key not in ('JOBS',)}
        self.env.update(UT_SRC=str(self.project), UT_MIRROR=str(self.mirror), UT_UNITY=str(editor),
                        UT_MAX_EDITORS='1', KIT_CACHE_DIR=str(self.cache), PYTHONUTF8='1',
                        DOTNET_CLI_TELEMETRY_OPTOUT='1', DOTNET_SKIP_FIRST_TIME_EXPERIENCE='1', DOTNET_NOLOGO='1',
                        MSBUILDDISABLENODEREUSE='1', DOTNET_CLI_USE_MSBUILD_SERVER='0',
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        self.logs = root / 'logs'
        self.logs.mkdir()
        (root / 'NuGet.Config').write_text('<configuration><packageSources><clear /></packageSources></configuration>\n', encoding='utf-8')

    def stop_child(self, cooperative):
        child = self.child
        if child is None or child.poll() is not None:
            return
        if cooperative and self.native.request_stop(child.pid, self.child_identity):
            with contextlib.suppress(subprocess.TimeoutExpired):
                child.wait(timeout=30)
        if child.poll() is None:
            self.native.stop_process_tree(child.pid, identity=self.child_identity)
            child.wait(timeout=10)

    def run(self, name, command, timeout=PHASE_TIMEOUT + 60, cooperative=False, env=None):
        phase = dict(name=name, status='running', exit_code=None)
        self.report['phases'].append(phase)
        started = time.monotonic()
        try:
            with (self.logs / (name + '.log')).open('wb') as log:
                self.child = subprocess.Popen(command, cwd=self.project, env=env or self.env, stdout=log,
                                              stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, shell=False)
                self.child_identity = self.native.process_identity(self.child.pid)
                try:
                    phase['exit_code'] = self.child.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    phase['timed_out'] = True
                    self.stop_child(cooperative)
                    phase['exit_code'] = self.child.returncode
                    raise SmokeFailure('command_timeout') from None
            return phase, (self.logs / (name + '.log')).read_text(encoding='utf-8', errors='replace')
        except BaseException:
            self.stop_child(cooperative)
            phase['status'] = 'failed'
            raise
        finally:
            phase['wall_sec'] = round(time.monotonic() - started, 3)
            if self.child is not None and self.child.poll() is not None:
                self.child = None
                self.child_identity = None

    def tool(self, name):
        path = Path(sysconfig.get_path('scripts')) / (name + ('.exe' if os.name == 'nt' else ''))
        require(path.is_file(), 'installed_console_entry_point_missing')
        return str(path)

    def prepare(self):
        self.project.mkdir()
        files = {
            '.gitignore': 'Library/\nTemp/\nLogs/\nobj/\nUserSettings/\n',
            'ProjectSettings/ProjectVersion.txt': f'm_EditorVersion: {UNITY_VERSION}\n',
            'Packages/manifest.json': json.dumps({'dependencies': {'com.unity.test-framework': TEST_FRAMEWORK}}, indent=2),
            'Assets/Runtime/Example.Runtime.asmdef': json.dumps({'name': 'Example.Runtime'}),
            'Assets/Runtime/Calculator.cs': 'namespace Acme.Example { public static class Calculator { public static int Add(int a, int b) => a + b; } }\n',
            'Assets/Tests/Example.Tests.asmdef': json.dumps({'name': 'Example.Tests', 'references': ['Example.Runtime'],
                                                         'includePlatforms': ['Editor'], 'optionalUnityReferences': ['TestAssemblies']}),
            'Assets/Tests/CalculatorTests.cs': TEST_SOURCE,
        }
        for path, contents in files.items():
            target = self.project / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(contents, encoding='utf-8')
        require(shutil.which('git') is not None, 'git_missing')
        for number, args in enumerate((['init', '-q'], ['add', '.'],
                                       ['-c', 'user.name=Smoke Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Generic fixture'])):
            phase, _ = self.run(f'fixture_git_{number + 1}', ['git', *args], timeout=30)
            require(phase['exit_code'] == 0, 'temporary_git_project_setup_failed')
            phase['status'] = 'passed'

    def direct(self, name, expected_exit, passed, failed, platform='EditMode'):
        output = self.root / name
        env = dict(self.env, UT_RUN_DIR=str(output))
        phase, _ = self.run(name, [self.tool('kit-unity'), platform, '--exact', TEST_NAME, '--timeout', str(PHASE_TIMEOUT)],
                            cooperative=True, env=env)
        require(phase['exit_code'] == expected_exit, 'unexpected_direct_unity_exit')
        phase['xml'] = xml_counts(output / f'results-{platform}.xml', passed, failed)
        phase['status'] = 'passed'

    def mixed(self, name, learning):
        output = self.project / 'Library/kit-test'
        tsv = output / 'results/Example.Tests.tsv'
        tsv.unlink(missing_ok=True)  # only a pass produced by this invocation is evidence
        before = journal_records(self.cache)
        phase, text = self.run(name, [self.tool('kit-test'), '--all', '--no-cache', '--timeout', str(PHASE_TIMEOUT)], cooperative=True)
        require(phase['exit_code'] == 0, 'unexpected_mixed_runner_exit')
        phase['counts'] = summary_counts(text)
        expected = dict(total=1, passed_net=0 if learning else 1, passed_unity=1 if learning else 0,
                        failed=0, skipped=0, cached=0, provisional=0)
        require(phase['counts'] == expected, 'unexpected_mixed_runner_counts_or_route')
        records = journal_records(self.cache)
        require(len(records) == len(before) + 1, 'missing_or_duplicate_journal_record')
        phase['journal'] = sanitized_journal(records[-1])
        require(bool(phase['journal']['unity_runs']) == learning, 'unexpected_unity_launch_route')
        if not learning:
            require(phase['journal']['unity_sec'] == 0, 'unexpected_unity_duration_on_net_route')
        require(tsv.is_file() and any(line.startswith(f'Passed\t{TEST_NAME}\t') for line in tsv.read_text(encoding='utf-8').splitlines()),
                'missing_current_net_pass_evidence')
        if learning:
            xmls = list(output.glob('unity-*.xml'))
            require(len(xmls) == 1, 'unexpected_learning_xml_selection')
            phase['xml'] = xml_counts(xmls[0], 1, 0)
        phase['status'] = 'passed'

    def execute(self):
        self.prepare()
        phase, text = self.run('editor_version', [str(self.editor), '-version'], timeout=30)
        versions = re.findall(r'\b\d+\.\d+\.\d+[abfp]\d+\b', text)
        require(phase['exit_code'] == 0 and UNITY_VERSION in versions, 'editor_version_mismatch_or_unreadable')
        self.report['editor_version'] = UNITY_VERSION
        phase['status'] = 'passed'
        self.direct('direct_pass', 0, 1, 0)
        lock = self.mirror / 'Packages/packages-lock.json'
        require(lock.is_file(), 'resolved_package_lock_missing')
        shutil.copy2(lock, self.project / 'Packages/packages-lock.json')
        test = self.project / 'Assets/Tests/CalculatorTests.cs'
        try:
            test.write_text(TEST_SOURCE.replace('Is.EqualTo(5)', 'Is.EqualTo(6)'), encoding='utf-8')
            self.direct('direct_expected_failure', 2, 0, 1)
        finally:
            test.write_text(TEST_SOURCE, encoding='utf-8')
        asmdef = self.project / 'Assets/Tests/Example.Tests.asmdef'
        original = asmdef.read_text(encoding='utf-8')
        playmode = json.loads(original)
        del playmode['includePlatforms']
        try:
            asmdef.write_text(json.dumps(playmode), encoding='utf-8')
            self.direct('playmode_pass', 0, 1, 0, 'PlayMode')
            test.write_text(TEST_SOURCE.replace('Is.EqualTo(5)', 'Is.EqualTo(6)'), encoding='utf-8')
            self.direct('playmode_expected_failure', 2, 0, 1, 'PlayMode')
        finally:
            asmdef.write_text(original, encoding='utf-8')
            test.write_text(TEST_SOURCE, encoding='utf-8')
        dotnet = shutil.which('dotnet')
        sdk_versions = []
        if dotnet:
            phase, text = self.run('dotnet_sdk', [dotnet, '--list-sdks'], timeout=30)
            sdk_versions = re.findall(r'^(\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?)\s+\[', text, re.M) if phase['exit_code'] == 0 else []
            phase['status'] = 'passed' if any(version.startswith('8.') for version in sdk_versions) else 'blocked'
        self.report['dotnet_sdk_versions'] = sdk_versions
        if not any(version.startswith('8.') for version in sdk_versions):
            self.report['blocked'].append('dotnet_sdk_8_missing_or_unavailable')
            for name in ('mixed_learning', 'mixed_learned_net'):
                self.report['phases'].append(dict(name=name, status='blocked', reason='dotnet_sdk_8_missing_or_unavailable'))
            return
        self.mixed('mixed_learning', learning=True)
        self.mixed('mixed_learned_net', learning=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--editor', required=True, type=Path, help='locally installed and activated Unity executable')
    parser.add_argument('--report', required=True, type=Path, help='new JSON report file to create')
    args = parser.parse_args(argv)
    if sys.version_info < (3, 11):
        parser.error('Python 3.11 or newer is required')
    try:
        target = args.report.expanduser().open('x', encoding='utf-8')
    except OSError:
        print('Cannot create report: choose a new file in an existing writable directory.', file=sys.stderr)
        return 1
    report = dict(schema_version=1, status='failed', platform=dict(system=system.system(), release=system.release(), machine=system.machine()),
                  python=system.python_version(), required_editor_version=UNITY_VERSION, test_framework=TEST_FRAMEWORK,
                  phases=[], blocked=[], errors=[], artifacts_retained=False)
    root = runner = None
    try:
        from kit_tools import kit_platform as native
        report['tools_version'] = metadata.version('unity-kit-tools')
        editor = args.editor.expanduser().resolve()
        require(editor.is_file(), 'editor_executable_missing')
        root = Path(tempfile.mkdtemp(prefix='unity-kit-smoke-'))
        runner = Smoke(root, editor, report, native)
        runner.execute()
        report['status'] = 'blocked' if report['blocked'] else 'passed'
    except KeyboardInterrupt:
        report['errors'].append('interrupted')
    except SmokeFailure as error:
        report['errors'].append(str(error))
    except (ImportError, metadata.PackageNotFoundError):
        report['blocked'].append('unity_kit_tools_not_installed_in_current_python')
        report['status'] = 'blocked'
    except BaseException as error:
        report['errors'].append('unexpected_' + type(error).__name__)
    finally:
        if runner is not None:
            try:
                runner.stop_child(cooperative=True)
            except BaseException:
                report['errors'].append('owned_process_cleanup_failed')
                report['status'] = 'failed'
        for phase in report['phases']:
            if phase['status'] == 'running':
                phase['status'] = 'failed'
        if root is not None:
            if report['status'] == 'passed' and not report['errors']:
                try:
                    shutil.rmtree(root)
                except OSError:
                    report['errors'].append('temporary_workspace_cleanup_failed')
                    report['status'] = 'failed'
            if root.exists():
                report['artifacts_retained'] = True
                report['workspace_id'] = root.name
                print('Local artifacts retained in the system temporary directory; workspace id: ' + root.name)
        if report['errors']:
            report['status'] = 'failed'
        with target:
            json.dump(report, target, ensure_ascii=True, indent=2, allow_nan=False)
            target.write('\n')
    print('Smoke result: ' + report['status'])
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    sys.exit(main())
