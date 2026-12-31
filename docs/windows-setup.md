# Windows setup (preview)

Use Windows 11 x64 with a standard account, a fixed local NTFS drive and an approved 64-bit x64 Python. A complete local copy works. Git is needed only for cloning. The assistant handles the setup checks in chat.

- **Tour and basic interview** work with Python 3.9 or later.
- **Migrations** use Python 3.12. Full model parsing needs an approved isolated environment with the reviewed parser versions. The assistant checks it before requesting credentials and asks before setting anything up.
- **Native delivery** depends on the operation and host. Review the [qualification steps](#preview-qualification) before relying on a live workflow. The preview uses native Windows Python and PowerShell 5.1 or 7.

If the assistant finds changed line endings, it offers a clean copy alongside your existing work. If a folder may be private to one app, choose an approved local folder for new work or continue offline. Leave saved projects and profiles in place.

If a folder is nested too deeply, say **Check a shorter private folder**. The assistant can check the proposed location and ask before preparing a separate copy. Keep your existing project and credentials where they are. If only temporary files need a shorter path, the assistant can retry the check in another private folder for that run.

## Retry an interrupted migration without installing software

Open the workspace that already contains the accelerator copies and use this prompt:

> Use the local Data Model Accelerator and Omni Artifact Accelerator. Nothing can be installed. Reuse my saved interview answers, model decisions, original captures and SQL files. Check the Windows workspace, resume the last recorded stage, and tell me which specific operation needs attention if you get blocked.

The agent checks each selected copy. For DMA, run its read-only `guided_workflow.py workspace-check` first. If the selected copy does not recognize that command, the fix is absent from that copy. Preserve it and any project state, and report which revision is needed. For a failed first start with saved answers and no committed state, use the matching DMA copy's `start --repo SOURCE --run NEW_RUN --answers ANSWERS`. For existing state or a recoverable revision, use `resume --run EXISTING_RUN`. For OAA, use the workspace check below and its existing project or DMA continuation. Read source captures where they are and verify recorded digests before requesting new data. A standalone SQL file without a query or state binding can still be inventoried as supplied evidence.

## Open a workspace and start a chat

1. Open your workspace in Claude Code, Codex or Cursor. Use the same [quick start](../README.md#quick-start) as on Mac. An approved local copy works without a global install.
2. Say **Start Omni** or state your goal. The assistant checks the selected copies together for migrations and refactors. A sample tour needs no connection.
3. Continue from the next decision. The assistant checks the requested operations up front. It can select an approved local work folder if Desktop is synced. Existing projects keep their original location, decisions and copies.

For a migration, use the [source guide](parser-coverage.md#choose-a-source) and [migration assessment](../skills/omni-artifact-accelerator/references/migration-routing.md). Verify live connections separately. A discovered importer does not change the selected workflow.

## What the assistant checks

Follow [Start Omni](../skills/omni-artifact-accelerator/references/start-omni.md). Answer setup questions in chat. For general connection setup, choose **Omni MCP**, **Set up Omni CLI** or **Plan without connecting**. The assistant honors a saved choice and asks before switching methods. Even if it finds MCP, you can choose the CLI. It checks that the CLI supports your task before offering an installation and asks before downloading anything. Windows CLI operations require a qualified runner. Confirm the organization, environment and read scope separately. Connection setup alone grants no access to data.

When the folder checks pass, continue the existing project or the next interview question. Browsing fields and asking a question about published data use separate read permissions. A supported, approved read on the published model works without a development branch. Model changes and branch verification retain their own checks.

**Creating or updating a draft?** Once you choose an existing document, you can also select **Use the Omni API for this draft**. With an approved private Omni user profile on a Windows 11 desktop, you can use this option without installing the CLI or setting up a separate service. Windows Hello verifies your identity on the device. Omni checks what your account can read or edit. On a supported interactive desktop, you can reuse the identity check for reads during the same task for up to ten minutes. A changed account, project, destination or new process needs a fresh check. A design choice may need independent confirmation. Review the proposed change in chat, then confirm the specific change separately through Windows Hello. Keep your PIN on your device. Nothing is published. If you cancel or access is unavailable, your work stays in place.

**Publishing an existing App?** Start Omni checks **Save draft** and **Publish App** separately. If you choose the API, you can [publish the reviewed main draft](../skills/omni-artifact-accelerator/references/start-omni.md#check-windows-app-publication) with your private Omni user profile and a fresh Windows Hello confirmation. No separate service is needed. If publishing is unavailable, you can still save a draft where supported and have an authorized editor publish in Omni.

If you choose [private API setup](../skills/omni-artifact-accelerator/references/api-setup.md), the assistant opens Notepad for you. Check the prefilled address first. If the tab is empty or the address differs, leave it unchanged and choose **The file looks different**. If you do not see the file, say **It didn’t open**. For Looker or Omni you can choose **Compare field names** without sharing your file. Once you have filled in the correct file, save it and reply **Saved**.

**Assistant diagnostics only.** Locate the approved local Python interpreter and run `analyst_project.py workspace-setup` with the selected parent as `--workspace` under isolated Python.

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
| Dashboard and App delivery | [Check draft access early](../skills/omni-artifact-accelerator/references/start-omni.md#check-a-windows-draft-before-building) through the chosen method. Open an unchanged draft on an existing document or update a named draft. Each change needs approval and a verified result. For an uncertain result, review the saved attempt before continuing. Publication remains separate. |
| Installation | The installer can compare a local copy. Skill activation, approved CLI installation and live operation each need their own host decision. |

See the [paired release and recovery guide](windows-parity-tests.md) for required evidence, including both PowerShell versions and supervised sessions. A preview test is never production approval.

## Recovery

If setup pauses a [new build](../skills/omni-artifact-accelerator/references/start-omni.md#continue-a-new-build), keep the same chat, brief and pending question. Continue planning with information already supplied. Wait for a verified workspace and a fresh access check before any live lookup. A clean copy requires approval. Resume the pending step directly, without restarting the interview or using a separate script.

For an existing project, keep the original versions, evidence and last recorded stage. Explain the missing capability and hold dependent checks, builds and writes. Do not create a replacement App outside the project or ask someone to publish a diagnostic App.

Windows `init` prepares project files in a private `.oaa-init-*` directory, moves them to the requested name in one step, then records the conversation selection policy against the final path. On a healthy new project, `stage-status` reports `status: incomplete` and `next_stage: access` and exits with code 1 because access evidence is still due. When conversation evidence was requested, it also reports `selection_policy: conversation-evidence-v1`.

- **Stopped before the move.** Inspect the staging path printed by `init`. Keep it for recovery. Retry at an unused project name.
- **Stopped after creating the final directory.** Run `stage-status --project PROJECT`. If the requested policy is already recorded, resume there. If the journal is valid and the policy event is absent, use `stage-record` before any other stage. Supply `stage=selection_policy`, `selection_policy=conversation-evidence-v1`, the current `tail_sha256` as `expected_tail_sha256`, and `evidence.policy_decision=evidence/selection-policy.json`. Read the status again before continuing.
- **An earlier version recorded a temporary path.** If the first status is invalid and the journal's `engagement` points to a former `.oaa-init-*` directory, keep that project intact. Use the fixed checkout to initialize a fresh sibling project and reuse the original source captures through the normal intake. The old journal stays bound to the path where its events were recorded.

Switching machines, changing a checkout in place, or downgrading an upgraded journal requires separate review. [Project continuity](HOW_TO.md#resume-a-project-on-its-original-version)

## Preview qualification

For a paired rehearsal and the Windows 11 test with both repositories, follow the [offline parity checks](windows-parity-tests.md).

On a Windows 11 x64 test machine with a local NTFS temporary directory, a maintainer can run `py -3 -I -S -B tests/test_windows_files.py -v` from the preview checkout. This exercises real ACLs, simultaneous processes, file replacement, junction handling and resume in a new interpreter. Record the test results and investigate any skipped checks before promoting Windows support. The platform routing and interrupted setup checks run separately with `py -3 -I -S -B scripts/validate_source.py --case workspace-setup`.

## Maintainer source checks

These are optional package maintenance diagnostics. End users can complete onboarding in chat.

1. Run `py -3 -I -S -B scripts/validate_source.py --case custom-chart-rules` and repeat with `custom-chart-render` and `dashboard-visual-native`. Without a selected runtime, the first case has 12 Python passes and one Node method pending. The render case has two Node methods pending. On native Windows, the render and visual cases also report the excluded packaged CLI methods in `platform_skips`. Check that `CustomReview.test_managed_frozen_preservation` and `VisualTest.test_managed_frozen_preview` passed. Missing equivalents, failed tests and unexpected skips fail the case.
2. If an existing Node executable is approved, append both `--node-runtime "C:\approved\node.exe"` and `--node-sha256 <reviewed-64-character-lowercase-hex-digest>`, substituting its actual canonical path and independently reviewed digest. The runner ignores Node on PATH and never installs a runtime. A mismatch or failed execution blocks the check. These original fixtures do not load third-party Vega.
3. For [complete package validation](TESTING.md), use `--full-package` with both runtime options and `--report` pointing to a new private JSON path outside the checkout. Missing runtime coverage prevents release. Review `PENDING`, `FAILED`, `TIMEOUT` and `UNRUN` separately. Check the individual error, failure and skip counts. A timeout or unstarted case always leaves the package incomplete.

Check the final JSON line even when a focused command exits successfully. Any documented platform or runtime exclusion returns `PENDING` with `passed: true` and `required_coverage: false`. These cases stay separate from failures and prevent full package sign-off. The packaged CLI exclusions remain pending even when Node is selected.

Compare repeated isolated and package timings on the same Windows 11 laptop, recording build, hardware, competing jobs and any external limit. On native Windows, an explicit `--windows-timeout-multiplier` from 1 to 4 bounds a focused rerun or scales each package case once. For example, `py -3 -I -S -B scripts/validate_source.py --case custom-chart-render --windows-timeout-multiplier 3` gives that case 1,350 seconds. Start with a multiplier of 1. The two managed Windows cases allow 450 seconds for custom render and 780 seconds for dashboard visual preview before scaling. Without the option, focused checks run in-process and package checks use the platform limits. The overall package deadline still applies.

For package runs only, `--package-timeout-seconds 1680` reserves two minutes of a 30-minute job for cleanup and reporting. A case that hits its deadline reports `TIMEOUT`. Remaining cases after the budget expires report `UNRUN`. Cleanup failures stay distinct. Checkpoints are beside the report under `<report>.progress`. If the suite cannot fit, use a longer approved job budget. Release requires a complete run with no pending, timed-out or unrun cases.
