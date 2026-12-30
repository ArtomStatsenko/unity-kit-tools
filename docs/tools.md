# Tool reference

Run project commands from the Unity project's root. Use `-h` / `--help` for grouped help and `--help-all` for the complete reference. [Limitations](limitations.md) explains what each execution mode can prove; [metrics](metrics.md) explains timing and cached-result statistics.

For JSON discovery, runs, status, failure reports and edit previews, see the [agent workflow](agents.md).

Terminal runs show a status symbol, the operation, and its outcome. Test and compilation runs end with a verdict and total elapsed time. Use `--details` with `kit-test`, `kit-asm check`, `kit-unity` runs, or `kit-wait` for diagnostics. Set `NO_COLOR` for plain terminal output.

## Updates

| Command | Behavior |
| --- | --- |
| `kit --version` | Print the local version without network access. |
| `kit update --check` | Query the latest stable GitHub release immediately, even with automatic checks disabled. |
| `kit update` or **U** in the main menu | Check now, show the release notes and ask before installing. Enter declines. |

The menu and interactive commands share a 24-hour cache under `KIT_CACHE_DIR` (default `~/.cache`). A background request can finish after the command exits. The next invocation picks up its result. Notices appear in the menu or on stderr at command exit. Offline checks are silent and retry after an hour. No project data is sent.

Automatic checks and notices are disabled for redirected streams, CI, recognized agent sessions, help, discovery, JSON, JSONL and list output. Set `KIT_NO_UPDATE_CHECK=1` for other automation. Explicit checks return 0 when successful, including when an update is available or no release has been published. A failed check or installation returns 1.

The updater uses the running Python's pip to install the release archive. Editable installs and commands run directly from the source tree use `git pull --ff-only` from the release tag in the tools checkout. This requires a clean `main` branch and the official GitHub origin. Settings, mirrors and test caches stay in place.

## Help and colors

All six commands accept `-h`, `--help`, and `--help-all`. Help is available without a Unity project or editor and exits 0 before command execution; it does not edit files, acquire mirrors, run tests, or change the run board.

```text
kit-asm compile -h
kit-asm refs --help
kit-unity pool -h
kit-unity log --help
kit-test --failed -h
kit-test status --help
kit-wait mark -h
kit-csproj AssemblyName -h
kit-sub --all -h
```

`kit-asm` has focused help for all nine subcommands; `kit-unity` for `report`, `log`, `status`, `kill`, `pool`, and `--failed`; `kit-test` for `ignore`, `status`, `kill`, `--report`, `--failed`, `--plan`, `--unity`, and `--net`; `kit-wait` for `mark`. Commands without a dedicated topic show the root help. `kit-asm help compile` is also supported. `--help-all` always prints the full tool reference, even after a subcommand.

Cyan headings/commands and yellow caution lines are used only when stdout is a terminal. Set `NO_COLOR` (any value, including empty) or `TERM=dumb` to disable color. Redirected and piped help is plain text. Color never carries meaning on its own.

For `kit-sub`, put help flags before `FILE`; after `FILE`, `-h` and `--help` can be literal OLD/NEW replacement text. Other commands accept help flags after selection or subcommand arguments. Existing command names and execution options are unchanged.

## `kit-test`

Runs EditMode tests with learned routing between the .NET host and Unity. The default scope is the test assemblies affected by the branch's changed code/assets; `--base REF` selects the comparison base explicitly.

Set a persistent base for the current branch using local Git config. The branch commands in `kit-test` and `kit-asm` look for `--base REF` first, then `KIT_BASE`, then the configured branch base, then the usual default-branch candidates.

```sh
git config --local "branch.$(git branch --show-current).kitBase" origin/parent-branch
```

Use `kit-test --details` for per-assembly diagnostics, Unity log paths and the complete list of failed tests. The terminal shows live progress and a measured result for each completed stage. Each Unity run keeps its child output in `Library/kit-test/unity-<wave>/kit-unity.log`. The final `Total` line reports elapsed time across concurrent runners.

```text
kit-test --plan
kit-test
kit-test affected --base origin/develop
kit-test quick --plan --json
kit-test affected --transitive
kit-test --all
kit-test ExampleTests
kit-test -n Company.Product.Tests
kit-test --failed
kit-test --report
kit-test --unity --all --no-cache
```

