# Metrics, statistics, and benchmarks

The tools record operational timings and counts. They do not currently publish a reproducible real-Unity speedup baseline. Scheduler constants in the source are estimates used to choose work, not performance guarantees for another machine or project.

## Read your run statistics

`kit-test` appends completed normal or `--unity` runs to `~/.cache/kit-test/<project-key>/runs.jsonl`. Each line is one JSON record. Planning, report/status inspection, and .NET-only runs do not provide the same complete journal record; an interrupted process may leave no final line.

From the tools repository, summarize a journal with the read-only helper:

```text
python scripts/kit-stats.py path/to/runs.jsonl
```

Use the journal from the relevant machine. Keep unrelated scopes and execution modes separate: a short retry, full suite, cached run, and cold import are different workloads. A malformed or incomplete record must not silently become a successful run.

The helper prints JSON grouped by `scope`, `platform`, `tool_revision`, and `project` so different scopes, operating systems, and tool revisions are not pooled together. Each group has `runs`, `failed`, and `unknown_exit` counts. Available numeric fields (`total_sec`, `plan_sec`, `net_sec`, `unity_sec`, `cached`, and `flaky`) have their own `samples`, `median`, `min`, and `max`; missing values are not filled with zeros. Negative, non-finite, and non-numeric observations are excluded from numeric summaries.

This is useful for sample count, elapsed-time distribution, nonzero outcomes, cache reuse, and available phase timings. It cannot infer a valid before/after comparison from mixed historical runs. The grouping does not identify project revision or cold/warm cache state, so keep those separate in your experiment. The `installed:<package-version>` fallback does not distinguish locally rebuilt wheels with the same version.

## Journal fields

Durations are seconds unless stated otherwise. Optional fields can be absent when their phase did not run or its output could not be parsed. Absence is unknown/not recorded, not zero.

| Field | Meaning |
| --- | --- |
| `schema_version` | Journal schema revision. New portable records use version 2; older records can omit this field. |
| `platform` | Python platform identifier for the machine that produced the record. |
| `python` | Python runtime version, where recorded. |
| `tool_revision` | Tools Git revision, or `installed:<package-version>` for an installed distribution without its source checkout. Record the installed package version and project revision separately for benchmarks. |
| `at` | Unix timestamp at process start, in seconds. |
| `project` | Hash of the canonical main checkout path; worktrees share it, unrelated repositories do not. |
| `scope` | Human-readable selection label. It can contain project/test identifiers. |
| `total_sec` | Elapsed time from the internal runner clock to completion; excludes interpreter startup and earlier imports. Use external monotonic wall time for end-to-end command comparisons. |
| `plan_sec` | Elapsed time before the first scheduled test/build work; includes setup/planning. |
| `net_sec` | Duration of the .NET build/test graph, which can overlap Unity. |
| `unity_sec` | Outer span from the earliest Unity-wrapper start to the latest end; includes gaps/waits between those starts/ends. |
| `mirrors` | Planned Unity slot count when Unity work exists; not a guarantee that all slots ran simultaneously. |
| `unity_runs` | Optional array of per-Unity-run timing records. |
| `cached` | Number of selected test assemblies served by verdict reuse, not a number of test cases. |
| `flaky` | Count of cases classified flaky by the retry rule in this run. |
| `code` | Overall command exit code. Missing code is not evidence of success. |
| `pressure` | Normalized memory severity: 1 normal, 2 warning below 20% available, 4 critical below 10%. |
| `available` | Available host memory as a percentage of total memory. |
| `swapouts` | Swap-out counter increase during the run; nullable when unsupported. |
| `swap_unit` | Unit of `swapouts`; version 2 uses bytes. |

Each `unity_runs` entry contains:

| Field | Meaning |
| --- | --- |
| `run` | Run identifier within the enclosing invocation. |
| `sec` | Wrapper elapsed time, including waiting/synchronization and editor work. |
| `sync_sec` | Synchronization time parsed from the wrapper's sync report, when available. |
| `unity_sec` | Time spent in that Unity invocation, from its summary. |
| `tests_sec` | NUnit's test-run duration from results XML, when available. |

These timings are nested and can overlap. Do not add `total_sec`, `net_sec`, outer `unity_sec`, or the per-run spans to obtain elapsed time. With parallel editors, summing their durations measures work across processes rather than wall time. `tests_sec` is not the time a human waited for the command.

Version 2 uses `psutil` memory readings and a byte-based swap-out counter. Windows records use `null` for the unsupported swap-out metric, rather than presenting zero as a measured absence of swapping. Pressure is derived from available-memory thresholds; it is not the operating system's own pressure signal.

Older macOS records used the native pressure levels and swap-out page counts without a schema/unit field. Do not aggregate their swap counters with version 2 byte values. Preserve raw records and treat missing/unavailable readings as unknown.

### Synthetic schema example

This shortened record illustrates shape only. It is not a benchmark, a recorded project result, or a claim of acceleration:

