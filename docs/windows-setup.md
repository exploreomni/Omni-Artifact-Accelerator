# Windows setup (preview)

Use this path for a local Windows 11 x64 workspace, a standard user account, a fixed NTFS drive and an existing approved 64-bit x64 Python 3.9 or later. An existing checkout or approved complete repository copy is sufficient. Git is needed only if you choose to clone. The preview uses native Windows Python and PowerShell 5.1 or 7. Source checks have been run on macOS. End-to-end operation on Windows still needs verification.

## Retry an interrupted migration without installing software

Open the workspace that already contains the accelerator copies and use this prompt:

> Use the local Data Model Accelerator and Omni Artifact Accelerator. Nothing can be installed. Reuse my saved interview answers, model decisions, original captures and SQL files. Check the Windows workspace, resume the last recorded stage, and tell me which specific operation needs attention if you get blocked.

The agent checks each selected copy. For DMA, run its read-only `guided_workflow.py workspace-check` first. If the selected copy does not recognize that command, the fix is absent from that copy. Preserve it and any project state, and report which revision is needed. For a failed first start with saved answers and no committed state, use the matching DMA copy's `start --repo SOURCE --run NEW_RUN --answers ANSWERS`. For existing state or a recoverable revision, use `resume --run EXISTING_RUN`. For OAA, use the workspace check below and its existing project or DMA continuation. Read source captures where they are and verify recorded digests before requesting new data. A standalone SQL file without a query or state binding can still be inventoried as supplied evidence.

## Open a workspace and start a chat

1. Create an empty local folder and open it in your coding assistant. If your Documents or Desktop folder is synchronized or redirected, choose an ordinary local folder for this preview.
2. Clone the preview revision supplied by your maintainer into a subfolder named `Omni-Artifact-Accelerator`. If you already have that checkout, open the folder containing it. Keep the project beside the checkout.
3. Paste the same message as on Mac:

   > Read `Omni-Artifact-Accelerator/AGENTS.md` and use the accelerator in that folder. Help me get started.

For example, to create the parent folder in PowerShell:

```powershell
$workspace = Join-Path $env:LOCALAPPDATA 'OmniWork'
New-Item -ItemType Directory -Force -Path $workspace | Out-Null
Set-Location -LiteralPath $workspace
```

For a published preview revision, let your assistant clone the repository and select the supplied commit in that new checkout. The equivalent PowerShell steps are:

```powershell
git clone https://github.com/exploreomni/Omni-Artifact-Accelerator.git
$previewRevision = Read-Host 'Paste the full Windows preview commit supplied by the maintainer'
git -C Omni-Artifact-Accelerator switch --detach $previewRevision
git -C Omni-Artifact-Accelerator rev-parse HEAD
```

Confirm the printed revision matches the one you selected, then open the parent folder in your assistant.

The assistant should confirm the checkout, use your stated migration or net-new goal, and run the workspace check below. A local checkout can be used directly. WSL, copying global skills and installing another CLI are unnecessary for this setup.

For a new 1:1 Sigma analysis use the [same starter request](../README.md#try-a-small-sigma-migration) and [migration assessment](../skills/omni-artifact-accelerator/references/migration-routing.md) in Claude Code, Cursor or Codex. A local workbook candidate can be prepared without a native write. Verify live transport capability independently. A discovered importer does not replace the selected workflow.

## What the assistant checks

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
| Existing Omni MCP or CLI | Discover an operation-specific host MCP tool or existing Windows CLI. A declared route still needs identity and access checks. Host-managed read access can support authorized discovery. |
| Windows CLI release | Existing executable inspection and release planning are available. For a separately approved, pinned binary, a scoped version preview prepares the exact host action. Packaged installation and tenant transport require further Windows qualification. [CLI setup](../skills/omni-artifact-accelerator/references/omni-cli-setup.md) |
| Native create, update, publication, installed-skill activation and local visual MCP server | Outside this Windows preview. Record the missing operation and retain the candidate for authorized continuation. The host's Omni connector and the optional local visual MCP server are separate tools. |

## Recovery

If there is no usable interpreter, private local workspace or supported operation, continue the interview and reconcile already approved evidence in the agent. Record the specific missing capability and keep runtime-dependent gates pending. Retain the original brief, source evidence and last recorded stage. The assistant can continue permitted read-only discovery. Stop dependent builds and native writes. Avoid generating an alternative App outside the journal or asking the tester to publish a diagnostic App and paste logs.

Windows `init` prepares project files in a private `.oaa-init-*` directory, moves them to the requested name in one step, then records the conversation selection policy against the final path. On a healthy new project, `stage-status` reports `status: incomplete` and `next_stage: access` and exits with code 1 because access evidence is still due. When conversation evidence was requested, it also reports `selection_policy: conversation-evidence-v1`.

- **Stopped before the move.** Inspect the staging path printed by `init`. Keep it for recovery. Retry at an unused project name.
- **Stopped after creating the final directory.** Run `stage-status --project PROJECT`. If the requested policy is already recorded, resume there. If the journal is valid and the policy event is absent, use `stage-record` before any other stage. Supply `stage=selection_policy`, `selection_policy=conversation-evidence-v1`, the current `tail_sha256` as `expected_tail_sha256`, and `evidence.policy_decision=evidence/selection-policy.json`. Read the status again before continuing.
- **An earlier version recorded a temporary path.** If the first status is invalid and the journal's `engagement` points to a former `.oaa-init-*` directory, keep that project intact. Use the fixed checkout to initialize a fresh sibling project and reuse the original source captures through the normal intake. The old journal stays bound to the path where its events were recorded.

Switching machines, changing a checkout in place, or downgrading an upgraded journal requires separate review. [Project continuity](HOW_TO.md#resume-a-project-on-its-original-version)

## Preview qualification

On a Windows 11 x64 test machine with a local NTFS temporary directory, a maintainer can run `py -3 -I -S -B tests/test_windows_files.py -v` from the preview checkout. This exercises real ACLs, simultaneous processes, file replacement, junction handling and resume in a new interpreter. Record the test results and investigate any skipped checks before promoting Windows support. The platform routing and interrupted setup checks run separately with `py -3 -I -S -B scripts/validate_source.py --case workspace-setup`.
