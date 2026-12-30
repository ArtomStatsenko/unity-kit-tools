"""Shared grouped CLI help. Help never needs a project, editor, or writable state."""
from kit_progress import supports_live_output
import re
import sys
import json

def parts(value):
    found, current, groups, escaped = [], [], [], False
    for char in value:
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == '\\':
            current.append(char)
            escaped = True
            continue
        if char in '([{': groups.append(char)
        elif groups and groups[-1] == {')': '(', ']': '[', '}': '{'}.get(char):
            groups.pop()
        if char == ',' and not groups:
            if ''.join(current).strip(): found.append(''.join(current).strip())
            current = []
        else:
            current.append(char)
    if ''.join(current).strip(): found.append(''.join(current).strip())
    return found


HELP_FLAGS = {'-h', '--help', '--help-all'}

ROOTS = {
    'kit-test': '''kit-test — Run EditMode tests via .NET or Unity.

SELECT TESTS
  quick                    Quick check of changed types and their descendants
  kit-test                 Thorough check including transitive dependencies and assets
  affected                 Only changed test asm and direct dependents
  affected --transitive    Include indirect dependents as well
  --all                    All known EditMode tests (Integration excluded)
  NAME …                   Test / fixture name regexes, ORed
  -n, --namespace NS       Namespace and children; comma-separated
  -a, --assembly ASM       Restrict --net to named asm; can combine with NAME
  --base REF               Branch base (or KIT_BASE, then branch.<name>.kitBase)
  --failed                 Rerun recorded failures

CHOOSE EXECUTION
  --unity                  Unity only; no names, --failed or --net
  --net                    .NET only; no Unity fallback
  --no-cache               Bypass saved test verdicts
  --json                   Structured result for a test run
  --details                Show assembly routes in plans or diagnostics and grouped failures in runs
  --progress=jsonl         Stream live run events on stderr

EXCLUDE TESTS
  ignore [NAME …] [-r WHY]  Add literal names; no names prints the list and comments
  ignore --remove NAME …   Remove exact entries from the ignore file
  ignore NAME … --set-reason WHY  Update reasons for existing entries
  $GIT_COMMON_DIR/info/kit-test-ignore   Shared by all worktrees of this clone
    Company.Tests.InventoryTests.KnownFailure
    Company.Tests.LegacyTests
  # starts a whole-line comment. Remove an entry to restore the test.
  ! Only affected asm use Unity (or --net) and bypass verdicts and learning.

PREVIEW & CONTROL
  --plan [--details | --json]  Summarize test count and routing without running tests
  --report [NAME …] [--json]  Recorded failures, stacks and compile errors
  status [--json]          Inspect this checkout's current run
  kill [--json]            Stop this checkout's run
  --timeout SEC            Stop the run after SEC seconds

EXIT CODES
  0 success / skipped      1 usage      2 failure / missing test / compile error
  4 no match               5 timeout    143 stopped''',
    'kit-unity': '''kit-unity — Run Unity tests in disposable project mirrors.

SELECT TESTS
  [EditMode|PlayMode]       EditMode by default
  --all                    Whole platform (Integration excluded)
  NAME …                   Name regexes; commas separate names, not case arguments
  -n, --namespace NS       Namespace and children; ORed with names
  -a, --assembly ASM       Whole asm, or restrict positional names to it
  -c, --category CATEGORY  Category filter; ANDed with names
  --exact FULL_NAME        One literal test case; repeat for several cases
  --fixture CLR_NAME       Unique CLR fixture in EditMode, with name-search fallback
  --names FILE             Exact full test names, one per line
  --failed                 Recorded failures; cannot mix with a scope

PREVIEW & CONTROL
  --dry-run [--json]       Show Unity arguments without starting a run
  --json                   Structured result on stdout
  --timeout SEC            Stop after whole seconds (default: no timeout)
  --no-wait                Exit instead of waiting for a busy mirror
  --details                Show failure messages and compiler diagnostics
  --progress               Show the live phase in an interactive terminal
  -q, --quiet              Omit progress

INSPECT & MANAGE
  report [PLATFORM] [NAME …] [--json]  Recorded failures, messages and stacks
  log [PLATFORM] [--errors] [--json]   Last log path or compile errors
  status [--wait] [--json]    Pool runs; optionally await this checkout's run
  kill [--all] [--json]       Stop this checkout or the project's entire pool
  pool K [--max-editors N] [--json]  Create 2–8 mirrors and optionally set the pool's editor limit

PROJECT & ENVIRONMENT
  UT_SRC                   Project checkout (default: current Git root)
  UT_UNITY                 Editor executable (default: matching Unity Hub editor)
  UT_MIRROR                Pin one mirror and wait for it
  UT_RUN_DIR               Override logs/results directory
  UT_MAX_EDITORS           Override the pool's editor limit (default: 2)
  ! Mirrors are disposable; synchronization deletes stale mirror files.
  ! Direct kit-unity runs do not use these exclusions.

EXIT CODES
  0 passed      1 usage / busy / unsafe mirror      2 failures
  3 no run / unreadable results    4 no match    5 timeout    143 stopped''',
    'kit-asm': '''kit-asm — Check asm references, usings and Unity dependencies.

CHECK THIS BRANCH
  check    [--base REF]     Unneeded usings; unused or missing references
  fix      [--base REF]     Remove unneeded usings, then freed references
  compile  [--base REF]     Compile touched asm and their dependents
  normalize-refs  string|guid [--apply] [--base REF] [--json]
                           Normalize outgoing references in touched asmdefs

INSPECT THE PROJECT
  refs     [ASM …]          References an asm compiles without
  usings   [ASM …]          Unnecessary usings; --list prints path:line
  engine   [ASM …]          UnityEngine dependencies and blockers
  core     [ASM …]          Unity-free noEngineReferences trees
  reset                    Forget cached analysis results

OPTIONS
  --json                   Return a structured result for any command
  --progress=jsonl         Stream asm analysis and compilation progress on stderr
  --details                check/fix: show retained imports by file and references by asm
  --apply                  refs/usings: edit, compile, restore if verification fails
  --only VALUE,…           refs/usings/engine/core: narrow the analysis
  --list                   usings: one path:line per unnecessary using
  --base REF               Branch base (or KIT_BASE, then branch.<name>.kitBase)
  ASM                      Exact asm name or unique dotted suffix

BEFORE YOU RUN
  Run from the Unity project root; compiler flags come from an imported template.
  normalize-refs previews by default and needs no Unity/compiler; --apply writes.
  check, refs, usings and normalize-refs offer to apply a terminal preview. Enter declines.
  check exits 0 when you decline with n or Enter.
  compile stops on failed reference builds, missing response files or reference cycles.
  ! fix and --apply edit source files.
  check/fix compare Editor and Player DLLs before removing references in asm with #if.
  ! check/fix warn, without blocking, on asm they cannot compile.

EXIT CODES
  0 done    1 findings / skipped edits / usage    2 compile errors''',
    'kit-csproj': '''kit-csproj — Create and sync Unity .csproj files and update the root .sln.

SELECT Asm
  kit-csproj [--dry-run [--json]] [NAME …]
                           All asm, or exact names / unique dotted suffixes

WHAT CHANGES
  Adds missing .cs entries; removes deleted or moved entries.
  Ownership follows .asmdef / .asmref in Assets/ and embedded Packages/.
  Adds and removes local ProjectReference entries using .asmdef names or GUIDs.
  Creates missing projects and dependencies from a local Unity .csproj template.
  Adds both test runners to new Editor-only projects unless either is declared.
  Uses package projects listed in the solution and falls back to compiled DLLs.
  Registers selected projects in the existing root .sln, including build configurations.
  ! This command writes .csproj and .sln files. Review the preview.
  --dry-run previews changes without writing; --json requires --dry-run.

LIMITATIONS
  Creation requires matching .asmdef settings and csc.rsp in a local project.
  Missing or conflicting templates stop the command before any files are written.
  Package GUIDs need Library/PackageCache. Unity handles renames and removals.

EXIT CODES
  0 synchronized    1 skipped project / usage / missing or ambiguous asm / file error''',
    'kit-wait': '''kit-wait — Wait for compilation in the open Unity editor.

WORKFLOW
  kit-wait mark            Save Editor.log offset before editing
  kit-wait                 Wait from the saved mark, or from the current log end
  Only a Tundra verdict line signals completion. Quoted or embedded mentions are ignored.

OPTIONS
  --details                Show compiler errors and the failed build log path
  --focus                  Try to focus the editor before waiting
  --timeout SEC            Wait at most SEC seconds (default: 180; nonnegative)
  --from BYTE              Read from this byte offset instead of the saved mark
  --json                   Output the result as JSON

ENVIRONMENT
  UT_EDITOR_LOG            Override the OS-specific Editor.log path

EXIT CODES
  0 clean compile    1 failed / usage    5 no completed compile within timeout''',
    'kit-sub': '''kit-sub — Replace exact text, preserving BOM and line endings.

REPLACE TEXT
  kit-sub FILE OLD NEW [OLD NEW …]   Each OLD must match exactly once
  kit-sub --all FILE OLD NEW …       Replace every occurrence (at least one)
  --dry-run [--json]                 Preview without writing; --json requires --dry-run

TEXT ARGUMENTS
  @path                    Read OLD or NEW text from a UTF-8 file
  @@text                   Literal text beginning with @
  Pairs apply in order; each sees the previous pair's output.
  Multiline arguments follow the target file's line endings.

BEFORE YOU RUN
  ! Writes FILE only after all replacements validate.
  A missing or ambiguous match leaves FILE untouched.
  Help flags are recognized before FILE; OLD/NEW may literally contain -h.

EXIT CODES
  0 replaced    1 usage / invalid match / file error''',
}