Names are regular expressions against full test names. Names and `-n` namespaces narrow the selection. Every supplied name must match something; one typo among valid names is not a successful selection.

| Option or command | Behavior |
| --- | --- |
| `--plan` | Show progress as the plan is calculated in a terminal, then summarize the estimated test count, cached assemblies and .NET/Unity routing. Redirected output contains the summary line. Add `--details` to see assembly names and routes. |
| `affected` | Run changed EditMode test assemblies and those with a direct reference to a changed assembly. Uses the same Git diff as `kit-asm check`. Compilation still builds the dependencies needed by those tests. |
| `quick` | Select changed fixtures and fixtures referencing changed types, including derived types, implementations and inherited tests. Use `--plan --json` to inspect `scope.fixtures` before exclusions. Incompatible with `--unity`, `--direct` and `--transitive`. |
| `affected --transitive` | Also select test assemblies that depend on a changed assembly indirectly. |
| `--all` | Full known EditMode scope rather than the branch scope. |
| `--failed` | Rerun outstanding failures from the last run, using normal routing. |
| `--report [name …]` | Show recorded failures, stacks, and compile errors without running. |
| `--unity` | Run uncached selected assemblies whole in Unity; no .NET route. Does not combine with names, `--failed`, or `--net`. |
| `--net` | .NET only, without verdict-cache reuse or Unity fallback. |
| `--no-cache` | Execute every selected test assembly rather than reuse verdicts. Keeps learned routing and build/import caches. |
| `--timeout SEC` | Stop the run and its owned processes after the deadline. |
| `status` / `kill` | Inspect or stop this checkout's run. |

`kit-test quick --plan`, `kit-test affected --plan` and `kit-test --plan` show an approximate total after applying test exclusions, including cached cases. The estimate uses the local test catalog and saved Unity results. Without discovery data, a test method can stand in for several parameterized cases. New or changed tests may affect the actual total. With `--json`, `counts.estimated_tests` is a number or `null` when no estimate is available.

For a quick check, `kit-test quick` uses the .NET SDK's Roslyn libraries and the Editor's compiler settings to resolve current project sources. It checks whole fixtures, including setup and base classes. Static references can miss indirect calls through helpers, dependency injection, reflection and serialized data. Run `kit-test` for broader branch coverage. If analysis is unavailable, code was deleted or assembly definitions changed, the plan reports a fallback to whole dependent assemblies.

A fixture goes to .NET after compatible Unity/.NET listing and two clean .NET runs have established it. A new passing method in such a fixture can be provisional until the next `--all` or `--unity` confirmation. Failures or fixtures without the qualifying streak go to Unity in a normal run.

Fixtures with `[UnityTest]` run in Unity, including fixtures previously learned as .NET-compatible. With `--net`, the host lists `[UnityTest]` cases in the Unity tail.

### Persistent test exclusions

All worktrees of a clone share `$GIT_COMMON_DIR/info/kit-test-ignore`. Run `git rev-parse --path-format=absolute --git-common-dir` to locate the common directory. The list stays local to that clone. Outside Git, the file is `.kit-test-ignore` in the Unity project root.

When upgrading, move the old project-root `.kit-test-ignore` into the common directory as `info/kit-test-ignore`. If several lists exist, merge their entries and comments first. Git worktrees only read the shared file.

From the Unity project root, add exclusions from the terminal:

```text
kit-test ignore Company.Tests.InventoryTests.KnownFailure --reason "issue #123: flaky on CI"
kit-test ignore Company.Tests.A.Fails Company.Tests.B.Fails -r "blocked by issue #456"
kit-test ignore Company.Tests.LegacyTests -r "legacy fixture under migration"
kit-test ignore --remove Company.Tests.A.Fails Company.Tests.B.Fails
kit-test ignore Company.Tests.LegacyTests --set-reason "tracked in issue #789"
kit-test ignore
kit-test ignore -h
```

`ignore NAME …` appends one or more literal full names to the ignore file, creating it when needed. `-r` / `--reason` is optional and writes a whole-line comment immediately above the new entries; one call gives that group a common reason. Make separate calls to give individual tests different reasons. Names already present are not duplicated or moved, and their existing comments are kept; a new reason does not replace an existing reason. `kit-test ignore` with no names prints the file and comments without creating it. These commands require the Unity project root, but no compiler template or running editor, and do not start tests or change the run board.

