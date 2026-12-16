# Windows setup (preview)

Use this path for a local Windows 11 x64 workspace, a standard user account, a fixed NTFS drive and an existing approved 64-bit x64 Python 3.9 or later. An existing checkout or approved complete repository copy is sufficient. Git is needed only if you choose to clone. The preview uses native Windows Python and PowerShell 5.1 or 7. Source checks have been run on macOS. End-to-end operation on Windows still needs verification.

## Retry an interrupted migration without installing software

Open the workspace that already contains the accelerator copies and use this prompt:

> Use the local Data Model Accelerator and Omni Artifact Accelerator. Nothing can be installed. Reuse my saved interview answers, model decisions, original captures and SQL files. Check the Windows workspace, resume the last recorded stage, and tell me which specific operation needs attention if you get blocked.

The agent checks each selected copy. For DMA, run its read-only `guided_workflow.py workspace-check` first. If the selected copy does not recognize that command, the fix is absent from that copy. Preserve it and any project state, and report which revision is needed. For a failed first start with saved answers and no committed state, use the matching DMA copy's `start --repo SOURCE --run NEW_RUN --answers ANSWERS`. For existing state or a recoverable revision, use `resume --run EXISTING_RUN`. For OAA, use the workspace check below and its existing project or DMA continuation. Read source captures where they are and verify recorded digests before requesting new data. A standalone SQL file without a query or state binding can still be inventoried as supplied evidence.

## Open a workspace and start a chat