```json
{"schema_version": 2, "platform": "example", "at": 0, "scope": "example", "total_sec": 12, "plan_sec": 1, "net_sec": 7, "unity_sec": 10, "mirrors": 1, "unity_runs": [{"run": "1.1", "sec": 10, "sync_sec": 1, "unity_sec": 8, "tests_sec": 2}], "cached": 0, "flaky": 0, "code": 0}
```

## Counts and verdicts

The final `kit-test` summary distinguishes passed-on-.NET, passed-in-Unity, cached, failed, skipped, flaky, lost, and provisional .NET results. A cached count is not current execution; a provisional result is not a confirmed Unity pass. An exit code and the selected/accounted test counts must accompany timing data.

The journal is an operational timing record, not a durable test-results database. Use the result XML, failure report, and logs in `Library/kit-test/` or the mirror for individual test evidence. Later runs can replace checkout-local artifacts, so preserve the relevant sanitized files when publishing a comparison.

## Scheduling estimates

The planner uses observed catalog durations together with fixed overhead estimates. Constants such as editor startup cost, regex-filter overhead, and per-test dispatch cost influence whether it chooses whole assemblies, exact names, prefixes, or additional slots.

Those constants were tuned from development observations without a public controlled dataset. Hardware, editor version, project size, filter length, import state, antivirus, filesystem, and memory pressure can change the result. A displayed expected time is an estimate. Measure your workload before raising the editor cap or asserting a percentage gain.

## Benchmark state

Distinguish these states in any result:

| State | What it includes |
| --- | --- |
| Cold project/mirror | Fresh project copy and mirror with no imported `Library`; includes package resolution/import work. |
| Warm Unity | Existing imported mirror and build artifacts. No claim that OS disk cache is cold. |
| Learned route | A prior full run has supplied Unity's catalog and the .NET qualification streak. |
| Warm .NET build | Retained `Library/kit-test/` compile outputs and valid compiler-input keys. |
| Verdict cache enabled | Assemblies may reuse old passing results, with sampled reruns. |
| `--no-cache` | Verdict reuse disabled; other state remains warm unless explicitly reset. |

A fresh checkout alone is not a clean benchmark state: worktrees can share mirrors and global caches. For a cold experiment, set `KIT_CACHE_DIR` to a fresh cache root, use fresh mirror/output directories, and record these paths; stop all runs before relocating or removing state. Never clear a live mirror or global cache used by another checkout.

## Reproducible comparison procedure

1. Record the tools commit, project commit and uncommitted changes, OS/architecture, Python/.NET/Unity versions, CPU, RAM, filesystem, and relevant `UT_*`, `GT_*`, `JOBS`, and `KIT_BASE` overrides. Note background editors, antivirus, package/network access, and graphics/headless settings.
2. Fix the exact test scope and exclusions. Save a direct Unity reference run and its XML. Record failed/skipped case counts; a faster run with missing tests is not an improvement.
3. Decide whether imports, learning, compilation, or verdict reuse are part of the question. Label cold runs separately; do not discard their setup cost while calling the result cold.
4. For warm routing comparisons, prepare equivalent imported mirrors and allow the learned route to settle first. Run each variant at least five times, alternating their order. Keep setup runs separate from the measured sample.
5. Save each command, exit code, journal line, selected/accounted counts, and sanitized result XML. Summarize sample count, median, minimum/maximum or a percentile with enough samples, and unsuccessful runs. Report exclusions rather than quietly dropping failures.
6. Compare elapsed medians only for equivalent scopes and states. Publish the raw sanitized measurements and calculation so the result is inspectable.

Suggested variants, from the same project root:

| Question | Command |
| --- | --- |
| Direct full Unity execution | `kit-unity EditMode --all` |
| Full Unity via runner, current execution | `kit-test --unity --all --no-cache` |
| Learned mixed route, current execution | `kit-test --all --no-cache` |
| Repeated normal run with verdict reuse | `kit-test --all` |

The route comparisons above assume no active `.kit-test-ignore` entries. Save the ignore list with benchmark evidence: assemblies containing excluded tests use Unity unless `--net` is explicit and bypass result-verdict reuse and routing learning. Direct `kit-unity` ignores this file, so apply equivalent selection explicitly before comparing counts or timings. An unchanged “ignore active” scope label alone does not establish that two runs used the same ignore entries.

Direct `kit-unity` runs do not generate `kit-test`'s journal. Measure their wall time with the same external method for every variant and retain the wrapper's Unity/test durations. For a single comparison use `speedup = baseline_median / candidate_median` or `reduction_percent = 100 * (baseline_median - candidate_median) / baseline_median`, with nonzero baseline and explicit units.

## Published performance evidence

There is no controlled, cross-platform real-Unity benchmark dataset in this repository yet. Self-check duration, a fake editor's timing, scheduler constants, and historical comments are not substitutes. Until a report following the procedure above is checked in, no universal speedup percentage or memory-saving claim is supported.

A [dated native runtime validation report](validation.md) records actual generic-project pass/fail and learned-routing checks on macOS. Its smoke-test timings are not a controlled speedup comparison.