`ignore --remove NAME …` deletes exact entries (all duplicate lines for those names), leaving the file in place. Missing removal targets are harmless; existing targets in the same call are removed. It does not carve exceptions out of a remaining fixture or namespace rule: remove that broader entry if it still covers the test.

`ignore NAME … --set-reason TEXT` changes the reason for the selected existing entries and groups them under the new comment at the end of the file. If any target is absent, the entire command fails without changing the file. Updating part of a group leaves its other names under their old reason; no new ignore entries are added. `--reason`, `--set-reason`, and `--remove` are mutually exclusive; the latter two require at least one name.

A group is a run of names with the comment block immediately before it. Blank lines and a comment after a name start a new group. Removing/moving all names from a group removes its attached comments; standalone notes separated from names by a blank line stay. Keep general file notes separated this way. Untouched text, BOM, line endings, symlinks and existing file permissions are preserved. CLI edits share a stable lock and atomically replace the file only after writing the complete result; avoid manual edits during a CLI change. Reasons must be nonempty single-line text; names reject whitespace around them, leading `#`, semicolons and control characters. Quote parameterized names so the shell preserves their parentheses, spaces and commas. Names are stored literally and are not checked against current test discovery.

You can also edit the file directly. A group with a shared reason looks like this:

```text
# blocked by issue #456
Company.Tests.A.Fails
Company.Tests.B.Fails
```

For example:

```text
# Full names; each line excludes that test, fixture or namespace and its children.
Company.Tests.InventoryTests.KnownFailure
Company.Tests.ParameterTests.Case(1,2)
Company.Tests.LegacyTests
```

Commit the file to share the exclusions with the team. Names are literal and case-sensitive (regex and glob patterns are not supported), with a `.` or `(` boundary: `LegacyTests` does not match `LegacyTestsOther`. Use the exact full name printed by the runner for a parameterized case. Blank lines and whole-line `#` comments are ignored; UTF-8 with or without a BOM is accepted. Semicolons and control characters are rejected. Remove an exact entry with `kit-test ignore --remove FULL_NAME` or edit its line directly to restore those tests, provided no other ignore entry still covers them. A missing or comment-only file keeps the usual behavior.

An active list applies after scope selection, including `--failed`, `--unity`, and `--net`; it never expands the requested scope. Use `--plan --details` to see which assemblies have exclusions. Those assemblies run in Unity, or on .NET with `--net`, without reusing or updating result verdicts or learning from partial fixtures. Other assemblies retain normal routing, learning and result caching. Compilation and Unity import caches remain available. `--plan` runs nothing; if exclusions leave no matching tests, an actual run exits 4. A direct `kit-unity` invocation does not read this file. `--report` reads the recorded results without applying a newly edited ignore list. The existing restriction on combining explicit `--unity` with names, `--failed`, or `--net` still applies.

For compatible built-in Unity Test Framework versions, the disposable mirror uses a local copy that checks the assembly before applying name filters. For filtered EditMode runs targeting named assemblies, compatible versions discover tests in those assemblies and their dependents. Unity applies its normal category and name filters to the discovered tests. Unity may reimport the package on first use. Projects with a custom or unsupported test framework use their original package.

For one parameterized case, copy the full name from the engine that will execute it; Unity and .NET can format arguments differently. Use the method name without arguments to exclude every case in both engines. Excluded tests do not appear in executed/skipped counts and are not validated by a successful run.

### Routing and result caches

When no imported Bee template is available, a Unity-enabled run imports the project and executes tests in its disposable mirror. For a name selection spanning multiple assemblies that need Unity, the runner can send one assembly list with the name filter and exclusions to a single editor. Two matching passes on .NET and in Unity establish a route for an individual case in a mixed assembly. Two clean comparisons where an exact case fails on .NET and passes in Unity route it directly to Unity. On later mixed runs, the editor and .NET start in parallel. The .NET host discovers Unity-owned cases without executing them. A compatible editor skips learned .NET cases in the first wave. If one fails or produces no fresh .NET pass, Unity confirms it in a follow-up. Changed sources trigger learning again. `--no-cache` executes tests again and retains the mirror's Unity import cache.

