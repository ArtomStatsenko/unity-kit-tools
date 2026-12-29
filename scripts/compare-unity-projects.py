#!/usr/bin/env python3
"""Recreate local assembly projects one at a time against a fresh Unity/Rider mirror export."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import xml.etree.ElementTree as ET

BIN = Path(__file__).resolve().parents[1] / 'bin'
unity = SimpleNamespace(**runpy.run_path(str(BIN / 'kit-unity')))
kit = SimpleNamespace(**runpy.run_path(str(BIN / 'kit-csproj')))


def export(run, log):
    editor = run.project_editor()
    run.acquire_source()
    run.acquire()
    mirror = run.mirror
    print(f'{editor} · {mirror}', flush=True)
    unity.sync_current_mirror(run.src, mirror, lambda *_: None)
    solution = mirror / (mirror.name + '.sln')
    # A successful batch process alone cannot prove that Rider exported a solution.
    backup = solution.with_suffix('.sln.' + run.token)
    if solution.exists():
        solution.rename(backup)
    try:
        args = ['-batchmode', '-quit', '-nographics', '-projectPath', mirror, '-logFile', log,
                '-executeMethod', 'Packages.Rider.Editor.RiderScriptEditor.SyncSolution']
        run.start_editor(editor, args, os.environ)
        if run.child.wait(timeout=900) or not solution.is_file():
            raise ValueError(f'Unity did not export a fresh solution. See {log}')
    finally:
        if backup.exists():
            if solution.is_file():
                backup.unlink()
            else:
                backup.rename(solution)
    return solution


def project_items(path, mirror):
    root = ET.parse(path).getroot()
    for item in root.iter():
        item.tag = item.tag.split('}')[-1]
        if item.tag == 'HintPath' and item.text:
            item.text = os.path.normpath(mirror / item.text.replace('\\', '/'))

    def node(item):
        return item.tag, tuple(sorted(item.attrib.items())), (item.text or '').strip(), tuple(map(node, item))

    result = Counter({((root.tag, tuple(sorted(root.attrib.items()))), ()): 1})
    for group in root:
        if group.tag in ('ItemGroup', 'PropertyGroup'):
            for child in group:
                result[node(child), tuple(sorted(group.attrib.items()))] += 1
        else:
            result[node(group), ()] += 1
    return result


def differences(expected, actual):
    missing = list((expected - actual).elements())
    extra = list((actual - expected).elements())
    if extra or any(item[0] != 'None' for item, _ in missing):
        raise ValueError(f'Unity only: {missing[:2]} · kit only: {extra[:2]}')
    return sorted(dict(item[1])['Include'] for item, _ in missing)


def check_solution(root, solution, names):
    # Remove the local project blocks and mappings, then let kit rebuild them.
    text = solution.read_text(encoding='utf-8-sig')
    guids = {name: kit.unity_guid(root, name) for name in names}
    ids = set(guids.values())
    block = re.compile(r'^Project\(.*?^EndProject\n', re.M | re.S)
    stripped = block.sub(lambda m: '' if m[0].splitlines()[0].split('"')[-2] in ids else m[0], text)
    stripped = ''.join(line for line in stripped.splitlines(True) if line.strip().split('.')[0] not in ids)
    path = root / solution.name
    path.write_bytes(stripped.encode())
    change, added, paths = kit.solution_changes(root, names, guids)
    if not change or set(added) != names:
        raise ValueError('kit did not register every local project')
    rebuilt = change[2].decode()
    if Counter(block.findall(text)) != Counter(block.findall(rebuilt)) or Counter(text.splitlines()) != Counter(rebuilt.splitlines()):
        raise ValueError('solution project blocks or configurations differ')
    return paths


def compare(solution):
    mirror = solution.parent
    owned, refs, definitions = kit.project_inputs(mirror)
    names = set(owned)
    if not names:
        raise ValueError('no local assemblies to compare')
    templates = {n: kit.template_settings(mirror, path, d) for n, (path, d, _) in definitions.items()}
    with tempfile.TemporaryDirectory(prefix='kit-csproj-') as folder:
        root = Path(folder) / mirror.name
        root.mkdir()
        for sub in ('Assets', 'Packages', 'Library'):
            if (mirror / sub).is_dir():
                (root / sub).symlink_to(mirror / sub, target_is_directory=True)
        external = check_solution(root, solution, names)
        projects = list(mirror.glob('*.csproj'))
        stale = [p for p in projects if p.stem not in names and p.name.casefold() not in external]
        for p in projects:
            if p not in stale:
                shutil.copyfile(p, root / p.name)
        previous = None
        for label, extras in [('solution', []), ('with leftover projects', stale)]:
            for p in extras:
                shutil.copyfile(p, root / p.name)
            result = {}
            for index, name in enumerate(sorted(names), 1):
                unity.check_stop()
                file = name + '.csproj'
                (root / file).unlink()
                guid = kit.unity_guid(root, name)
                try:
                    seed = kit.new_project(root, name, guid, definitions,
                                           {k: v for k, v in templates.items() if k != name}, external)
                    update = kit.sync(root, name, owned[name], refs, False, {name: guid}, seed)
                    if update['skipped']:
                        raise ValueError(update['skipped'])
                    missing = differences(project_items(mirror / file, mirror), project_items(root / file, mirror))
                    if missing:
                        result[name] = missing
                except SystemExit as exc:
                    if not str(exc).startswith(('✗ no compatible template ', '✗ ambiguous templates ', '✗ missing package assembly ')):
                        raise
                    result[name] = str(exc)
                except ValueError as exc:
                    raise ValueError(f'{label} · {name} · {exc}') from exc
                shutil.copyfile(mirror / file, root / file)
                if index % 100 == 0:
                    print(f'{label} · {index}/{len(names)}', flush=True)
            refused = sum(isinstance(value, str) for value in result.values())
            print(f'{label} · {len(extras)} extra · {len(names)-len(result)} match · '
                  f'{len(result)-refused} None only · {refused} refused', flush=True)
            if refused == len(names):
                raise ValueError('no projects could be generated')
            if previous is not None and previous != result:
                raise ValueError('leftover projects changed the result')
            previous = result
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Unity checkout with the Rider package')
    parser.add_argument('--baseline', type=Path, help='reviewed local JSON of allowed refusals and missing None items')
    args = parser.parse_args()
    allowed = json.loads(args.baseline.read_text(encoding='utf-8')) if args.baseline else {}
    os.environ['UT_SRC'] = str(args.source.resolve(strict=True))
    run = unity.Run(unity.Options(['status']))
    log = run.run_dir / f'projects-{run.token}.log'
    try:
        issues = compare(export(run, log))
    finally:
        run.close()
    report = log.with_suffix('.json')
    report.write_text(json.dumps(issues, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(f'Local report · {report}')
    new = [name for name, issue in issues.items() if allowed.get(name) != issue]
    if new:
        raise ValueError('unapproved differences: ' + ', '.join(new))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired, unity.StopRequested) as error:
        sys.exit(f'✗ {error}')
