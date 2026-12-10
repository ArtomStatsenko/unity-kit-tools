# Optional agent hooks

The tools do not need agent hooks. The scripts under `hooks/` are optional integrations for Claude Code's command/edit lifecycle; they are configured per project and run as Python processes.

Replace the Python executable and script paths in the example with absolute paths valid on your machine. On Windows, quote paths with spaces and escape backslashes in JSON, or use forward slashes. Keep local agent settings out of version control if they contain machine-specific paths.

## Hooks

| Script | Event | Behavior |
| --- | --- | --- |
| `warn-test-wrap.py` | `PreToolUse` for `Bash` | Warn about piping test output through commands that can hide its verdict/exit code, and about Bash-only `PIPESTATUS` in zsh. |
| `check-branch-name.py` | `PreToolUse` for `Bash` | Apply the project's optional branch regex to obvious local push/PR commands. |
| `csharpier-on-edit.py` | `PostToolUse` for `Edit`, `Write`, or `Bash` | Record edited `.cs` files for formatting at turn end. |
| `csharpier-on-stop.py` | `Stop` | Format the recorded files with the project's available `dotnet csharpier`. |

The event matcher describes the agent tool being observed; it does not require the kit runtime commands to use Bash.

## Branch policy is opt-in

`check-branch-name.py` has no built-in repository branch convention. Set `KIT_BRANCH_PATTERN` in the hook process environment to the regex your project uses. Leave it unset to disable the policy check.

For example, a project could allow `main` and `feature/...`; another may use a different workflow. Choose the expression from that repository's actual policy. The hook is a convenience check, not a substitute for server-side rules or review. Commands that explicitly target another checkout/repository/ref are outside the hook's local inference.

## Configuration example

Merge the `hooks` object into the project's `.claude/settings.local.json`; do not replace unrelated settings. This example only enables the output warning. Add the other scripts when their behavior fits the project.

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "python /absolute/path/to/omnikit-tools/hooks/warn-test-wrap.py",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

Use a specific virtual-environment Python executable when `python` on the agent's `PATH` is not the one used during setup. Hook payloads come from the agent as JSON on standard input; the scripts filter relevant events themselves.

## Formatting notes

The CSharpier hooks need the .NET CLI and CSharpier installed/configured in the target project. They record paths in temporary session state and can edit the recorded source files when the agent turn ends. Each project is formatted separately using its nearest tool manifest or repository root. Failed formatting stays queued for the next Stop, and edits recorded during formatting stay queued. Session databases and lock files remain after processing; on POSIX their temporary directory is restricted to the current user. On Windows protection depends on the temporary directory ACL; old queues in the shared temporary directory are not imported because their ownership cannot be trusted. `kit-sub --dry-run` is ignored. The shell hook recognizes direct `kit-sub` commands, not arbitrary scripts. Review formatter changes before committing, and do not enable them if another formatter already owns the same event.

## Migration from shell hooks

Earlier private builds used `.sh` hook paths. Update existing agent settings to the `.py` paths and explicit Python commands above; the removed shell filenames are not compatibility launchers. Project-local settings are not rewritten automatically. Branch checks now require an explicit `KIT_BRANCH_PATTERN` instead of an inherited repository policy.
