# Contributing

Keep changes focused on the tools in this repository. Search existing issues before filing a report; discuss larger behavior or compatibility changes before implementing them.

## Development setup

Use Python 3.11 or newer and Git on Windows, Linux, or macOS. Install the checkout in a virtual environment:

```text
python -m venv .venv
```

Activate it using the command appropriate to your shell:

| Shell | Command |
| --- | --- |
| PowerShell | `.venv\Scripts\Activate.ps1` |
| Command Prompt | `.venv\Scripts\activate.bat` |
| POSIX shell | `. .venv/bin/activate` |

Then install the local package and its dependencies:

```text
python -m pip install -e .
kit-unity --help
```

See [requirements](README.md#requirements-and-platform-scope) and [limitations](docs/limitations.md) before using a real Unity project. Do not commit credentials, proprietary project content, generated results, or machine-specific configuration.

## Run self-checks

From this repository's root:

```text
python tests/run.py
```

The runner executes the Python self-checks and fails if one fails. Checks use scratch directories and fake editor processes rather than starting a real Unity editor. The NUnit-host check additionally needs the .NET SDK and Unity's `nunit.framework.dll`; set `GT_NUNIT` to that DLL's path if automatic discovery does not find it. A skip is reported explicitly and is not a passed host test.

Run the focused `tests/*-check.py` for the area you changed while iterating, then the complete runner before submitting. Test areas include routing/accounting, compiler and verdict caches, assembly/source edits, mirror/process ownership, log parsing, exact replacements, hooks, installation, and the runner itself where those checks exist.

The `githooks/pre-push` hook runs the same checks. Enable it per clone:

```text
git config core.hooksPath githooks
```

Git uses its own hook launcher; this does not add a Bash dependency to the installed runtime commands.

## Compare kit-csproj with Unity

Run this optional regression check from the tools repository with a trusted checkout, its licensed Unity editor, the Rider integration package and permission to create directory symlinks.

```text
python scripts/compare-unity-projects.py /path/to/checkout
python scripts/compare-unity-projects.py /path/to/checkout --baseline /path/to/reviewed.json
```

The script leases a disposable mirror through `kit-unity` (set `UT_MIRROR` to pin one) and runs Rider's `SyncSolution` in batch mode. It checks solution entries and configuration mappings, then recreates each local assembly project in a temporary directory using the others as templates. It repeats the comparison with leftover package projects present. XML formatting, item order and equivalent DLL paths are normalized.

The first run fails on any difference. Review the local JSON report and save a copy outside version control if you accept specific refusals or missing `None` files. The second command allows only those entries. Changes to sources, dependencies, compiler settings, solution entries or results between passes always fail. Keep project names, paths, logs and reports private.

## Validation evidence

Describe what actually ran:

- A static/import check or mocked self-check verifies a tool path, not Unity behavior.
- A live .NET-host check verifies the host against the selected NUnit DLL, not an editor session.
- A real Unity test run must name the OS, editor version, project revision, selected scope, exit code, and relevant result counts.
- A performance claim needs the [benchmark procedure](docs/metrics.md#reproducible-comparison-procedure), raw sanitized samples, and explicit cache/import state.

Keep skipped checks and unavailable platforms visible in the PR. Cross-platform implementation or a CI matrix definition alone does not prove that every platform's checks passed.

## Pull requests

- Explain the problem and resulting behavior; include compatibility changes and changed defaults.
- Add or update a focused self-check for nontrivial logic, especially file mutations, cache keys, process ownership, and selection accounting.
- Update command help, the [tool reference](docs/tools.md), and [limitations](docs/limitations.md) when the user contract changes.
- Include exact validation commands and results, distinguishing stubs from real processes and editors.
- Use concise commit subjects following the existing `docs: ...` or `kit-unity: ...` style.

Review diffs for unintended file edits and personal paths. The project is licensed under [MIT](LICENSE); preserve existing copyright and license notices when reusing code.

## Publish a stable release

Set a new, higher `X.Y.Z` version in `pyproject.toml` and land the change on `main`. Optionally put user-facing notes in `docs/releases/X.Y.Z.md`. In GitHub Actions, run **Native checks** on `main` with **Publish the version** selected. The release job runs only after the entire native matrix passes. It creates `vX.Y.Z` at the tested commit, appends GitHub's generated notes and refuses existing tags.

Pull requests and pushes to `main` test the source archive on Linux, Windows and Intel macOS 26. The required check keeps its existing name `native (macos-latest, 3.x)`. Manual runs also test macOS 26 on Apple Silicon. If a hosted runner never starts, retry that job from Actions. A successful retry also runs its dependent release job.

## NUnit host checks in CI

The native matrix installs the .NET 8 SDK and downloads Unity's pinned public NUnit test dependency with `scripts/fetch-test-nunit.py`. The script verifies SHA256 and reads only the expected DLL member; no downloaded binary is committed or packaged. `GT_NUNIT` names the temporary DLL and `KIT_CACHE_DIR` isolates build/learning state. The upstream package retains its own license terms, linked in that script.

For a local host check without a target project, run the downloader with a temporary destination, set `GT_NUNIT` to that path, then run `python tests/kit-test-host-check.py`. The Cecil/stubber subcheck additionally needs an editor location through `UT_UNITY`; a host pass does not imply a real Unity run.