With no active ignore entries, the normal routing and verdict reuse described below apply.

The .NET graph builds assemblies in dependency order and retains builds in `Library/kit-test/`. Compiler inputs are content-keyed; an unrecognized input disables reuse for that compile. Engine DLL stubs let the host load assemblies, but engine-dependent behavior still needs Unity.

To search for a fixture only in a known assembly, run `kit-test --net -a Company.Product.Tests ExampleTests`. The runner still validates the compilation cache for the selected test assembly and its dependencies.
`kit-test --net ExampleTests` searches all candidate test assemblies for the simple name through the catalog and source text. Regex and qualified name selections also use parsed declarations.

Whole-assembly verdicts include the contents of compiler inputs and local file packages. An unresolved compiler input disables verdict reuse for the assembly and its dependents. A case name shared by two assemblies stops the run with exit code 2 and both assembly names. A small sample of cached assemblies is rerun to check the cache. A failure observed only in Unity is retried once and reported as flaky if it passes; a failure reproduced on .NET is not run a third time just to obtain a pass.

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Selected results succeeded or were explicitly skipped/cached. Inspect the summary for their counts. |
| 1 | Invalid usage or setup failure. |
| 2 | Test/compile failure, lost test, or incomplete accounting. |
| 4 | No test matched, or a supplied name matched nothing. |
| 5 | Run timeout. |
| 143 | Run stopped by `kit-test kill`. |

For `status`, 1 means a run is active and 0 means no active run.

## `kit-unity`

Runs Unity itself in a disposable project mirror. The working editor can remain open on the source project.

Mirror sync and pool creation skip `build` and `builds` at the project root, regardless of case. Sync leaves existing outputs in each mirror untouched. Nested directories such as `Assets/Build` are copied normally.

```text
kit-unity EditMode --all
kit-unity PlayMode ExampleTests
kit-unity -n Company.Product.Tests
kit-unity -c Integration
kit-unity -a Company.Product.Tests
kit-unity EditMode -a Company.Product.Tests ExampleTests
kit-unity EditMode --fixture Company.Product.Tests.ExampleTests
kit-unity --names names.txt
kit-unity --failed
kit-unity --dry-run EditMode ExampleTests
```

