#!/usr/bin/env python3
"""The portable smoke harness must reject missing current execution evidence; no editor or network."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('real_unity_smoke_check', ROOT / 'scripts/real-unity-smoke.py')
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

with tempfile.TemporaryDirectory(prefix='kit-smoke-check-') as tmp:
    root = Path(tmp)
    xml = root / 'results.xml'
    for text, expected in (
        ('not XML', 'missing_or_invalid_result_xml'),
        ('<test-run total="0" passed="0" failed="0" skipped="0" duration="0"/>', 'unexpected_xml_counts'),
    ):
        xml.write_text(text, encoding='utf-8')
        try:
            smoke.xml_counts(xml, 1, 0)
        except smoke.SmokeFailure as error:
            assert str(error) == expected, error
        else:
            raise AssertionError('Missing or zero-test XML was accepted as a pass')
    xml.write_text('<test-run total="1" passed="1" failed="0" skipped="0" duration="0.125">'
                   f'<test-case fullname="{smoke.TEST_NAME}" result="Passed"/></test-run>', encoding='utf-8')
    assert smoke.xml_counts(xml, 1, 0)['passed'] == 1

    report = {'phases': []}
    runner = smoke.Smoke(root, root / 'unused-editor', report, native=None)
    runner.tool = lambda name: name  # run() below is a stand-in, so no installed command is executed
    tsv = runner.project / 'Library/kit-test/results/Example.Tests.tsv'
    tsv.parent.mkdir(parents=True)
    passed_tsv = f'Passed\t{smoke.TEST_NAME}\t\n'
    tsv.write_text(passed_tsv, encoding='utf-8')
    journal = runner.cache / 'kit-test/fixture-project/runs.jsonl'
    journal.parent.mkdir(parents=True)
    row = dict(schema_version=2, code=0, cached=0, flaky=0, total_sec=.4, plan_sec=.1, net_sec=.3, unity_sec=0)

    def current_run(recreate_tsv):
        def run(name, *args, **kwargs):
            with journal.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(row) + '\n')
            if recreate_tsv:
                tsv.write_text(passed_tsv, encoding='utf-8')
            phase = {'name': name, 'exit_code': 0}
            report['phases'].append(phase)
            return phase, '✓ 1 tests · 1 passed on .NET · 0 passed in Unity · 0 failed · 0 skipped · 0s'
        return run

    runner.run = current_run(recreate_tsv=False)
    try:
        runner.mixed('stale_pass', learning=False)
    except smoke.SmokeFailure as error:
        assert str(error) == 'missing_current_net_pass_evidence', error
    else:
        raise AssertionError('Stale TSV plus a new passing summary/journal was accepted')
    runner.run = current_run(recreate_tsv=True)
    runner.mixed('current_pass', learning=False)
    assert report['phases'][-1]['status'] == 'passed'
    assert report['phases'][-1]['counts']['passed_net'] == 1
    assert report['phases'][-1]['journal']['unity_runs'] == []

print('✓ real-Unity smoke rejects zero/malformed XML and stale .NET passes; current evidence passes')