TOPICS = {
    'kit-asm': {
        'check': ('[--base REF] [--details] [--json]', 'Report unnecessary usings and unused/missing references.',
                  '--base REF  Comparison base (or KIT_BASE).\nIn a terminal, press y to apply fixes or n or Enter to decline. Other keys repeat the prompt.\n'
                  'Exit 0 when clean, fixed, or explicitly declined in a terminal.\n'
                  'Exit 1 for non-interactive findings, closed input during confirmation, or usage errors.'),
        'fix': ('[--base REF] [--details] [--json]', 'Remove unnecessary usings, then references freed by those removals.',
                '--base REF  Comparison base (or KIT_BASE).\n! Edits source files; verification failures restore affected edits.\nReferences in asm with #if require byte-identical Editor and Player builds.\nUncompilable asm are warned about.\nExit 0 completed; 1 skipped / unverified / unapplied edits or usage.'),
        'compile': ('[--base REF] [--json]', 'Compile branch-touched asm and their dependents.',
                    '--base REF  Comparison base (or KIT_BASE).\n'
                    'A failed reference build stops compilation before dependents can use a stale template DLL.\n'
                    'Requires an imported compiler template. Unchanged reference builds are cached.\n'
                    '--json includes structured diagnostics per assembly and build stage.\n'
                    'Exit 0 compiled or empty scope; 1 missing response file / reference cycle / usage; 2 compile errors.'),
        'normalize-refs': ('string|guid [--base REF] [--apply] [--json]',
                           'Normalize outgoing references in branch-touched asmdefs.',
                           'string      Asm names, e.g. Company.Runtime.\nguid        GUID:<value> from the referenced asmdef.meta.\n--base REF  Comparison base (or KIT_BASE); includes uncommitted/untracked changes.\n--apply     Write immediately. An interactive preview offers confirmation [y/N].\nSelects owners of changed .cs, .asmdef/.meta and .asmref/.meta files, even without scripts.\nOnly asmdef references change; asmref files, DLL references and package caches stay intact.\nUnresolved/ambiguous references or missing target GUIDs fail before any write.\nPreserves ordering, formatting, BOM and line endings. No Unity/compiler needed.\nExit 0 previewed/normalized/already normalized; 1 usage, resolution or file error.'),
        'refs': ('[--apply] [--only ASM,…] [ASM …] [--json]', 'Find references an asm compiles without.',
                 '--apply       Edit and compile; restore edits if verification fails.\n--only ASM,…  Narrow to these references.\nASM           Exact asm names or unique dotted suffixes.\nA terminal preview offers confirmation [y/N]. Exit 0 completed; 1 skipped / unverified / unapplied edits or usage.'),
        'usings': ('[--apply] [--only NS,…] [--list] [ASM …] [--json]', 'Find unnecessary using directives.',
                   '--apply      Edit and compile; restore edits if verification fails.\n--only NS,…  Narrow to these namespaces.\n--list       Print one path:line per unnecessary using.\nASM          Exact asm names or unique dotted suffixes.\nNeeds a .NET SDK. A terminal preview offers confirmation [y/N] except with --list.\nExit 0 completed; 1 skipped / unverified / unapplied edits or usage.'),
        'engine': ('[--only TYPE,…] [ASM …] [--json]', 'Find code that compiles without UnityEngine and what blocks the rest.',
                   '--only TYPE,…  Narrow to engine types.\nASM            Exact asm names or unique dotted suffixes.\nRead-only. Requires an imported compiler template. Exit 0 done; 1 missing response file / usage.'),
        'core': ('[--only ASM,…] [ASM …] [--json]', 'Inspect Unity-free noEngineReferences dependency trees.',
                 '--only ASM,…  Narrow to blockers.\nASM           Exact asm names or unique dotted suffixes.\nRead-only; no Unity compiler setup needed. Exit 0 clean; 1 blockers / usage.\nWith --only, blockers are informational and do not fail the check.'),
        'reset': ('[--json]', 'Forget cached asm analysis results.',
                  '! Removes Library/kit-asm.json if present. Does not reset imports or reference builds.\nExit 0 done; 1 usage.'),
    },
    'kit-unity': {
        'report': ('[EditMode|PlayMode] [NAME …] [--json]', 'Show recorded failures, messages and stacks.',
                   'Defaults to the most recent recorded platform. NAME filters test names.\n--json outputs structured results. Reads saved XML; does not start Unity.\nExit 0 no matches; 1 missing/invalid report; 2 matching failures.'),
        'log': ('[EditMode|PlayMode] [--errors] [--json]', 'Print the last log path, or its compile errors.',
                '--errors  Print compiler diagnostics instead of the path.\n--json    Output the log path or diagnostics as JSON.\nDefaults to the most recent recorded platform; does not start Unity.\nExit 0 success; 1 usage / missing log; 2 compile errors.'),
        'status': ('[--wait] [--json]', 'Inspect runs in the project mirror pool.',
                   '--wait  Wait for this checkout\'s run and return its summary/exit code.\n--json  Output the snapshot or final wait result as JSON.\nDoes not start Unity. Without --wait: exit 0 idle, 1 active, 2 stuck lock or apparently hung run.'),
        'kill': ('[--all] [--json]', 'Stop recorded runs owned by this checkout.',
                 '--all  Stop recorded runs throughout this project\'s pool.\n! Sends stop requests to owned runs; does not launch a test run.\nExit 0 done; 1 usage / ownership failure.'),
        'pool': ('K [--max-editors N] [--json]', 'Create 2–8 disposable mirrors from an initialized primary mirror.',
                 'K  Requested pool size, from 2 through 8.\n--max-editors N  Save a local limit from 1 to K for kit-test and kit-unity. UT_MAX_EDITORS overrides it.\nExample: kit-unity pool 3 --max-editors 3\n! Copies project/import data and needs disk space.\nExit 0 done; 1 usage / busy / unsafe mirror.'),
        '--fixture': ('CLR_NAME [EditMode] [-c CATEGORY]', 'Run one fixture by its simple or qualified CLR type name.',
                      'Use a simple or fully qualified CLR type name. A compatible Unity Test Framework narrows discovery.\n'
                      'Unresolved or ambiguous types use the ordinary name search.'),
        '--failed': ('', 'Rerun this checkout\'s recorded failures on their recorded platform.',
                     'Cannot mix with a platform, names, namespaces, asm, categories or --names.\nDirect kit-unity does not read .kit-test-ignore.\nExit codes are the same as a normal kit-unity test run.'),
    },
    'kit-test': {
        'quick': ('[--base REF] [--plan] [--no-cache] [--net] [--json]',
                  'Quick check of changed fixtures and fixtures using changed types or their descendants.',
                  'Uses the .NET SDK to resolve direct references and inheritance. Asset changes do not widen selection.\n'
                  'If analysis is unavailable, whole dependent asm are selected instead.\n'
                  'Indirect calls, DI and reflection may be missed. Run kit-test for a thorough branch check.\n'
                  '--plan --json lists selected fixtures in scope.fixtures before exclusions.\n'
                  'Cannot combine with --unity, --all, --failed, --report, names or namespaces.'),
        'affected': ('[--transitive] [--base REF] [--plan] [--no-cache] [--net | --unity] [--json]',
                     'Run EditMode tests in changed asm and their direct dependents.',
                     'Uses the same Git base and changed asm detection as kit-asm check. Asset changes do not widen selection.\n'
                     'Base priority is --base REF, then KIT_BASE, then branch.<name>.kitBase in Git config.\n'
                     '--transitive also selects test asm that depend on a changed asm indirectly.\n'
                     '--plan previews the selection and routing. --no-cache bypasses saved test verdicts.\n'
                     'Cannot combine with --all, --failed, --report, names or namespaces.'),
        'ignore': ('[NAME …] [-r TEXT | --remove | --set-reason TEXT] [--json]',
                   'Add/remove ignore entries, change reasons, or show the file.',
                   '-r, --reason TEXT  Add new names with one shared comment; duplicates keep old comments.\n--remove           Remove exact file entries, not names matched by broader rules.\n--set-reason TEXT  Change reasons; every named entry must already exist.\nNAME               Literal full test, method, fixture or namespace name.\nExamples: kit-test ignore N.Foo.Bad -r "issue #123"\n          kit-test ignore --remove N.Foo.Bad N.Bar.Bad\n          kit-test ignore N.Foo.Bad --set-reason "new issue"\nNo names: print .kit-test-ignore and comments. Several names share one reason.\nChanging part of a group keeps its other names under the old reason.\nComments directly before names belong to that group; empty groups lose their comments.\nStandalone notes (separated by a blank line) stay. --set-reason never adds missing entries.\nRemoving a method entry does not override a remaining fixture/namespace exclusion.\nRun from the Unity project root. All worktrees share $GIT_COMMON_DIR/info/kit-test-ignore. Outside Git, use .kit-test-ignore in the project root. No compiler, test run or run-board change.\nExit 0 shown/updated/already absent; 1 usage, missing reason target or file error.'),
        'status': ('[--json]', 'Inspect this checkout\'s current kit-test run.',
                   '--json  Output a snapshot as JSON. Does not start tests. Exit 0 idle; 1 active.'),
        'kill': ('[--json]', 'Stop this checkout\'s current kit-test run.',
                 'Uses the recorded process identity.\nThe stopped run exits 143; this command exits 0 when stopped or already idle.'),
        '--report': ('[NAME …] [--json]', 'Show recorded failures with messages/stacks and compile errors.',
                     'NAME filters the saved report. --json outputs structured results. No tests run.\nReads previous results without applying new exclusions.'),
        '--failed': ('[--net] [--plan]', 'Rerun recorded test/fixture failures in this checkout.',
                     '--net   .NET only, without Unity fallback.\n--plan  Preview routing; run nothing.\nThe project ignore list applies. Cannot combine with --unity.\nExit 4 when no recorded tests remain; non-test failures can still fail the run.'),
        '--code-only': ('[options]', 'Alias for kit-test affected --transitive.', 'See kit-test affected --help.'),
        '--plan': ('[--code-only | --all | NAME … | -n NS | --failed] [--net | --unity] [--details | --json]',
                   'Summarize the selected test count, cache, .NET and Unity routing on one line.',
                   'The estimate includes cached cases and omits ignored tests. JSON reports counts.estimated_tests or null if unknown.\n'
                   'Use kit-test quick --plan for a quick check or kit-test affected --plan for changed asm and direct dependents.\nRequires an existing compiler/template setup. Runs no tests and keeps previous results.\n--details shows assembly names and routes. --json outputs the full plan as JSON.\n--unity does not combine with named selection, --failed or --net.\nOnly asm with excluded tests bypass result caching and routing learning.'),
        '--unity': ('[--all] [--base REF] [--no-cache]', 'Run selected branch/full-scope asm in Unity only.',
                    'Cannot combine with names, --failed or --net. Cached verdicts can answer a run.\n--no-cache bypasses verdict reuse. Test exclusions still apply.'),
        '--net': ('[--all | [--assembly ASM] [NAME … | -n NS] | --failed]', 'Run selected asm on .NET only.',
                  '--assembly restricts selection to the named asm and accepts a positional test filter.\n'
                  'No Unity fallback and no result-verdict reuse. The project ignore list applies.\n[UnityTest] cases are listed in the Unity tail.\nAssemblies unavailable to the .NET compiler fail rather than silently passing.'),
    },
    'kit-wait': {
        'mark': ('', 'Save the current Editor.log byte offset before editing.',
                 'Writes a temporary mark; kit-wait consumes it on the next wait.\n--json outputs the result as JSON.\nUT_EDITOR_LOG overrides the log path. A missing log marks byte 0.\nDoes not wait or start compilation. Exit 0 marked; 1 error.'),
    },
}


