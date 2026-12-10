# Real Unity smoke test on a colleague's machine

This runner checks an installed `unity-kit-tools` wheel against an already installed, activated Unity **6000.3.21f1** editor. It creates its own minimal project; no existing project is required. It does not request, read, copy, or export license files, and it does not stop existing editors.

This is an integration smoke test, not a performance benchmark or a claim that other editor versions and workloads are supported.

## Prerequisites

- Native Windows, Linux, or macOS; Python 3.11+ and Git on `PATH`.
- Unity **6000.3.21f1**, already activated for the current user. Supply its executable through `--editor`; the runner verifies the version using Unity's [`-version` argument](https://docs.unity3d.com/6000.0/Documentation/Manual/EditorCommandLineArguments.html).
- The wheel installed into the Python environment used for the runner. Install the supplied wheel, rather than an editable source checkout. Its normal dependency is `psutil`; the runner adds no dependencies.
- .NET 8 SDK for the mixed Unity/.NET phases. A missing or unavailable SDK produces a **blocked** report and a nonzero exit, even when the direct Unity checks passed.
- Space for a fresh Unity project, imported mirror, and package/build caches. Allow Unity Package Manager to fetch `com.unity.test-framework` **1.6.0** and its normal dependencies.

The runner does not install or download an editor, activate a license, change an existing project, or change machine-wide settings. A temporary NuGet configuration disables package feeds for its generated .NET builds; the .NET SDK must already contain the necessary framework packs. Unity Package Manager may use the network and the editor's normal download cache.

## Run

In an activated virtual environment containing the supplied wheel, run the script with a new report filename. For example, from the unpacked bundle/repository root:

Windows PowerShell:

```powershell
python scripts/real-unity-smoke.py --editor "C:\Program Files\Unity\Hub\Editor\6000.3.21f1\Editor\Unity.exe" --report windows-smoke.json
```

Linux:

```sh
python scripts/real-unity-smoke.py --editor "$HOME/Unity/Hub/Editor/6000.3.21f1/Editor/Unity" --report linux-smoke.json
```

macOS:

```sh
python scripts/real-unity-smoke.py --editor "/Applications/Unity/Hub/Editor/6000.3.21f1/Unity.app/Contents/MacOS/Unity" --report macos-smoke.json
```

Adjust the executable path for a custom installation. Use `python3` instead of `python` if needed. `--report` must name a file that does not already exist, in a writable directory. The report is written only to this caller-selected location.

Each test command has a ten-minute tool timeout and an eleven-minute outer limit; editor-version, Git, and SDK probes have thirty-second limits. The first import can take substantially longer than subsequent runs. On timeout or interruption the runner requests cooperative cleanup, then stops only its own verified child process tree if required. A blocked or failed run exits nonzero.

## What it checks

1. Create a fresh temporary Git project with `Assets/Runtime/Example.Runtime.asmdef` and `Assets/Tests/Example.Tests.asmdef`. The namespace is `Acme.Example`; the only NUnit test checks that `Calculator.Add(2, 3)` equals 5. The project pins Unity 6000.3.21f1 and Test Framework 1.6.0.
2. Run `kit-unity EditMode --exact Acme.Example.CalculatorTests.Adds`: require exit 0 and XML containing exactly that one passed test, zero failures, and zero skipped tests.
3. Copy the mirror's resolved `Packages/packages-lock.json` into the temporary source project so the later compiler template and source use identical package inputs.
4. Change the expected value from 5 to 6 and run direct Unity again: require exit 2 and exactly one failed test. This phase passes the smoke test only when Unity correctly reports the intentional failure. Restore the source in a `finally` block.
5. Temporarily enable the same test assembly for PlayMode and run its exact test through the editor. Check both the passing assertion (exit 0) and the intentional failure (exit 2) against PlayMode XML, then restore the EditMode fixture.
6. With .NET 8 available, run `kit-test --all --no-cache` twice. The first run must learn through Unity and also produce a current .NET pass; the second must pass that test on .NET with no Unity launch. Check exact final counts, XML/TSV evidence, one new journal record per run, and journal timing fields.

All source, mirror, run-output, and tool-cache paths are fresh siblings under a generated system-temporary workspace. User `UT_*`, `GT_*`, `KIT_*`, `JOBS`, and Git environment overrides are removed from child environments. The runner pins one private mirror and one batch editor, and does not attach to user projects. Existing package-download caches, the OS disk cache, background programs, and the installed editor/SDK are not reset.

## Report and local artifacts

Share **only the JSON report** after inspecting it. It contains OS/architecture, Python/tool/editor/SDK versions, static phase names, exit codes, exact counters, durations, sanitized journal metrics, and static error/blocked codes. It deliberately excludes executable/project paths, usernames, branch names, raw logs, test source, XML failure messages, environment values, and licensing output.

When using a supplied bundle, return its `MANIFEST.json` with the report so the result can be tied to the source revision and wheel/script SHA256 values. `tools_version` alone is not a unique source revision.

- `status: "passed"` and exit 0 mean every required phase passed, including the intentional-failure check and learned .NET route.
- `status: "blocked"` and nonzero exit mean a prerequisite was unavailable; direct Unity results remain visible separately.
- `status: "failed"` and nonzero exit mean a command, count, route, metric, or cleanup check failed. Inspect the corresponding phase and static error code.

On success, the generated workspace is removed. On failure or a blocked .NET phase, the project, raw local command logs, XML/TSV files, and caches are retained for local inspection. The console/report gives only its generated `workspace_id` basename; locate that directory beneath the system temporary directory (`tempfile.gettempdir()` in Python). Remove that generated directory after diagnosis and after verifying no smoke processes remain.

Do not send the retained workspace or raw logs automatically: Unity's normal logs can contain personal paths or licensing details. The JSON report is the intended portable evidence; no license export is needed.

A successful tiny fixture does not establish player builds, rendering/audio, graphics drivers, native plugins, other Unity versions, large-project coverage, concurrent throughput, or a general speedup. Compare timings only for equivalent phases and cache states as described in [metrics](metrics.md).
