# Limitations and operational notes

Read this together with the [tool reference](tools.md). A green command means the selected checks completed under the documented execution mode; it is not a claim that every Unity configuration was tested.

## Platform and editor support

The runtime is native Python on Windows, Linux, and macOS. The Unity editor is still an external native program with its own licensing, graphics/headless requirements, package access, and supported operating systems. Install the exact editor version in `ProjectSettings/ProjectVersion.txt`, or set `UT_UNITY` to its executable.

The tools consume Unity-generated `Library/Bee` response files and editor DLLs. An editor version with a different compiler or response-file format may require changes. Having the executable on disk is not enough: package resolution and an initial import/compile must succeed.

Self-checks use temporary projects, fake editor processes, or the NUnit .NET host. These establish tool behavior; they do not establish rendering, audio, PlayMode behavior, target-platform builds, or production performance. Real Unity validation must name the operating system, Unity version, project revision, test scope, and exit code.

## Updating

The updater follows stable `vX.Y.Z` GitHub releases. Unreleased commits on `main` do not trigger notifications. Updating an editable checkout changes its source files. If dependencies or entry points change, rerun `python -m pip install -e .` in that checkout. For externally managed Python environments, use the original installer if pip refuses the upgrade.

## What `kit-test` covers

`kit-test` runs EditMode tests. Use `kit-unity PlayMode ...` for PlayMode; neither command is a player-build test harness.

The default branch scope follows changed files to affected project assemblies and their test dependants. It is narrower than the whole project. Confirm the chosen base with `--base REF` when automatic base selection does not match the intended comparison, and inspect `--plan` before relying on the scope.

Assembly discovery covers `.asmdef` files in assets and embedded packages. A warm `kit-test --all` also checks the compiler template for registry packages with editor test declarations. Other tests in generated default assemblies or external packages can enter the catalog through a full Unity discovery run. `kit-unity EditMode --all` runs the whole platform directly.

Source inspection is an approximation of C# syntax. Conditional compilation, nested/generic fixtures, dynamically generated cases, and sources that need the editor can make static discovery incomplete. The runner uses Unity listing or a whole-assembly run where possible; a selected test that cannot be accounted for must not be treated as passed.

`kit-unity --fixture` narrows EditMode discovery when the built-in test framework supports it and the CLR type resolves to one fixture. Regular name discovery handles ambiguous or unsupported selections.

`Integration` is excluded by default. Pass the relevant category to `kit-unity` when those tests are required. An ignored/skipped test is not a passed test, even when its containing run succeeds.

## Persistent test exclusions

`kit-test` reads `$GIT_COMMON_DIR/info/kit-test-ignore` across all worktrees of a clone. Outside Git it uses `.kit-test-ignore` in the Unity project root. A nonempty list reduces test coverage, including for `--all`: a successful excluded run does not validate the omitted tests. Assemblies with excluded tests use Unity unless `--net` is explicit and bypass result-cache reuse and routing learning; they can take longer. Parameterized cases must use the runner's literal full name, whose formatting can differ between Unity and .NET; exclude the method to cover all cases in both engines. Direct `kit-unity` runs keep their own selection rules.

The `kit-test ignore NAME … --reason TEXT` command appends literal entries and comments without discovering tests; a typo may match nothing. `--reason` keeps comments on duplicate entries; use `--set-reason` to change reasons and `--remove` to delete exact entries. Removing a method entry cannot override a remaining fixture/namespace rule. Updating any missing reason target fails without changes. Comment blocks immediately before names belong to that group and are removed if the entire group is deleted or moved; separate general notes with a blank line.