1. Open your workspace in Claude Code, Codex or Cursor. Use the same [quick start](../README.md#quick-start) as on Mac. An approved local copy works without a global install.
2. Say **Start Omni** or state your goal. The assistant checks the selected copies together for migrations and refactors. A sample tour needs no connection.
3. Continue from the next decision. The assistant checks the requested operations up front. It can select an approved local work folder if Desktop is synced. Existing projects keep their original location, decisions and copies.

For a new 1:1 Sigma analysis use the [same starter request](../README.md#try-a-small-sigma-migration) and [migration assessment](../skills/omni-artifact-accelerator/references/migration-routing.md) in Claude Code, Cursor or Codex. A local workbook candidate can be prepared without a native write. Verify live transport capability independently. A discovered importer does not replace the selected workflow.

## What the assistant checks

Follow [Start Omni](../skills/omni-artifact-accelerator/references/start-omni.md) first. The commands below are for assistant diagnostics. Use the approved local parent for `$workspace` and adjust the checkout location if it differs.

Run the helper from the checkout. In PowerShell, use `Get-Command py,python -ErrorAction SilentlyContinue` to locate installed interpreters. Use the approved local Python for this workspace. For a Windows Python launcher the equivalent PowerShell command is:

```powershell
Set-Location -LiteralPath (Join-Path $workspace 'Omni-Artifact-Accelerator')
py -3 -I -S -B skills/omni-artifact-accelerator/scripts/analyst_project.py workspace-setup --workspace "$workspace"
```

The result reports the interpreter platform, the local workflow and the connection separately. An assistant with access to an Omni MCP registry passes the observed tool name with `--mcp-tool` or records an inventory with no matching tool using `--mcp-checked`. A user-selected CLI, API or offline route can be supplied with `--route`. The setup check reads existing configuration and filesystem capabilities. It creates no project and has no publication authority. If Python is unavailable, continue the interview and explain which prerequisite is missing before proposing any installation.

| Operation | Windows preview scope |
| --- | --- |
| Local onboarding, project creation, journal, and resume | Implemented for private single-user projects on local NTFS. The assistant uses the existing `init`, `run-start`, `stage-status` and other stage commands in the selected checkout. Native behavior is pending verification. |
| Migration and net-new design | Preserve migrations use one source-matched specification. Redesign and net-new work retain three choices. Local controls, assembly and review use the same contracts as Mac. Domo Pro Code planning accepts supplied original files. Live source connectors and individual importers have separate qualification. |
| Reviewed Looker files and DMA handoffs | The preview supports checking retained Looker evidence, offline SQL planning and packaging, and local DMA continuation with the matched accelerator versions. Keep the source and packet digests. Live Looker capture, other importers and restricted-user verification have separate requirements. |
| Saved BI inputs | Use the local translator for retained evidence and supported attachments. A source requiring an optional parser still needs the approved runtime. Live capture is a separate operation. |
| App and Report preparation | Freeze and review local App requests and prepare Reports Beta evidence. Native writes remain separate. |
| Dashboard proof | Check saved evidence locally for standalone projects and DMA returns. The offline check does not execute queries or publish. |
| Existing Omni MCP or CLI | Discover an operation-specific host MCP tool or existing Windows CLI. A declared route still needs identity and access checks. Host-managed read access can support authorized discovery. |
| Windows CLI release | Existing executable inspection and release planning are available. For a separately approved, pinned binary, a scoped version preview prepares the exact host action. Packaged installation and tenant transport require further Windows qualification. [CLI setup](../skills/omni-artifact-accelerator/references/omni-cli-setup.md) |
| Connected capture | Keep the selected read-only method and source. The source adapter checks its own permission and local storage. An unavailable connector leaves capture pending. Never switch to BI Importer or silently replace a requested read with a file. |
| Local visual MCP | Launch the reviewed bridge with the approved Python and `-I -S -B` against a private project. This local process is separate from the host's Omni connector. Render checks require a qualified renderer and any required time-zone data. |
| Dashboard and App delivery | A trusted operator host must supply the managed adapter. Draft, creation, update and publication retain separate approval and readback checks. If the outcome is uncertain, reconcile the recorded attempt before any retry. Keep the reviewed candidate when a host is missing. |
| Installation | The installer can compare a local copy. Skill activation, approved CLI installation and live operation each need their own host decision. |

See the [paired release and recovery guide](windows-parity-tests.md) for required evidence, including both PowerShell versions and supervised sessions. A preview test is never production approval.

## Recovery

If there is no usable interpreter, private local workspace or supported operation, continue the interview and reconcile already approved evidence in the agent. Record the specific missing capability and keep runtime-dependent gates pending. Retain the original brief, source evidence and last recorded stage. The assistant can continue permitted read-only discovery. Stop dependent builds and native writes. Avoid generating an alternative App outside the journal or asking the tester to publish a diagnostic App and paste logs.

Windows `init` prepares project files in a private `.oaa-init-*` directory, moves them to the requested name in one step, then records the conversation selection policy against the final path. On a healthy new project, `stage-status` reports `status: incomplete` and `next_stage: access` and exits with code 1 because access evidence is still due. When conversation evidence was requested, it also reports `selection_policy: conversation-evidence-v1`.

- **Stopped before the move.** Inspect the staging path printed by `init`. Keep it for recovery. Retry at an unused project name.
- **Stopped after creating the final directory.** Run `stage-status --project PROJECT`. If the requested policy is already recorded, resume there. If the journal is valid and the policy event is absent, use `stage-record` before any other stage. Supply `stage=selection_policy`, `selection_policy=conversation-evidence-v1`, the current `tail_sha256` as `expected_tail_sha256`, and `evidence.policy_decision=evidence/selection-policy.json`. Read the status again before continuing.
- **An earlier version recorded a temporary path.** If the first status is invalid and the journal's `engagement` points to a former `.oaa-init-*` directory, keep that project intact. Use the fixed checkout to initialize a fresh sibling project and reuse the original source captures through the normal intake. The old journal stays bound to the path where its events were recorded.

Switching machines, changing a checkout in place, or downgrading an upgraded journal requires separate review. [Project continuity](HOW_TO.md#resume-a-project-on-its-original-version)

## Preview qualification

For a paired rehearsal and the Windows 11 test with both repositories, follow the [offline parity checks](windows-parity-tests.md).

On a Windows 11 x64 test machine with a local NTFS temporary directory, a maintainer can run `py -3 -I -S -B tests/test_windows_files.py -v` from the preview checkout. This exercises real ACLs, simultaneous processes, file replacement, junction handling and resume in a new interpreter. Record the test results and investigate any skipped checks before promoting Windows support. The platform routing and interrupted setup checks run separately with `py -3 -I -S -B scripts/validate_source.py --case workspace-setup`.
