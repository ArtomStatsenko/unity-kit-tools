#!/usr/bin/env python3
from pathlib import Path
import importlib.util
import json
import subprocess
import sys
import tempfile

path = Path(__file__).resolve().parent.parent / 'scripts/kit-stats.py'
spec = importlib.util.spec_from_file_location('kit_stats', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
records = [dict(scope='all', platform='linux', tool_revision='a', total_sec=x, code=code) for x,code in [(4,0),(8,2),(6,0)]]
result = module.summarize(records)[0]
assert result['runs'] == 3 and result['failed'] == 1
assert result['total_sec'] == dict(samples=3, median=6, min=4, max=8)
assert len(module.summarize(records + [dict(scope='all', platform='win32', total_sec=1)])) == 2
assert module.summarize([dict(total_sec=float('nan'))])[0].get('total_sec') is None
extremes = module.summarize(iter([dict(total_sec=x) for x in [10**400, 1.6e308, 1.7e308]]))[0]['total_sec']
assert extremes['samples'] == 2 and 1.6e308 < extremes['median'] < 1.7e308
with tempfile.TemporaryDirectory() as tmp:
    journal = Path(tmp) / 'journal.jsonl'
    journal.write_text('\n'.join(map(json.dumps, records)), encoding='utf-8')
    assert subprocess.run([sys.executable,str(path),str(journal)],capture_output=True).returncode==0
    journal.write_text('{}\nBROKEN\n',encoding='utf-8')
    broken=subprocess.run([sys.executable,str(path),str(journal)],capture_output=True,text=True)
    assert broken.returncode==1 and 'line 2' in broken.stderr
print('✓ journal statistics, grouping, invalid/truncated input')