See the [file format and selection rules](tools.md#persistent-test-exclusions). Remove ignored entries before using `--all` or `--unity` as full-suite evidence; omitted tests are not counted as executed or skipped.

## .NET is a learned execution route

The .NET host uses Unity's NUnit and assembly references, but it is not a Unity editor. Engine calls in rewritten Unity DLLs throw instead of providing engine behavior. A fixture becomes eligible for .NET only after compatible test listing and two clean .NET runs have established the route.

A new method in an eligible fixture may receive a provisional .NET result before the next full/Unity validation. Run `kit-test --all` or `kit-test --unity` to confirm it. Use `kit-unity` when the required evidence is a current editor run of every selected test.

Test-side initialization hooks can execute in the host; production/editor startup code is not reproduced in full. Static state, native plugins, environment variables, external processes, timing, and editor lifecycle can differ. A failure on .NET is retried in Unity in the normal route; `--net` intentionally does not perform that fallback.

NUnit can report suite-level failures or an empty selection differently from individual test cases. Keep the command's exit code and accounting diagnostics. A list of passed leaves alone is insufficient evidence of a successful run.

### Failure differences observed in full EditMode runs

In a comparison of 23,690 cases on one project revision, `kit-test --all --no-cache` reported 43 failures. Two full Unity batch runs reported 55 and 52 failures. All 43 failures from `kit-test` failed in both Unity runs. The remaining 19 distinct cases broke down as follows.

- Twelve RPC cases exceeded their five-second response deadline in one full Unity run. Five streaming cases observed missing or stale messages in one full Unity run. All 17 passed in the other full Unity run and in the first Unity wave of `kit-test`.
- Two tests that force garbage collection exceeded the 180-second timeout in both full Unity runs and passed in a focused Unity run. In `kit-test`, the coroutine test passed in Unity and the weak-reference test passed on .NET. A .NET pass for a GC-sensitive test confirms behavior on the .NET runtime.

When exact verdict parity matters, compare the per-case XML and the engine that issued each result. Reproduce timing-sensitive failures in a full Unity batch run with matching filters.

## Cached results and external inputs

A cached verdict means that a test assembly previously passed with the same inputs represented by its key. It does not mean the tests ran now. The runner reruns a small sample of cache hits as a check, but sampling is not full revalidation.

Keys include sources, assembly/response-file inputs, references, relevant settings and packages, and tool/runtime identity. Assemblies whose sources appear to read assets or files include a broader repository input set. Detection is based on source patterns: reflection, wrappers around file APIs, network services, files outside the checkout, system configuration, and other hidden inputs cannot all be inferred.

Use `--no-cache` when external inputs may have changed or when collecting current execution evidence. This bypasses verdict reuse; it does not reset learned routing, remove the kept .NET build, clear Unity's import cache, or create a cold machine. See [benchmark state](metrics.md#benchmark-state) before making performance comparisons.

## Mirrors and source mutations

A mirror is a disposable Unity project copy with its own `Library`, logs, locks, and results. Synchronization deletes stale mirror content and refreshes changed project files. Generated/reserved directories such as `Library`, `Temp`, `Logs`, `obj`, builds, and user settings are kept local to the mirror; generated `.csproj` and `.sln` files are not copied as project inputs. A source checkout or an unrelated directory must never be adopted as a disposable target.

Creating symlinks on Windows can require Developer Mode or suitable privileges. A mirror cannot reproduce a project link if the account cannot create it.

Project symlinks need particular care: their targets can be outside the checkout or differ between machines. Do not assume that an external linked dependency is included, portable, or represented completely in a cache key. Review synchronization diagnostics for unsupported links rather than bypassing mirror safety checks.

Mirroring requires disk space for project content and editor-generated data. A copy-on-write clone may be available on one filesystem and a full copy on another. Pool size multiplies the space and potential import work; six configured mirrors do not imply six simultaneous editors.

Clean tracked source-file modification times may be normalized to their last commit so identical content does not trigger repeated imports across worktrees. Contents are unchanged; tools that use mtimes as workflow signals can still observe this mutation.

Prelaunch verification checks the source tree and the synced inputs again and retries on observed changes. Verification scans the checkout sequentially. An external writer can still race the final scan, so keep inputs stable when repeatable test evidence matters.

`kit-csproj` needs compatible Unity-generated projects to create missing ones. It can omit non-source `None` items such as assets. Regenerate in Unity after changes to packages, compiler settings or plug-ins. See the [mirror regression check](../CONTRIBUTING.md#compare-kit-csproj-with-unity).

`kit-asm fix`, reference/using operations with `--apply`, `kit-csproj`, and `kit-sub` edit project files. Review changes and retain version-control backups. For `kit-sub` and `kit-csproj`, ordinary single-link POSIX targets use a same-directory replacement after a version check. Windows files and hard links are updated in place to preserve their access rules or link identity. An interrupted in-place write can leave partial content. A concurrent external writer can still race the last version check.

Assembly edits are compiled for verification and unverified edits are restored, but compilation cannot prove runtime correctness or project-specific conventions.

`kit-asm compile` stops before full compilation if it cannot build the required project references. This prevents dependent assemblies from compiling against stale template DLLs. In this case, `compiled` is empty and compiler diagnostics cover only the reference builds attempted.

Structured `compile --json` diagnostics report recognized compiler error lines, not compiler crashes or failures without an `error CS...` line. File and position are null when a recognized line has no location.

`kit-asm normalize-refs string|guid --apply` changes reference representation after validating target identity, without compiling. It only edits outgoing references in branch-touched `.asmdef` files. Package references require the corresponding package cache to be available; ambiguous names/GUIDs or unresolved references fail before writing. Assemblies without a `.meta` GUID cannot be referenced in `guid` form. `.asmref` links and DLL references are not converted.

## Resource limits and stopping

`UT_MAX_EDITORS` is an editor budget, not an allocation of RAM or CPU. Other applications and editors still consume resources. Memory availability readings and swap counters differ by OS; unknown readings are not evidence that memory pressure is absent.

A pinned `UT_MIRROR` trades parallelism for a predictable target. Runs of the same source checkout also serialize shared result/state access. A waiting run can be slow without having hung; use `status` before starting another.

`kill` and timeouts should stop only the run's recorded process tree. If process ownership cannot be established, the safe response is to refuse destructive cleanup. Do not delete live lock directories to force another editor into an occupied mirror.

## Publishing validation results

Before sharing logs or journal data, remove credentials, proprietary source, personal paths, branch/project names, and private test identifiers as needed. Do not publish Unity binaries or project assets merely to make a benchmark reproducible.

Report test results, fake-editor checks, .NET-host checks, and real Unity runs separately. A result from one operating system or editor version must not be presented as validation of all native targets.
