# Using Unity Kit Tools from an agent

Run project commands with the Unity checkout root as the working directory. Start with the installed command's standalone `--capabilities`. It works outside a project and returns its usage, prerequisites, actions and supported JSON invocations in `machine_output`.

## Select the evidence you need

| Task | Invocation | Read from the result |
| --- | --- | --- |
| Plan the branch's EditMode checks | `kit-test --plan --json` | Estimated test count (`counts.estimated_tests`, nullable), selected assemblies and routes, cache candidates, exclusions and first-wave Unity work. Planning requires an imported compiler template. |
| Run the branch's tests | `kit-test --timeout 600 --json` | Process exit and counts for .NET, Unity, failures, skips and cache reuse. Add `--no-cache` for current execution evidence. |
| Group focused checks with project exclusions | `kit-test InventoryTests CheckoutTests --json` | Supply independent name patterns together so the runner can batch their Unity work. |
| Run independent named Unity cases together | `kit-unity EditMode --exact Company.Tests.Inventory.Adds --exact Company.Tests.Inventory.Removes --timeout 600 --json` | Pass one `--exact` per full name to share a single editor launch. Check the XML names, counts and suite result. Positional names are regular expressions. |
| Inspect a failed mixed run | `kit-test --report --json` | Test and fixture messages, stacks, compiler diagnostics or a broken runner. An empty report describes the saved failure list. Retain the original run's exit code. |
| Inspect a failed direct run | `kit-unity report EditMode --json` or `kit-unity log EditMode --errors --json` | Recorded NUnit failures or compiler diagnostics for that platform. |
| Check whether a runner is busy | `kit-test status --json` or `kit-unity status --json` | Exit 0 means idle, 1 means active. A pool snapshot can also return 2 for a stuck lock or a possibly hung run. |
| Inspect or change persistent exclusions | `kit-test ignore --json`, `kit-test ignore NAME -r REASON --json` | Entries with reasons and the change count. The second command edits the project ignore file. |
| Preview an editor invocation | `kit-unity PlayMode --exact NAME --dry-run --json` | Unity argument array and the exact names that the real run would write to its ordered list. |
| Await an active run | `kit-unity status --wait --json` | The checkout’s final summary and exit code. |
| Manage mirrors or stop a run | `kit-unity pool 2 --json`, `kit-unity kill --json`, `kit-test kill --json` | Pool paths and per-mirror or runner status. These commands change state. |
| Inspect a source edit | `kit-sub --dry-run --json FILE OLD NEW` | Per-pair match counts. Pass each literal as a separate argument. To apply, repeat the command without the preview flags. |
| Inspect generated project changes | `kit-csproj --dry-run --json NAME` | New projects have `created: true`. Top-level `solution_added` lists projects to register. Missing or conflicting templates return exit code 1 and a top-level `error` before writes. Source paths in `added` and `removed`, assembly names in `references_added` and `references_removed` when references change, and the reason for each skipped project. |
| Check and compile a branch | `kit-asm check --base REF --json`, `kit-asm compile --base REF --json` | Findings, compiled assemblies, errors and missing compiler response files. A partial compile returns 1 and `status=incomplete`. |
| Inspect assembly-reference changes | `kit-asm normalize-refs guid --base REF --json` | Each affected file and its old/new reference values. Add `--apply` to write that conversion. |
| Check the open editor after an edit | `kit-wait mark --json`, then edit, then `kit-wait --timeout 60 --json` | Compile outcome, timeout or compiler errors. For independent readers of the same log, pass the returned byte offset with `--from`. |

`kit-test` honors the shared `$GIT_COMMON_DIR/info/kit-test-ignore`; direct `kit-unity` runs do not read it. A first learning run can use both engines. In the mixed runner, a cached case and a provisional .NET result have separate counters. With `--net`, inspect `unity_tail` for tests that still need Unity.

## Read the result

For live test runs, `kit-test --json --progress=jsonl` writes newline-delimited events to stderr and the final result to stdout. Read both streams concurrently. Each event has `schema_version`, `event` and `elapsed_sec`. The stream begins with `started` and ends with `finished` and its `exit_code`. During execution, `progress` carries .NET batch counters and active Unity wave names, `batch_finished` identifies a completed assembly, and `unity_started` / `unity_finished` identify wave transitions. Diagnostic lines appear as `log` events. Using `--progress=jsonl` alone keeps the human-readable result on stdout.

For assembly analysis, `kit-asm check --json --progress=jsonl` uses the same two streams. The `progress` events name the current phase and include `done` and `total` when known. A `heartbeat` reports elapsed time during long phases. This also works with `compile` and other assembly commands. Progress streaming disables interactive edit prompts.

JSON documents use `schema_version`, `tool`, `action` and `exit_code`. Keep stdout and stderr separate. For a completed operation, parse stdout even if the exit code is nonzero. Some input or setup errors exit with diagnostics before a document is available. Missing counts mean the runner did not produce accounting for this invocation.

```python
import json
import subprocess

args = ["kit-unity", "EditMode", "--exact", full_test_name, "--timeout", "600", "--json"]
run = subprocess.run(args, cwd=project_root, capture_output=True, encoding="utf-8")
if not run.stdout.strip():
    raise RuntimeError(f"kit-unity exited {run.returncode}: {run.stderr}")
result = json.loads(run.stdout)
if result["schema_version"] != 1 or result["exit_code"] != run.returncode:
    raise RuntimeError("Unexpected kit-unity result")
```

For a test run, exit 2 means failure, 4 means an empty or unmatched selection, and 5 means timeout. Direct Unity also uses 3 for unusable results or an unexpected editor exit. Interpret status and report exits using the corresponding action's help.