def requested(argv):
    return argv == ['--capabilities'] or bool(HELP_FLAGS.intersection(argv))


def capabilities(tool):
    sections = {}
    section = None
    for line in ROOTS[tool].splitlines()[2:]:
        if re.fullmatch(r'[A-Z][A-Z &]+', line):
            section = line.lower().replace(' ', '_').replace('&', 'and')
            sections[section] = []
        elif section and line.strip():
            sections[section].append(line.strip())
    prerequisites = {
        'kit-test': 'Unity project checkout; test planning requires an existing compiler/template setup.',
        'kit-unity': 'Unity project checkout and matching editor for runs; mirrors require disk space.',
        'kit-asm': 'Unity project checkout; compiler-based commands require an imported compiler template.',
        'kit-csproj': 'Unity project checkout with existing root .csproj files.',
        'kit-wait': 'A Unity Editor.log; an open editor is needed for a new compile.',
        'kit-sub': 'A readable UTF-8 file for previews and write access for replacements; no project required.',
    }
    topics = {name: {'usage': f'{tool} {name} {usage}'.rstrip(), 'description': purpose,
                     'notes': notes.splitlines()}
              for name, (usage, purpose, notes) in TOPICS.get(tool, {}).items()}
    usage = {
        'kit-test': 'kit-test [quick | affected | --all | NAME ... | -n NS | --failed] [options] | status | kill | ignore [options]',
        'kit-unity': 'kit-unity [EditMode|PlayMode] [NAME ...] [options] | report | log | status | kill | pool K',
        'kit-asm': 'kit-asm COMMAND [options] [ASM ...]',
        'kit-csproj': 'kit-csproj [--dry-run [--json]] [NAME ...]',
        'kit-wait': 'kit-wait [mark] [--focus] [--timeout SEC] [--from BYTE]',
        'kit-sub': 'kit-sub [--all] [--dry-run [--json]] FILE OLD NEW [OLD NEW ...]',
    }
    machine_output = {
        'kit-test': ['[scope] --json', '--plan [scope] --json', '--report [NAME ...] --json', 'status --json', 'ignore [options] --json', 'kill --json'],
        'kit-unity': ['report [EditMode|PlayMode] [NAME ...] --json',
                      'log [EditMode|PlayMode] [--errors] --json', 'status [--wait] --json',
                      'kill [--all] --json', 'pool K [--max-editors N] --json', '[scope] --dry-run --json',
                      '[EditMode|PlayMode] [NAME ... | --exact FULL_NAME | --fixture CLR_NAME | --names FILE | --all] --json', '--failed --json'],
        'kit-asm': [f'{name} {usage}'.replace('[--json]', '--json')
                    for name, (usage, _, _) in TOPICS['kit-asm'].items()],
        'kit-wait': ['[mark] [--focus] [--timeout SEC] [--from BYTE] --json'],
        'kit-csproj': ['--dry-run --json [NAME ...]'],
        'kit-sub': ['--dry-run --json FILE OLD NEW [OLD NEW ...]'],
    }
    return {'schema_version': 1, 'tool': tool, 'action': 'capabilities', 'exit_code': 0, 'description': ROOTS[tool].splitlines()[0],
            'usage': usage[tool], 'sections': sections, 'actions': topics,
            'machine_output': machine_output.get(tool, []),
            'prerequisites': prerequisites[tool],
            'discovery': {'usage': f'{tool} --capabilities', 'exit_code': 0,
                          'side_effects': 'none', 'requires_project': False}}


