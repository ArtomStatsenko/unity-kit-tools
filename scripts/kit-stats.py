#!/usr/bin/env python3
"""Summarize a kit-test runs.jsonl journal without executing Unity or changing state."""
import argparse
import collections
import json
import os
from pathlib import Path
import sys


def summarize(records):
    groups = {}
    metrics = ('total_sec', 'plan_sec', 'net_sec', 'unity_sec', 'cached', 'flaky')
    for record in records:
        key = tuple(record.get(name, default) for name, default in (
            ('scope', 'unknown'), ('platform', 'legacy'), ('tool_revision', 'legacy'), ('project', 'legacy')))
        if not all(isinstance(value, str) for value in key):
            raise ValueError('scope, platform, tool_revision and project must be strings')
        if key not in groups:
            groups[key] = (dict(scope=key[0], platform=key[1], tool_revision=key[2], project=key[3],
                                runs=0, failed=0, unknown_exit=0), collections.defaultdict(list))
        summary, samples = groups[key]
        summary['runs'] += 1
        code = record.get('code')
        if type(code) is not int:
            summary['unknown_exit'] += 1
        elif code != 0:
            summary['failed'] += 1
        for name in metrics:
            value = record.get(name)
            if type(value) in (int, float) and 0 <= value <= sys.float_info.max:
                samples[name].append(value)
    out = []
    for key in sorted(groups):
        summary, samples = groups[key]
        for name, values in samples.items():
            values.sort()
            n = len(values)
            left, right = values[(n - 1) // 2], values[n // 2]
            median = left if left == right else left + (right - left) / 2
            summary[name] = dict(samples=n, median=median, min=values[0], max=values[-1])
        out.append(summary)
    return out


def journal_records(journals):
    for journal in journals:
        with journal.open(encoding='utf-8') as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except ValueError as error:
                    raise ValueError(f'{journal.name} line {number}: invalid JSON') from error
                if not isinstance(record, dict):
                    raise ValueError(f'{journal.name} line {number}: expected an object')
                yield record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('journal', nargs='?', type=Path, help='journal file; default: all project journals beneath KIT_CACHE_DIR/kit-test')
    args = parser.parse_args(argv)
    try:
        root = Path(os.environ.get('KIT_CACHE_DIR', Path.home() / '.cache')) / 'kit-test'
        journals = [args.journal] if args.journal else sorted(root.glob('*/runs.jsonl'))
        if not journals:
            raise ValueError('no run journals found; supply a journal path or run kit-test first')
        summary = summarize(journal_records(journals))
    except (OSError, ValueError) as error:
        print(f'✗ {error}', file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
