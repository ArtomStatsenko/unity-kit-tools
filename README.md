<h1 align="center">Unity Kit Tools</h1>

Command-line tools for Unity projects: run tests in disposable project mirrors, reuse validated test results, check assembly dependencies, and synchronize generated C# project files. Project assemblies are discovered from their assembly definitions rather than a fixed folder or namespace.

## Quick start

Install from the repository using Python, then print help without starting Unity:

```text
git clone https://github.com/ArtomStatsenko/unity-kit-tools.git
cd unity-kit-tools
python -m pip install .
kit-unity --help
```

Use `python3` in place of `python` if that is how Python is installed. Run `kit` for the interactive menu. Use ↑/↓ and Enter to choose an action, or Q to quit. In a terminal, the selected action is highlighted and test runs and assembly checks show an animated status line. Set `NO_COLOR=1` for plain output.

The package installs `kit` and the six `kit-*` commands; pip's scripts directory must be on `PATH`. For development, use `python -m pip install -e .` in a virtual environment.

**Zsh Tab completion.** The package installs `_kit_tools` under the Python environment’s `share/zsh/site-functions`. To use it from a virtual environment, add that directory to `fpath` in `~/.zshrc` before the existing `compinit` call. From a source checkout you can use its `completions` directory instead:

```zsh
fpath=(/absolute/path/to/unity-kit-tools/completions $fpath)
autoload -Uz compinit
compinit
```

Open a new shell, then try Tab after `kit-asm nor`, `kit-asm compile --base ` or `kit-unity --assembly `. Branches and tags come from the local Git repository; assembly names come from the project's `.asmdef` files.

From the root of a Unity project with its matching editor installed:

```text
kit-unity EditMode --all
```

The first run creates a disposable mirror and imports the project there. It may take much longer than a later run. This command runs the whole EditMode suite, excluding the `Integration` category by default.

## Requirements and platform scope

- Python 3.11+, Git, and the package's `psutil` dependency. Core commands run natively on Windows, Linux, and macOS; they do not require Bash, WSL, rsync, or platform-specific shell utilities.
- A local Unity editor matching `ProjectSettings/ProjectVersion.txt`; `UT_UNITY` can point to a nonstandard installation. Unity and project dependencies are not bundled.
- A configured Unity Test Framework for test runs. The .NET side of `kit-test` needs the .NET 8 SDK; assembly compilation also needs compiler/reference data from an imported project.
- A Git checkout containing `Assets/`, `Packages/`, and `ProjectSettings/`. Assembly tools discover `.asmdef` files in project assets and embedded packages; no repository-specific namespace is required.

Cross-platform code paths and self-checks do not prove that a real Unity project has passed on every OS or editor version. See [limitations and validation scope](docs/limitations.md) before treating results as release evidence.

## Agent clients

Run any of the six commands with `--capabilities` to discover its machine-readable actions. For example, `kit-test --plan --json` previews the route and `kit-test --json` runs the branch scope. [Agent workflow and exit handling](docs/agents.md).

## Choose a command

| Command | Purpose |
| --- | --- |
| `kit-test` | EditMode tests: cached results, .NET for eligible fixtures, Unity for the rest. |
| `kit-unity` | EditMode or PlayMode tests in a project mirror while the working editor stays open. |
| `kit-asm` | Check or fix assembly references and usings; compile affected assemblies. |
| `kit-wait` | Read the open editor's log and wait for a compile result. |
| `kit-csproj` | Synchronize existing `.csproj` compile lists with files on disk. |
| `kit-sub` | Replace exact text matches after validating the requested replacements. |

Every command has grouped `-h` / `--help` and a full `--help-all` reference. Add `-h` after a subcommand or mode for focused help, for example `kit-asm compile -h`, `kit-unity pool -h`, `kit-test --failed -h`, or `kit-wait mark -h`. Help works outside a Unity project and does not start commands or update the run board. Headings and commands are colored only on a terminal; `NO_COLOR` (even empty), `TERM=dumb`, and redirected output disable ANSI colors. Typical commands from a project root:

```text
kit-test --plan
kit-test
kit-test affected
kit-unity PlayMode --all
kit-asm check
kit-csproj
```

