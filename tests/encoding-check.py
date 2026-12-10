#!/usr/bin/env python3
"""UTF-8 metrics, XML names and .NET TSV reports survive a Windows legacy code page."""
import builtins
import contextlib
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader('encoding_check', str(ROOT / 'bin/kit-test'))
graph = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(graph)


def legacy_open(file, mode='r', *args, **kwargs):
    # Only locale-default operations change; explicit UTF-8 and binary boundaries keep their behavior.
    if 'b' not in mode and len(args) < 2 and kwargs.get('encoding') is None:
        kwargs['encoding'] = 'cp1252'
    return builtins.open(file, mode, *args, **kwargs)


original_text_encoding = subprocess._text_encoding
original_host_run = graph.host_run
try:
    subprocess._text_encoding = lambda: 'cp1252'
    graph.open = legacy_open
    with tempfile.TemporaryDirectory(prefix='kit-encoding-') as tmp:
        graph.HERE = graph.OUT = tmp
        graph.say = lambda line: None
        unity_name = 'Example.Tests.Проверка(кофе)'
        run = ET.Element('test-run', total='1', passed='1', failed='0', skipped='0', duration='0.125')
        assembly = ET.SubElement(run, 'test-suite', type='Assembly', name='Game.Tests.dll')
        fixture = ET.SubElement(assembly, 'test-suite', type='TestFixture', fullname='Example.Tests')
        ET.SubElement(fixture, 'test-case', fullname=unity_name, methodname='Проверка', result='Passed', duration='0.125')
        xml = ET.tostring(run, encoding='unicode')
        child = ('#!/usr/bin/env python3\nimport os, sys\nfrom pathlib import Path\n'
                 + f"sys.stdout.buffer.write({'sync    ✓ 0 files · 3s'!r}.encode('utf-8') + b'\\n')\n"
                 + f"(Path(os.environ['UT_RUN_DIR'])/'results-EditMode.xml').write_text({xml!r}, encoding='utf-8')\n")
        Path(tmp, 'kit-unity').write_text(child, encoding='utf-8')
        code, found = graph.unity_run(['--all'], 'encoding')
        assert code == 0 and found[unity_name][:3] == ('Passed', 'Game.Tests', 'Example.Tests'), (code, found)
        assert graph.UNITY_RUNS[-1]['sync_sec'] == 3.0, graph.UNITY_RUNS
        assert graph.UNITY_RUNS[-1]['sec'] > 0, 'Sub-second elapsed time must remain measurable'

        Path(tmp, 'results').mkdir()
        net_name = 'Example.Tests.Другой(é)'
        message = 'ожидалось café, получено чай'
        payload = f'listed\t{net_name}\tДругой\tRunnable\tExample.Tests\nFailed\t{net_name}\t{message}\n'
        def fake_host(command, output, deadline):
            Path(output).write_bytes(payload.encode('utf-8'))
            return 0, []
        graph.host_run = fake_host
        listed, outcomes, messages, note = graph.test_node('Native.Tests', 'unused-host.dll', None)
        assert listed == [(net_name, 'Example.Tests')] and outcomes == {net_name: 'Failed'}, (listed, outcomes)
        assert messages[net_name] == message and note == '', (messages, note)
        graph.record_failures([('test', net_name)])
        assert graph.recorded_failures() == [('test', net_name)]
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            report_code = graph.show_report([])
        assert report_code == 2 and net_name in captured.getvalue() and message in captured.getvalue(), captured.getvalue()
finally:
    subprocess._text_encoding = original_text_encoding
    graph.host_run = original_host_run
    del graph.open

print('✓ UTF-8 Unity metrics and Unicode XML/TSV reports under a legacy Windows code page')