def render(tool, argv=(), details='', color=None):
    words = [arg for arg in argv if arg not in HELP_FLAGS and arg != 'help']
    if tool == 'kit-unity' and words and words[0].lower() in ('editmode', 'playmode'):
        words = words[1:]
    topic = words[0] if words and words[0] in TOPICS.get(tool, {}) else None
    if '--help-all' in argv:
        text = ROOTS[tool] + '\n\nDETAILS\n' + details.strip()
    elif topic:
        usage, purpose, notes = TOPICS[tool][topic]
        text = f'{tool} {topic} — {purpose}\n\nUSAGE\n  {tool} {topic} {usage}'.rstrip()
        text += '\n\nOPTIONS & NOTES\n' + '\n'.join('  ' + line for line in notes.splitlines())
    else:
        text = ROOTS[tool]
    text += f'\n\nHELP\n  -h, --help    Help here; add after a command for its specific help\n  --help-all    Full reference\n  --capabilities  Machine-readable discovery (standalone)\n  More: docs/tools.md · docs/limitations.md'
    if color is None:
        color = supports_live_output(sys.stdout)
    if color:
        text = re.sub(r'^([A-Z][A-Z &]+)$', '\033[36m\033[1m\\1\033[0m', text, flags=re.M)
        text = re.sub(r'^(  )([^!\s].*?)(?= {2,})', '\\1\033[36m\033[1m\\2\033[0m', text, flags=re.M)
        text = re.sub(r'^(  !.*)$', '\033[33m\\1\033[0m', text, flags=re.M)
    return text


def show(tool, argv, details):
    if argv == ['--capabilities']:
        print(json.dumps(capabilities(tool), ensure_ascii=False))
        return True
    if not requested(argv) and not (tool == 'kit-asm' and argv[:1] == ['help']):
        return False
    print(render(tool, argv, details))
    return True