`kit-test --plan` reports the planned route without running tests, but needs an existing compiler/template setup. A normal `kit-test` run covers the branch's affected test assemblies. Use `kit-test affected` for changed test assemblies and direct dependents, `kit-test affected --transitive` to include indirect dependents, or `kit-test --all` for the full known EditMode scope. `kit-asm fix`, `kit-csproj`, and `kit-sub` edit files, so review their diffs.

## Exclude selected tests

From the Unity project's root, add one test or a group with an optional reason:

```text
kit-test ignore Company.Tests.InventoryTests.KnownFailure --reason "issue #123"
kit-test ignore Company.Tests.A.Fails Company.Tests.B.Fails -r "shared reason"
kit-test ignore --remove Company.Tests.InventoryTests.KnownFailure
kit-test ignore Company.Tests.A.Fails --set-reason "updated reason"
kit-test ignore
```

The reason is saved as a comment before the new entries. The last command displays the file and its comments; `kit-test ignore -h` explains the options. Adding a name again keeps its existing reason. Use `--remove` for exact entries and `--set-reason` to change one or several existing entries; a missing reason target cancels the whole update. Changing part of a group keeps the old reason for its other entries. To give tests different reasons, use separate calls.

You can also edit `.kit-test-ignore` directly, with one literal full name per line:

```text
# Skip one method, one parameterized case, or an entire fixture/namespace.
Company.Tests.InventoryTests.KnownFailure
Company.Tests.ParameterTests.Case(1,2)
Company.Tests.LegacyTests
```

Run `kit-test` as usual. The list also applies to `--all`, `--failed`, `--net`, and `--unity`. Use `kit-test ignore --remove FULL_NAME` to remove an exact entry; other fixture/namespace entries can still exclude the same tests. A missing or comment-only file keeps normal routing. Assemblies with excluded tests run in Unity unless `--net` is explicit. Other assemblies retain normal .NET routing, cached verdicts and learning. Direct `kit-unity` commands do not read this file. See [exclusion rules and examples](docs/tools.md#persistent-test-exclusions).

## What to know before running

Mirrors are disposable copies: synchronization removes mirror files that are absent from the source. Never use a mirror path containing work you need to keep. First-run imports and additional pool copies require disk space; filesystem cloning is an optimization, not a storage guarantee.

A run normally chooses an available mirror from its project's pool. `UT_MIRROR` pins it to one mirror and waits for that mirror, so `kit-test`'s Unity runs become sequential. The default limit is two batch editors. To use three for this pool, run `kit-unity pool 3 --max-editors 3` once. `UT_MAX_EDITORS` overrides the saved limit for a run.

.NET execution and a cached verdict are different from a current Unity run. New .NET tests can be provisionally accepted; `--all` or `--unity` confirms them in Unity. Keep the final verdict together with the exit code; do not pipe a run through a command that hides either one.

## Documentation

- [Tool reference](docs/tools.md): commands, defaults, storage, and exit codes.
- [Limitations](docs/limitations.md): test scope, caching assumptions, mutations, and platform constraints.
- [Metrics and benchmarks](docs/metrics.md): journal schema, statistics, measured versus estimated time, and a reproducible benchmark procedure.
- [Native runtime validation](docs/validation.md): a generic-project smoke test on a real macOS Unity editor, with explicit evidence limits.
- [Real-editor smoke test](docs/real-unity-smoke.md): run the same isolated checks on another native machine and share a sanitized report.
- [Optional agent hooks](docs/hooks.md): configuration and project-specific policy.
- [Contributing](CONTRIBUTING.md): setup, self-checks, and validation evidence.
- [`skills/wtf`](skills/wtf/SKILL.md): optional skill for explanations in Russian; not required by the tools.

## License

[MIT](LICENSE). Copyright (c) 2026 Artom Statsenko.

### Upgrading a source installation

If older commands were symlinked directly to `bin/`, install the package in your active Python environment and use its console entry points. The native implementation needs Python 3.11+ and `psutil`; old symlinks do not install dependencies. Existing mirror/cache directories are not moved or deleted. The new neutral mirror root and project-isolated learning state start separately unless explicitly configured.
