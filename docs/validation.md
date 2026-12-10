# Native runtime validation

The [November 24 repository audit](validation/2026-11-24-audit.md#repository-wide-follow-up) covers the current agent CLI, macOS and Linux checks, PlayMode, and the thousand-case fixture. The November 12 results below refer to the earlier revision.

This report records a local smoke test of the native refactor on 2026-11-12. It uses a new, minimal Unity project created under a temporary directory, with no private project source or redistributed Unity assets. It is runtime evidence for this environment, not a cross-platform certification or a controlled speed benchmark.

## Environment

| Component | Value |
| --- | --- |
| OS | macOS 27.0.1, arm64; Darwin 27.0.0 |
| CPU / RAM | Apple M2 Pro, 12 logical CPUs, 16 GiB RAM |
| Python | 3.15.2, virtual environment |
| psutil | 7.2.2 |
| .NET SDK | 8.0.133 |
| Unity | 6000.3.21f1, native installed editor |
| Test package | `com.unity.test-framework` 1.6.0 |
| Editor budget | `UT_MAX_EDITORS=1` |
| Source / mirror / cache | Separate temporary project, pinned temporary sibling mirror, isolated `KIT_CACHE_DIR` |

The fixture and the tools were local working trees during validation. Existing project editors and user checkouts were not controlled or modified. Shared tool-learning state was isolated through `KIT_CACHE_DIR`; the operating system's disk cache, installed editor, package-download cache, and .NET SDK were not reset.

## Generic fixture

The fixture had no required project namespace or special source folder:

```text
Assets/
  Runtime/
    Example.Runtime.asmdef
    Calculator.cs
  Tests/
    Example.Tests.asmdef
    CalculatorTests.cs
Packages/
  manifest.json
ProjectSettings/
  ProjectVersion.txt
```

The runtime assembly was named `Example.Runtime`; the Editor test assembly was `Example.Tests`, referenced the runtime assembly, and used `optionalUnityReferences: ["TestAssemblies"]`. The code namespace was `Acme.Example`.

```csharp
namespace Acme.Example
{
    public static class Calculator
    {
        public static int Add(int a, int b) => a + b;
    }
}
```

The single NUnit test asserted that `Calculator.Add(2, 3)` equals 5. After the first import, Unity's generated `Packages/packages-lock.json` was copied from this temporary mirror into the temporary source checkout so the source and compiler template had identical resolved package inputs.

[Test Framework 1.6.0 documentation](https://docs.unity3d.com/Packages/com.unity.test-framework@1.6/manual/index.html) identifies the public test package used here. Editor binaries, package caches, generated libraries, and raw licensing logs are not included in this repository.

## Observed results

Elapsed times below were measured around each command with Python's monotonic clock. They include process startup and wrapper work. XML durations are NUnit's own test duration; they are not interchangeable with wall time.

| Scenario | Command | Exit | Observed result | Wall time |
| --- | --- | --- | --- | --- |
| First mirror import and direct pass | `kit-unity EditMode --all --timeout 240 --progress` | 0 | XML: 1 passed, 0 failed, 0 skipped | 13.285 s |
| Deliberate assertion failure | `kit-unity EditMode --all --timeout 120` | 2 | XML: 0 passed, 1 failed, 0 skipped | 4.564 s |
| Generic assembly plan | `kit-test --plan --all` | 0 | Discovered one EditMode test assembly; planned initial Unity learning; no tests executed | 0.163 s |
| Initial mixed learning | `kit-test --all --no-cache --timeout 240` | 0 | Final verdict: 1 passed in Unity; .NET host also built and passed the fixture while learning | 9.080 s |
| Learned .NET route | `kit-test --all --no-cache --timeout 120` | 0 | Final verdict: 1 passed on .NET; no Unity run | 0.419 s |
| Normal repeated run | `kit-test --all --timeout 120` | 0 | Cached assembly was selected for the cache-check sample and actually reran: 1 passed on .NET | 0.417 s |
| Final timing-precision follow-up | `kit-test --all --no-cache --timeout 120` | 0 | Current native source: 1 passed on .NET; fractional journal durations retained | 0.423 s |

The deliberate-failure scenario changed the assertion's expected value from 5 to 6, producing `Expected: 6 But was: 5`. The source was restored before the later `kit-test` runs. The passing direct-run XML recorded approximately 0.017 s of test time; the deliberately failing XML recorded approximately 0.020 s.

These scenarios validate different behaviors and cache states. Their durations must not be turned into a speedup percentage: the first includes a fresh mirror import, one intentionally fails, the learning run executes additional qualification work, and later runs execute a tiny fixture on .NET.

## Journal inspection

The four completed `kit-test` executions produced four schema-version-2 records under the isolated per-project cache directory. Each recorded `code: 0`, `cached: 0`, and `flaky: 0`. The learning record included one `unity_runs` entry with synchronization, wrapper, editor, and test durations; the later .NET-only routed executions had no Unity-run entries.

The normal repeated run reported a previously cached assembly, but it was rerun as the cache-check sample because the fixture contains only one test assembly. Its journal correctly did not count that sampled assembly as a skipped cached verdict.

The final follow-up used the current native source after UTF-8 and journal-precision corrections. It recorded `total_sec: 0.284`, `plan_sec: 0.05`, and `net_sec: 0.232`, with `unity_sec: 0`, `code: 0`, and a dirty-working-tree tool revision marker. The external process duration was 0.423 s; journal timing starts inside the Python runner and therefore excludes some interpreter/import startup.

The earlier subsecond runs were recorded before the precision correction and had integer-rounded journal durations. Current phase timing retains three decimal places; external monotonic timing remains appropriate when comparing complete process startup costs. See [metrics and benchmark semantics](metrics.md) before aggregating records or comparing runs.

## Scope of evidence

Verified here: a real installed editor starts through the new Python runner; a generic folder/namespace and assembly reference work; a passing test yields a green verdict; a deliberate test failure yields exit 2; `kit-test` finds the generic assembly, builds/runs the .NET host, learns its route, and produces isolated journal records.

Not verified by this fixture: a real editor on Windows or Linux, other Unity versions, PlayMode, graphics/audio/native-plugin behavior, a large project's coverage, external asset dependencies, concurrent editors, or comparative throughput. Native self-checks cover additional tool behavior separately, but are not substitutes for those editor runs.

## Native CI matrix

The original Native checks run passed all six jobs for source revision `679f257`:

| Native runner | Python | Self-check scripts | NUnit host |
| --- | --- | --- | --- |
| Windows | 3.11 | 20 successful exits | Executed successfully |
| Windows | 3.12 | 20 successful exits | Executed successfully |
| Linux | 3.11 | 20 successful exits | Executed successfully |
| Linux | 3.12 | 20 successful exits | Executed successfully |
| macOS | 3.11 | 20 successful exits | Executed successfully |
| macOS | 3.12 | 20 successful exits | Executed successfully |

The jobs installed the package and exercised native console entry points outside the checkout, fake-editor lifecycle/synchronization, process cancellation, generic assembly discovery, project isolation, UTF-8 handling, and the real .NET/NUnit host. The pinned NUnit DLL was fetched into a temporary directory and verified by SHA256; no Unity editor or downloaded binary was committed. The Cecil-dependent host subcheck was explicitly skipped without an editor in CI; it is separate from the executed NUnit host tests.

This records portability checks, not Unity editor execution on Windows/Linux or a performance benchmark. The local real-editor evidence above remains macOS-specific. Later revisions are checked by the same workflow; inspect the run attached to the exact revision being reviewed.

## Reusable real-editor smoke runner

The [portable runner](real-unity-smoke.md) reproduces the direct passing test, intentional failure, initial learning, and learned .NET route in its own temporary project. It requires an already activated Unity 6000.3.21f1 editor; a missing .NET 8 SDK produces a blocked report rather than a complete pass.

A fresh wheel installed outside the source checkout passed all four phases on the macOS environment above on 2026-11-12. The [sanitized report](validation/macos-smoke-2026-11-12.json) records direct pass in 11.292 s, intentional failure in 3.534 s, learning in 8.861 s, and the learned .NET route in 0.475 s. These are individual smoke-test observations, not a controlled before/after comparison. All temporary project data was removed after the successful run.

The wheel contains the native source candidate including the log-rotation verdict fix. Its package version is 0.1.0; that version alone does not identify a unique source revision. A distributed validation bundle must include the source revision and wheel/script SHA256 values in its manifest. The report deliberately omits executable/project paths, raw command output, and licensing details.

No real-editor Windows/Linux report has been received yet. Native CI jobs exercise the installed tools and .NET host, not an installed Unity editor on those systems.
