#!/usr/bin/env python3
"""Drive saved reports and idle status as a CLI client, without launching an editor."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

BIN = Path(__file__).resolve().parents[1] / 'bin'

with tempfile.TemporaryDirectory() as tmp:
    project = Path(tmp)
    results = project / 'Library' / 'kit-test'
    unity = project / 'direct'
    env = dict(os.environ, UT_SRC=tmp, UT_RUN_DIR=str(unity), UT_MIRROR=str(project / 'mirror'),
               UT_UNITY=str(project / 'missing-editor'), KIT_CACHE_DIR=str(project / 'cache'))

    def call(tool, args, code):
        proc = subprocess.run([sys.executable, str(BIN / tool), *args, '--json'], cwd=tmp, env=env,
                              capture_output=True, encoding='utf-8', timeout=10)
        assert proc.returncode == code, (args, proc.stdout, proc.stderr)
        obj = json.loads(proc.stdout)
        assert (obj['schema_version'], obj['exit_code'], obj['tool']) == (1, code, tool), obj
        return obj

    assert call('kit-test', ['status'], 0)['state'] == 'idle'
    assert call('kit-unity', ['status'], 0)['mirrors'][0]['state'] == 'idle'
    assert call('kit-test', ['--report'], 4)['status'] == 'no_record'
    assert call('kit-unity', ['report'], 1)['status'] == 'no_record'
    assert not results.exists() and not unity.exists()
    results.mkdir(parents=True)
    unity.mkdir()
    record = results / 'last-failed.txt'
    record.write_text('', encoding='utf-8')
    assert call('kit-test', ['--report'], 0)['status'] == 'empty'
    xml = ('<test-run><test-case result="Failed" fullname="Example.Fail"><failure>'
           '<message>unexpected π</message><stack-trace>at Example.Fail</stack-trace>'
           '</failure></test-case></test-run>')
    (results / 'unity-1.xml').write_text(xml, encoding='utf-8')
    (unity / 'results-EditMode.xml').write_text(xml, encoding='utf-8')
    (unity / 'unity-EditMode.log').write_text('A.cs(1,2): error CS0103: missing\n' * 2, encoding='utf-8')
    record.write_text('test\tExample.Fail\ncompile\tExample.Runtime\n', encoding='utf-8')
    (results / 'compile-errors.txt').write_text('Example.Runtime\tA.cs: error CS0103\n', encoding='utf-8')

    report = call('kit-test', ['--report'], 2)
    assert report['total_failures'] == 2
    assert report['failures'][0]['cases'][0]['message'] == 'unexpected π'
    assert report['failures'][1]['diagnostics'] == ['A.cs: error CS0103']
    assert call('kit-test', ['--report', 'Other'], 4)['status'] == 'no_match'
    report = call('kit-unity', ['report', 'EditMode'], 2)
    assert report['failures'][0]['name'] == 'Example.Fail'
    assert call('kit-unity', ['log', '--errors'], 2)['errors'] == ['A.cs(1,2): error CS0103: missing']
    (unity / 'results-EditMode.xml').write_text(
        '<test-run result="Failed"><test-suite fullname="SetUp" result="Failed">'
        '<failure><message>setup failed</message></failure></test-suite></test-run>', encoding='utf-8')
    assert call('kit-unity', ['report'], 2)['failures'][0]['message'] == 'setup failed'
    (unity / 'results-EditMode.xml').write_text('<test-run total="1" failed="1"/>', encoding='utf-8')
    assert call('kit-unity', ['report'], 1)['status'] == 'unreadable'
    (unity / 'results-EditMode.xml').write_text('partial', encoding='utf-8')
    assert call('kit-unity', ['report'], 1)['status'] == 'unreadable'
print('✓ CLI JSON snapshots and saved failure reports preserve exit codes and Unicode diagnostics')
