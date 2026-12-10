#!/usr/bin/env python3
"""Record C# edits for formatting once the agent turn ends."""
import os
import ntpath
from pathlib import Path
import shlex
from _common import payload, queue


def shell_files(command, windows=False):
    # shortcut: only direct kit-sub invocations are recognized; scripted edits need manual formatting.
    try:
        lexer = shlex.shlex(command, posix=not windows, punctuation_chars=';&|()')
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        return []
    if windows:
        words = [word[1:-1] if len(word) >= 2 and word[0] == word[-1] and word[0] in "\"'" else word for word in words]
    files = []
    for index, word in enumerate(words):
        executable = ntpath.basename(word) if windows else Path(word).name
        if executable not in ('kit-sub', 'kit-sub.exe', 'kit-sub.cmd', 'kit-sub.bat') or (index and words[index - 1] not in (';', '&&', '||', '|', '(', '&')):
            continue
        args = words[index + 1:]
        flags = []
        while args and args[0] in ('--all', '--dry-run', '--json'):
            flags.append(args.pop(0))
        if args and '--dry-run' not in flags:
            files.append(args[0])
    return files


def main():
    data = payload()
    info = data.get('tool_input', {})
    if data.get('tool_name') not in ('Bash', 'Shell', 'PowerShell'):
        files = [info.get('file_path', '')]
    else:
        files = shell_files(info.get('command', ''), windows=os.name == 'nt')
    paths = []
    for file in files:
        if not isinstance(file, str) or not file.endswith('.cs'):
            continue
        path = Path(file).expanduser()
        if not path.is_absolute():
            path = Path(data.get('cwd') or os.getcwd()) / path
        paths.append(str(path))
    if paths:
        with queue(data) as db:
            db.executemany('INSERT INTO edits(path, version) VALUES (?, 1) ON CONFLICT(path) DO UPDATE SET version=version+1', [(path,) for path in paths])


if __name__ == '__main__':
    main()