Names and namespaces are ORed; categories are ANDed with them. `Integration` is excluded unless explicitly selected. `-a` selects whole assemblies by itself or restricts positional names to those assemblies. With a compatible built-in Unity Test Framework, this combination also narrows EditMode test discovery. `--names FILE` reads full test names, one per line, without constructing a large regex. A whole-platform run needs `--all`. Direct `kit-unity` runs do not read the ignore list. Use [`kit-test` exclusions](#persistent-test-exclusions) when that project-level list should apply.

`--fixture` accepts a simple or fully qualified CLR type name for one EditMode fixture, including its generated test cases. With a compatible built-in test framework and a unique fixture type, discovery is restricted to its assembly. Ambiguous types, unresolved fixtures and unsupported frameworks use the ordinary name search.

The pool is shared by a main checkout and its worktrees. A run chooses an available mirror nearest its source tree, subject to the editor cap. Initialize a mirror with a test run, then use `kit-unity pool K` while it is idle to create mirrors (2–8). To save a separate concurrency limit for this pool, use `kit-unity pool K --max-editors N` with N between 1 and K. For example, `kit-unity pool 3 --max-editors 3` allows three editors and `kit-unity pool 3 --max-editors 2` keeps the same mirrors with a limit of two. First imports and copies may be expensive.

Before launching the Editor, `kit-unity` checks the Git snapshot and source entries again. If the source changes during synchronization, it retries on a fresh snapshot, with a bounded number of attempts. On local APFS, each mirror can reuse earlier byte comparisons when both files still have the same identity and change metadata. Other filesystems use byte comparison when needed.

For large full EditMode runs, create a second mirror once with `kit-unity pool 2`, then run `kit-test --all --plan --json` to see how many editors will start. When the whole run uses Unity without cached results, the runner assigns expensive assemblies to individual workers and sends all remaining assemblies to the last worker. This includes newly discovered package tests. Measured assembly times guide later splits even with a project ignore file. In a plan group with `mode: "complement"`, the listed assemblies run on other workers. Each worker keeps its NUnit XML and any Performance Testing JSON in its own run directory. On macOS, pool creation uses independent copy-on-write files when the filesystem supports them.

`UT_MIRROR` selects one exact mirror. If it is busy, the run waits for it rather than taking a free sibling. `--no-wait` returns an error instead of waiting. Result files are separated by source checkout; this does not make a pinned mirror concurrent.

### Read previous results

```text
kit-unity report
kit-unity log --errors
kit-unity status
kit-unity status --wait
kit-unity kill
```

`--failed` reruns recorded individual test cases. If the previous run ended before producing a reliable list, or only the fixture failed after its cases passed, repeat the original selection.

`report [platform] [name …]` shows the recorded failures with messages and stacks. `log [platform]` prints the log path; `log --errors` prints compile errors. `status --wait` waits for this checkout's run and returns its summary and exit code. `kill --all` targets recorded runs across the project's pool, rather than just this checkout.

The live terminal indicator follows phases from the Unity log and clears when the run finishes. Use `-q` to hide it. The final `Total` line shows elapsed time.

| Code | Meaning |
| --- | --- |
| 0 | Successful selected run. |
| 1 | Usage/setup error, busy mirror under `--no-wait`, or unsafe/stuck lock. |
| 2 | Test/Unity failure; for report/error inspection, matching failures were found. |
| 3 | Run never produced a usable result. |
| 4 | Selection matched no tests, or a supplied name matched nothing. |
| 5 | Timeout. |

Keep exit codes even when XML lists passed leaves: suite failures and editor failures require the overall verdict too.

## `kit-asm`

Inspects project assembly definitions, references, and using directives without requiring a second editor for ordinary checks. Assemblies are discovered in `Assets/` and embedded packages; external package-cache assemblies are references, not project-owned edit targets.

```text
kit-asm check
kit-asm check --base origin/main
kit-asm fix
kit-asm compile
kit-asm normalize-refs guid
kit-asm normalize-refs string --base origin/main --apply
kit-asm refs
kit-asm usings
kit-asm engine
kit-asm core
```

`check` and `fix` target the branch's affected code. `compile` also checks assemblies that depend on the changed ones. It builds project references first, skipping assemblies without scripts. If a reference build fails, a required response file is missing or references form a cycle, it stops before full compilation and reports which assemblies failed or were blocked. `refs`, `usings`, `engine`, and `core` inspect the full project unless narrowed by names/options. `check` and `fix` summarize imports and references kept for conditional code. Add `--details` for compiler versions, the thread count, imports by file, and references by assembly. If inputs change during the run, the warning counts files by type. With `--details`, it lists each affected path as added, modified, or removed. `check` shows elapsed time once at the end, including time spent on confirmation and any fixes. An interactive `check` with findings asks `Apply fixes? [y/N]`. Press `y` to apply immediately, or `n` or Enter to keep the preview and exit 0. Other keys repeat the prompt. JSON, redirected input/output and CI runs report findings and exit 1 if fixes are needed. A later `fix` reuses a matching check result, rechecks references in assemblies whose imports it edits, and compiles the changes. For conditional imports, `check` and `fix` compare the syntax of each import’s scope across symbol combinations. They keep the import if its scope changes while it is active or the file tests more than five distinct symbols. For assemblies that can run in a Player, conditional declarations in another source file require a Player profile to verify an import removal. Each available Player profile must preserve the compiled DLL, documentation and diagnostics. Rollback preserves files changed by another writer and reports their paths. All nine assembly commands accept `--json`. `compile` returns 1 for missing compiler response files or a reference cycle and 2 for compiler errors. Use exact assembly names, or an unambiguous dotted suffix; an ambiguous short name must be expanded.

When Roslyn groups unused imports into one `IDE0005` warning, `check` and `fix` recognize the individual directives even when blank lines or comments separate them.

`compile --json` includes a `diagnostics` array of compiler errors attributed to `assembly` and `stage` (`reference` or `compile`). Each entry has `code`, `file`, `line`, `column`, and `message`; file and position are null when unavailable. Files use the same repo-relative convention as `errors`. Where the compiler supplies an end position, `end_line` and `end_column` are included. Errors repeated across assemblies retain each attribution. The existing `errors` list remains deduplicated.

`normalize-refs string|guid` normalizes outgoing `references` in branch-touched `.asmdef` files. It uses the same base selection as `check` (`--base REF`, `KIT_BASE`, or the configured branch base) and includes committed, uncommitted, and untracked changes. Owners of changed `.cs`, `.asmdef`/`.meta`, and `.asmref`/`.meta` files are selected, including assemblies without scripts. Unrelated assemblies and inbound references are outside this scope.

The preview offers confirmation in a terminal; `--apply` writes immediately. `string` uses assembly names, while `guid` uses `GUID:<value>` from each target's `.asmdef.meta`. Targets resolve from assets, embedded packages, and the available package cache. Every reference must resolve uniquely; unresolved/ambiguous targets or a missing GUID stop the operation before any files are written. Reference order, duplicates, BOM, line endings, and unrelated JSON formatting are preserved. Only `.asmdef` `references` arrays change; `.asmref` files and `precompiledReferences` stay as they are. This operation needs no Unity/compiler and validates target identity rather than compiling.

For `refs`, `usings` and `normalize-refs`, answering `y` applies the displayed plan in the same process. Enter, `n` or EOF keeps the preview. JSON, redirected I/O, CI and `usings --list` skip the prompt. For `refs` and `usings`, confirmation or `--apply` enables edits followed by compilation; unverified edits are restored. Code under conditional compilation is conservatively retained rather than silently rewritten. Compiler flags/references come from the matching `Library/Bee` template in this checkout, another worktree, or a project mirror.

For an assembly containing `#if`, `check` and `fix` compare its compiled DLL before and after removing references, using every available response file for that assembly under this checkout's `Library/Bee/artifacts/*.dag`. Unity must have generated both an Editor profile and at least one Player profile. Each configuration must compile and produce a byte-identical DLL with the proposed removals together. Missing inputs or an inconsistent profile keep the references. Coverage is limited to the Player targets built locally.

Reference assemblies with unchanged understood inputs are reused from `~/.cache/kit-asm/ref`; unused entries are pruned after two weeks. `reset` forgets the tool's recorded analysis results. It does not replace an editor reimport.

Exit 0 means completion; 1 means findings, skipped/unperformed edits, or usage failure; 2 means compilation failed. Consult the operation's summary rather than treating every nonzero code as the same category.

## `kit-wait`

Waits for the open editor to compile, then reports C# errors from `Editor.log`.

```text
kit-wait mark
kit-wait --timeout 180
kit-wait --from 12345
```

Call `mark` before changing code; `--from BYTE` uses an explicit log offset when several sessions share the machine. Without a saved mark, the command starts at the current log end. `UT_EDITOR_LOG` selects a different log; marks live in per-user state and record the log path and file identity. The waiter reads appended bytes and retains split lines across polls. Only a Tundra verdict line signals completion. Quoted or embedded mentions are ignored.

Default editor logs:

| OS | Path |
| --- | --- |
| Windows | `%LOCALAPPDATA%/Unity/Editor/Editor.log` |
| Linux | `~/.config/unity3d/Editor.log` |
| macOS | `~/Library/Logs/Unity/Editor.log` |

`--focus` attempts to activate the editor where a native activation method is available. This is a convenience, not proof that a compile was triggered; focus the editor manually if required. Exit 0 means a clean compile, 1 means failure/usage error, and 5 means no completed compile within the timeout.

## `kit-csproj`

Creates missing root `.csproj` files and updates `<Compile>` and `<ProjectReference>` entries without starting Unity. Source ownership follows `.asmdef` and `.asmref` files. The command resolves direct references by assembly name or Unity GUID in `Assets/` and embedded `Packages/`, adds missing links and removes stale links between known assemblies. Selecting a project also creates its missing local dependencies recursively. Existing dependency projects stay untouched unless selected.

```text
kit-csproj --dry-run --json
kit-csproj
kit-csproj Company.Product.Tests
```

A new project requires a local `.csproj` with a matching `.asmdef`. The engine and override flags, precompiled references, included and excluded platforms, define constraints, version defines, optional Unity references and local `csc.rsp` must match. List order is ignored. Response file order matters. `Assembly-CSharp` alone cannot establish compatibility.

Matching templates must agree on inherited compiler properties, binary references, analyzers and imports. Referenced DLL and analyzer paths must exist. If a template is missing or ambiguous, both preview and sync return exit code 1 before writing any files. The error identifies the assembly and the mismatch. Regenerate in Unity if needed.

The command sets the target assembly name, namespace, unsafe flag, GUID and output path separately. Local references and explicit package dependencies come from the target assembly. Editor-only assemblies that declare neither test runner receive both `UnityEngine.TestRunner` and `UnityEditor.TestRunner`. An explicit reference to either runner, by name or GUID, suppresses this implicit pair.

Package GUIDs resolve through `Library/PackageCache`. A package project must exist on disk and be listed in the selected solution. Otherwise the command uses its DLL in `Library/ScriptAssemblies` and stops before writing if the DLL is missing. This also applies when there is no solution. Existing projects keep their external references.

The command adds selected projects to the existing `<checkout>.sln` or the only root solution, including configuration mappings. It reuses solution GUIDs when recreating files and otherwise generates Rider-compatible GUIDs. With no root solution it only syncs project files. Review the preview and regenerate in Unity for default assemblies, assembly deletions or renames, or changes to compiler and plug-in settings.

## `kit-sub`

Performs exact replacement, requiring one match by default. Several OLD/NEW pairs are validated before any are written.

```text
kit-sub path/to/File.cs old_text new_text
kit-sub --all path/to/File.cs old_text new_text
```

Use `--all` for all occurrences and `@path` to read replacement text from a file. A missing or unexpectedly repeated match is an error. This edits the named file; it is not a C# syntax-aware transformation.

## Environment and storage

| Variable | Purpose |
| --- | --- |
| `UT_SRC` | Source project checkout for `kit-unity`; defaults to the current Git root. |
| `UT_UNITY` | Explicit Unity executable path; otherwise discover the project version in standard editor locations. |
| `UT_MIRROR` | Pin a run to one disposable mirror. Leave unset for pool selection. |
| `UT_RUN_DIR` | Override a `kit-unity` result/log directory. |
| `UT_MAX_EDITORS` | Override the pool's local batch editor cap. The default for an unconfigured pool is 2. |
| `UT_EDITOR_LOG` | Override the editor log read by `kit-wait`. |
| `UT_STATUS_FILE`, `UT_HISTORY_FILE` | Optional run-board JSON and JSONL history destinations. |
| `GT_MIRRORS` | Maximum Unity slots planned by `kit-test`, default 6, bounded by pool/editor limits. |
| `GT_TIMEOUT` | Seconds per .NET batch, default 300. |
| `GT_HANG` | Seconds without a host result before the current test is treated as hung, default 60. |
| `JOBS` | .NET build/test worker count; defaults from CPU count. |
| `KIT_BASE` | Explicit branch comparison base for `kit-test`/`kit-asm`. |

Default mirrors live at `~/UnityTests.noindex/<main-checkout>.tests`, with sibling copies ending in `-2`, `-3`, and so on. The neutral directory name is used on every OS; `.noindex` also avoids Spotlight indexing on macOS.

`Library/kit-test/` contains this checkout's .NET build, result XML, logs, and last-failure records. `~/.cache/kit-test/<project-key>/` contains shared learning state, verdicts, and `runs.jsonl`. `~/.cache/kit-asm/ref` contains reference-build cache entries. Mirror logs/results live under each mirror's `Logs/` directory. These files can include source paths, test names, failure messages, and branch names.

`KIT_CACHE_DIR` overrides the shared cache root (default `~/.cache`); the tools create `kit-test/`, `kit-asm/` and `kit-unity/` beneath it. On POSIX, `kit-unity` can reuse the mirror-selection Git tree when the index, paths and file metadata (including change time) match. Mirror synchronization still checks ignored project files. Use a fresh root for isolated validation or benchmarks without changing another checkout's learned state.

Learned routing, catalogs, and verdict state are isolated beneath each project key. The key hashes the canonical main checkout path, so Git worktrees share state while unrelated repositories do not. Old global learned state is not imported.
