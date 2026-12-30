# Unity Kit Tools

Run Unity tests, inspect assembly dependencies, and sync C# project files from your terminal. Unity tests run in a disposable project mirror, so you can keep your working Editor open.

<p align="center">
  <img src="docs/media/kit-menu.png" width="720" alt="The interactive kit menu, with Run affected tests selected. Other actions include previewing a test plan, checking assemblies, and syncing C# projects.">
</p>

[Quick start](#quick-start) · [Commands](#commands) · [Updates](#updates) · [Test workflows](#test-workflows) · [Documentation](#documentation)

## Quick start

Install with Python 3.11 or later and Git. The CLI runs natively on macOS, Linux, and Windows.

```sh
git clone https://github.com/ArtomStatsenko/unity-kit-tools.git
cd unity-kit-tools
python -m pip install .
kit --help
```

Open a terminal in your Unity project's root and run `kit`. Use <kbd>↑</kbd> and <kbd>↓</kbd> to move, <kbd>Enter</kbd> to run, or <kbd>Q</kbd> to quit. Use `python3` if that is your Python command, and ensure the Python environment's scripts directory is on `PATH`.

Test runs need the Unity Editor version in `ProjectSettings/ProjectVersion.txt` and a configured Unity Test Framework. `kit-test` uses the .NET 8 SDK for eligible EditMode fixtures. Assembly checks use compiler and reference files from an imported project. See [requirements and validation scope](docs/limitations.md) for details.

## Commands

| Command | Use it to |
| --- | --- |
| `kit-test quick` | Quickly check changed test fixtures and fixtures that use changed types or their descendants. |
| `kit-test` | Check the branch across transitive assembly dependencies and asset changes. |
| `kit-test affected` | Run changed EditMode test assemblies and their direct dependents. |
| `kit-unity PlayMode --all` | Run PlayMode tests in a separate project mirror. |
| `kit-asm check` | Find unused assembly references and `using` directives in branch-affected code. |
| `kit-wait` | Wait for a compile result from the open Editor. |
| `kit-csproj` | Create and sync Unity `.csproj` files and update the root `.sln` without opening Unity. |
| `kit-sub` | Replace exact text matches after validating the requested changes. |

Use `-h` for focused help and `--help-all` for the full command reference. Help runs without a Unity project. Set `NO_COLOR=1` for plain terminal output.

## Updates

Run `kit --version` to see your version or `kit update --check` to check GitHub now. Press **U** in the main menu or run `kit update` to read the release notes and confirm before installing. No Unity project is required.

Interactive commands check for stable releases in the background once a day. Set `KIT_NO_UPDATE_CHECK=1` to disable automatic checks and notices. See [update behavior](docs/tools.md#updates) for pip and editable installs.

### Upgrading from 0.1.0

Version 0.1.0 needs a one-time manual upgrade. Activate the Python environment you used to install the tools. Run the Git commands from the `unity-kit-tools` checkout on a clean `main` branch.

**Standard install (`python -m pip install .`)** — pull the release and reinstall the package.

```sh
git pull --ff-only origin refs/tags/v0.2.0
python -m pip install --upgrade .
kit --version
```

If you no longer have the checkout, install the release archive directly.

```sh
python -m pip install --upgrade https://github.com/ArtomStatsenko/unity-kit-tools/archive/refs/tags/v0.2.0.zip
kit --version
```

**Editable install (`python -m pip install -e .`)** — the commands run directly from the checkout. Pull the release and refresh the package metadata while keeping the install editable.

```sh
git pull --ff-only origin refs/tags/v0.2.0
python -m pip install -e .
kit --version
```

Once `kit --version` shows `Unity Kit Tools v0.2.0`, use `kit update` for future releases.

## Test workflows

- **Quick check while editing.** `kit-test quick --plan --json` lists fixture names in `scope.fixtures`. Run `kit-test quick` to execute that selection. Indirect calls, reflection and runtime bindings can escape static analysis.
- **Thorough branch check.** `kit-test --plan` shows the planned routes. `kit-test` runs the branch's affected EditMode tests, using .NET for eligible fixtures, Unity for the rest, and cached verdicts for unchanged inputs. `kit-test affected --transitive` includes indirect dependents in the code-only scope.
- **Run directly in Unity.** `kit-unity EditMode --all` runs the EditMode suite and excludes the `Integration` category by default. The first mirror import can take substantially longer than later runs.
- **Handle failures.** `kit-test --failed` reruns outstanding failures. `kit-test --report` reads the previous failure messages and stack traces. Use `kit-test ignore` to manage [shared test exclusions](docs/tools.md#persistent-test-exclusions).

> **Use a dedicated mirror path.** Synchronization removes files from the mirror when they disappear from the source checkout. Additional mirror slots can also require substantial disk space. [Mirror configuration and pooling](docs/tools.md#kit-unity).

<details>
<summary>Zsh completion</summary>

Add the installed <code>share/zsh/site-functions</code> directory to <code>fpath</code> before the <code>compinit</code> call in <code>~/.zshrc</code>. From a source checkout, use its <code>completions</code> directory instead.

```zsh
fpath=(/absolute/path/to/unity-kit-tools/completions $fpath)
autoload -Uz compinit
compinit
```

Open a new shell and press Tab after `kit-asm compile --base ` or `kit-unity --assembly `.

</details>

<details>
<summary>Upgrading a source installation</summary>

For development, run `python -m pip install -e .` in a virtual environment. If you previously symlinked commands directly from `bin/`, switch to the package's installed entry points so Python can load its dependencies. Existing mirror and cache directories stay in place. The native tools use a new mirror root and per-project learning state unless configured explicitly.

</details>

## Documentation

- [Tool reference](docs/tools.md) for configuration, storage, and exit codes.
- [Agent workflow](docs/agents.md) for `--capabilities`, structured output, previews, and exit handling.
- [Limitations](docs/limitations.md), [validation results](docs/validation.md), and [benchmarks](docs/metrics.md) for the scope of cached, .NET, and Unity results.
- [Real-editor smoke test](docs/real-unity-smoke.md) and [contributing](CONTRIBUTING.md) for local verification.
- [Optional agent hooks](docs/hooks.md) and the [Russian explanation skill](skills/wtf/SKILL.md).

## License

[MIT](LICENSE). Copyright (c) 2026 Artom Statsenko.
