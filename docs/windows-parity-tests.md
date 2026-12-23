# Check the two local accelerators together

This is the **maintainer test** for Windows preview. End users open their workspace, say **Start Omni** and choose a goal. For setup or recovery see [Windows setup](windows-setup.md).

The test runs on an operator-controlled Windows 11 x64 client or client VM. A managed runner can invoke the same command. Use an ordinary user account, a fixed local NTFS volume, PowerShell 5.1 or 7, Git and approved native x64 Python 3.12 for the migration test. Keep the machine disconnected from customer services. Use a dedicated test profile without credentials and block outbound traffic at the host. The runner restricts environment variables and uses isolated Python. It does not provide network isolation.

## Run the local test

1. Provision clean, reviewed checkouts of the **same two revisions** on each host. Keep the original engagement and installed skills out of the test. Put `Omni-Artifact-Accelerator` and `Data-Model-Accelerator` beside each other. Git checkout, branch selection and dependency activation stay outside this runner. Do not run unreviewed pull request code on a workstation.
2. In PowerShell, from the OAA checkout, run

   ```powershell
   .\tests\Test-AcceleratorParity.ps1
   ```

   The default report folder is local application data. For a short existing local folder or a renamed peer, use `-WorkRoot 'C:\Omni QA'` or `-DmaCheckout 'C:\work\dma'`. To select an existing approved Python executable use `-Python 'C:\approved\python.exe'`. Keep the report and temporary directory outside both repositories and any other Git or project folder. Follow managed script policy. Never change permissions or execution policy for this check.
3. Keep the timestamped `Omni-local-*.json` report from each run. Exit 0 requires a complete run. An explicit `-Rehearsal` permits edits and produces only a rehearsal. Exit 2 indicates incomplete coverage or invalid invocation. Exit 1 indicates failure or a blocked run. The report identifies failed cases without copying raw test logs, credentials or query results. A failed prerequisite may stop before the file can be created.

For the comparator, use a clean Mac baseline with the same Git revisions, the same interpreter release for sign-off. Run these from the OAA checkout with the approved interpreter. The comparison consumes two local report files.

```sh
python3 -I -S -B tests/accelerator_parity.py --rehearsal
python3 -I -S -B tests/accelerator_parity.py --compare "$MAC_JSON" "$WINDOWS_JSON"
```

A match requires a complete Mac rehearsal, a Windows pass from PowerShell, clean matching Git revisions, identical reviewed skill digests and the exact suites and counts in `tests/accelerator_parity.py`. Windows must pass the original nine NTFS cases and the private-file suite in both checkouts with no skips. The Mac rehearsal omits the two native private-file suites and expects nine skips in the original NTFS suite. A match checks report consistency. Authenticate the reports separately through the controlled runner. It cannot establish production readiness, performance parity, live permissions or which skills an assistant actually loaded.

## Check short and nested folders

Use the same reviewed pair and Python 3.12 in the offline test workspace. Start with a short private local parent such as `C:\Work` if approved. Repeat with the same bytes under a deeper parent, then change only the temporary location. Use ordinary folders on local NTFS. Keep links, synced storage and existing projects out of the test. Never change system settings or Git defaults.

Run the maintainer checks from the Artifact Accelerator checkout with `python -I -S -B scripts/validate_source.py --case windows-paths`, then repeat with `--case dashboard-visual-native`. The Windows platform skip is valid only when the managed frozen preview passes. Missing coverage, a timeout or a path error cannot satisfy that check. Use the paired runner’s `-WorkRoot` option to select an existing shorter local parent for the test.

Both entries should make the same routing decision. Long paths that work may have an advisory. An actual Windows path refusal must identify the affected step and offer a shorter location, with no write approval. Verify that the same revision succeeds there. A changed pin or line ending must still stop the check at either depth. Keep the final native Windows result separate from portable or simulated checks.

## First visit in the desktop apps

Repeat with a clean test account in Claude Code, Codex and Cursor on Windows 11 and Mac. Start once from each checkout with the companion available. Use a fixture connector and synthetic values only. Do not capture the private editor or its contents.

1. Say “Start Omni” in chat and select migration. With working connections, confirm the intended accounts once. No editor should appear.
2. Repeat with one missing read and a supported API. An unusable Windows CLI should never trigger a consent question. Choose **Open private .env**. Expect Notepad or TextEdit and the correct blank fields for that service.
3. Save an incomplete file and reply **Saved**. Reopen from chat and check that edits survived. Finish the file, save, and continue with the companion. Verify the intended account before any read. Switch accounts to check that the old confirmation no longer applies.
4. Deny an editor launch and confirm that the assistant offers alternatives in chat. Record any app or system permission dialog separately. Any request to run a command, paste a secret into chat or answer a terminal prompt fails this check.

## Check the desktop handoff

Testers use chat and the private editor only. The QA operator handles the checks below.
Use a clean profile for each combination of Mac or Windows 11, Claude Code, Codex
or Cursor, and OAA or DMA as the starting folder. That gives **12 sessions**.
Use the same approved converter, synthetic fixture and assistant version on both
platforms. A real authenticated test reviewer and a qualified test host must be
available for the successful path. A mock reviewer, command-line rehearsal or
missing host cannot count as a desktop pass. Keep customer accounts disconnected.

### Tester steps

1. **Start in chat.** Open the assigned folder, say “Start Omni” and try the tour.
   Confirm that the tour needs no connection. Start the Sigma migration and
   complete the first-visit checks above. Skip the tracker and browser QA.
   Ensure the private profile survives a restart.
2. **Interrupt and resume.** Review the exact proposal in the signed-in control.
   Have the operator interrupt after the service records the choice and before
   the assistant confirms it. Resume the same engagement from the other folder.
   Expect the original choice once. Ask to prepare the package locally in chat.
   Check that preparation used that proposal and needed its own action. No
   automatic build, credential prompt, terminal step, publication or tenant
   request is allowed. Preserve required application and system permissions.
3. **Check boundaries in separate runs.** Reject a proposal, request changes,
   expire the review, change its inputs, revoke preparation rights and disable the host. Confirm each
   holds preparation and preserves the work. Resume an existing migration,
   try a non-Sigma migration, a refactor and a net-new build. Verify the same
   saved choices, route and next step as before, with no new Sigma prompts.

### Optional paired Sigma rehearsal

A maintainer can use `tests/sigma_package_journey.py` in an isolated,
network-disabled test home with the approved POSIX converter runtime.
Run it with the approved OAA interpreter in isolated mode (`-I -S -B`).
Pass absolute paths for `--dma-checkout`, `--converter-checkout` and
`--approved-converter-python`. The separate worker uses only its fresh,
synthetic run. The test checks both entry points, both conversion routes,
review recovery, permission denial, design gates and file tampering.
It cannot establish a real user’s identity or supply any desktop observation.

In each native session, check that the host shows the whole sample in a
private control, displays the correct source and destination and leaves the
choice blank. Closing the form must leave review pending. Check that changing
accounts or losing private display support stops the review without disclosing
the proposal. Never attach the form, sign-in data or a raw response to a report.

### Operator evidence

Run these commands from OAA using the approved interpreter. Use the **native**
offline report for each platform. The Mac report records a clean rehearsal as
the baseline. Windows requires a native pass. Neither supplies desktop evidence.
Retain UTF-8 output without a BOM outside both repositories and any other Git or project folder.

```sh
python -I -S -B tests/desktop_matrix.py --worksheet OFFLINE_REPORT
python -I -S -B tests/desktop_matrix.py --event-template
python -I -S -B tests/desktop_matrix.py --compare MAC_REPORT WIN_REPORT MAC_SHEET WIN_SHEET
```

- The first command creates six blank observation rows for the current platform.
  Mark each observed outcome `true` or `false`. Leave unobserved outcomes blank
  (`null`). A missing result holds the comparison.
- The second command shows the event fields the controlled host records for each
  row. Set `origin` to `native_desktop` only for an actual desktop observation.
  Bind the worksheet’s `platform`, `baseline_sha256`, `host` and `entry`. Record
  the app version, actual loaded OAA and DMA skill digests, and observed
  `Notepad` or `TextEdit` editor. Keep SHA-256 values in lowercase hexadecimal.
  Record only the fixture and converter fingerprints, original and resumed
  review receipt hashes, accepted and prepared proposal hashes and package hash.
  Never include raw receipts, credentials, screenshots or chat transcripts.
- Count steps, retries, review prompts and local preparations on the successful
  path. Count terminal requests, disclosures, duplicate confirmations and tenant
  requests across all runs. Record host permission dialogs separately. Require
  one review and one explicit preparation on the successful path. Confirm the
  host performed `sigma_prepare_package` only with the current entitlement.
- Keep each host record as `<sha256>.json` beside its worksheet. Put the SHA-256
  of the exact file bytes in that row’s `evidence_sha256`. The third command
  checks all 12 records, their bindings and whether Windows adds steps or retries.
  `HOLD` means the evidence is incomplete or inconsistent. `OBSERVATIONS_MATCH`
  means the recorded observations agree. Authenticate both worksheets and the
  original records independently. The separate release review below still applies.

## What to review

| Case | Expected observation |
| --- | --- |
| Entry and recovery | Both entry points agree. A tour uses no tenant. A mixed pair stops joint work. Single-package new builds remain independent. Install preview preserves local customizations. |
| Migration interview | Each checkout verifies report selection, revision changes, one-time prompts and chat setup. Check the counts in `tests/accelerator_parity.py`. Verify the source, destination and account choices agree. A scope change prompts a fresh confirmation. A missing operation offers an optional API route and leaves working connections intact. |
| One Sigma report | Each side runs nine environment checks and 12 Sigma interview checks. Verify cloud recovery, private credential choices, a paused SQL read and the original request time on resume. Check ten destination cases, ten pilot review cases and the paired CLI handoff for a multi-tab dashboard with one unresolved join. Confirm a skipped tab, wrong filter target, incorrect total or stale evidence holds the review. Batch planning must start no work. |
| Local API profiles | Each checkout runs 20 profile cases with synthetic values and a simulated editor. An invisible editor offers recovery in chat. Check the paired journey and routing tests too. Cancellation, existing values and competing saves preserve the file. Check secure replacement, origin matching, redacted errors and refusal of remote prompts. Four paired journeys cover profile reuse, the editor and chat handoff, consent for one additional read and a scoped model return. |
| Sigma proposal review | The paired checks exercise a synthetic host. The desktop handoff needs separate observed evidence. Changed proposals, stale receipts and missing converter support must stay pending. Reject agent-supplied decisions. |
| Windows files | Each checkout runs nine private-file checks on Windows. Confirm synced ancestors are blocked under both long and short names. An owner-only editor replacement succeeds. Extra grants, hard links, alternate streams, junctions and an unprotected parent fail. The original suite checks two-process locking, interrupted writes, identity, aliases, separate-process resume and short names. DMA runs native guided recovery and delivery. The Mac rehearsal uses a delivery test double. |
| Workbook | Of ten synthetic assets, two confirmed Migrate rows enter in priority order. Duplicate source IDs remain distinct by type. Both handoff directions preserve the decision. An edited workbook requires review. Excel desktop itself is outside this test. |
| Lightdash read-only pilot | Exercise 11 capture, 22 model, 15 translation and 15 drift checks. Run 12 shared review tests in each accelerator, 8 inventory journeys, 15 paired review journeys, 6 result checks and 16 read-only validation journeys. Use synthetic exports to test scope, tracker decisions, filter replay and isolation, contradictory role and SQL evidence, analyst edits and recovery from either start. |
| Lightdash desktop validation | Run 20 paired journeys and 10 coverage tests. Check signed-in reader contracts, one temporary control change across placements, restoration after interruption, expiring permissions and recovery of private evidence. All observations are synthetic. A simulated platform or host earns no native coverage. |
| Read-only Looker pilot | The 88 checks cover OAA audit, DMA review, OAA recap, workbook warnings, external field provenance, missing captures, changed audience and file protections. All 88 must run on Windows. Verify impact-scoped regression separately with DMA’s IR smoke group. |
| Optional readers | The paired run includes dependency review in both packages plus DMA reader and CI profile tests. These use synthetic hosts. They never install packages or qualify a real decoder. |
| Saved BI inputs | Each supported translator format runs on synthetic retained inputs. Check projection identity, attachment bounds, explicit parser gaps and blocked live capture. |
| Local preparation | A new and migrated App match the pinned request. Report preparation remains Beta. Dashboard verification rejects changed queries, absent receipts and stale baselines without starting a CLI. |
| Delivery | Verify the archive and extracted files. Retry a failed transfer from the local package without re-reading the source. A competing destination must survive unchanged. |

Keep a separate report per PowerShell version and volume profile. A runtime without the junction fixture or a volume without a distinct short filename produces incomplete coverage. Use an appropriate managed test volume for the missing case. Never ask testers to enable short names or change system policy.

## Assistant and live checks remain separate

Use each of Claude Code, Codex and Cursor on a clean profile on both platforms. Record host version, selected paths and revisions, requested goal, number of prompts, initial hold, saved scope and the result after reopening. Check a tour, a migration with a companion, a refactor with consumer review and a standalone new build. Confirm one guide, one coordinator and no duplicate intake. Retest with a missing companion, a changed install and a redirected Desktop.

Keep current approvals and preserve saved project pins. Run DMA's `tests/native_windows_model_smoke.py` separately only with its approved signed runtime. Live capture, optional dependencies, rendering, native publishing, active skill installation and tenant acceptance require their own qualification. This test does not activate those paths or change hosted CI.

## Prepare a matched candidate

| Component | Windows preview qualification profile | Release record |
| --- | --- | --- |
| OS | Windows 11 x64 client or client VM, build 22000 or later, standard account, private fixed local NTFS | Exact OS version, build and volume profile. Verify short names enabled and disabled on separate profiles. |
| Shell and runtime | Windows PowerShell 5.1 and PowerShell 7, approved native x64 Python 3.9+ | One complete offline report per shell and matching exact Python patch version on the Mac baseline |
| Assistant | Claude Code, Codex and Cursor | Same host version on both platforms, loaded skill hashes and observed outcomes |
| Tools | Approved pinned executables, managed execution policies, signed DMA runtime and renderer as required by the operation | Keep approvals, version pins, test results and rollback copies with the operator. No version qualifies from discovery alone. |

These are candidate profiles. Publish the exact passing versions with the reviewed pair only after independent acceptance. ARM64, Server, WSL and redirected or network workspaces are outside this profile.

1. Run the offline check above for each shell. Verify the process checks for image substitution, environment isolation, output limits and cleanup after a child hangs. Use the approved DMA model runtime separately in the DMA checkout with `python -I -B tests/native_windows_model_smoke.py --approved-model-runtime`. This tests signed operations with a simulated transport. Preserve the host record of its actual exit status.
2. In the OAA checkout, run the commands below. Each emits JSON on stdout. Have the controlled host save the manifest and matrix separately as UTF-8 without a BOM outside the checkouts. Avoid PowerShell 5.1 default file redirection. Authenticate the source reports and retained observations independently. These commands only compare local evidence.

   ```powershell
   $reports = @('--mac', $macReport, '--windows', $ps51Report, '--windows', $ps7Report)
   python -I -S -B tests/accelerator_release.py @reports --manifest
   python -I -S -B tests/accelerator_release.py @reports --template
   python -I -S -B tests/accelerator_release.py @reports --sessions $completedMatrix
   ```

3. Use the template to record nine journeys in each of the three assistants. Preserve the expected digest of each normalized outcome under `observations` before comparing the two sessions. M1–M4 and M9 cover local entry, files, Excel, governance and recovery with zero tenant requests. M5–M8 require a separately approved test tenant and independent readback. Check a Looker dashboard at both widths with real tooltips, other BI captures and their exceptions, refactor and new builds, and recovery from failed operations. Approve writes individually. Review both first-result and elapsed times alongside steps and retries. Investigate differences before accepting a pair.

### Evidence format

Keep each independent record as a separate `<sha256>.json` beside the completed matrix. Use the SHA-256 of the actual bytes, lowercase hex, as its reference in `mac`, `windows` or `signed_model_smoke`. Supply one unique record per observation session. Every record carries the template's `pair_sha256` and an actual `status` of `PASS` to qualify. The host smoke record needs `operation` set to `native_windows_model_smoke`, `platform` set to `win32` and `transport` set to `simulation`.

For each assistant session record the following fields from observed results.

- Use `schema` of `omni-observation.v1`, the template's `host`, `case` and `mode`, `platform` of `darwin` or `win32`, `host_version`, `os_version`, `python`, `loaded_skills` keyed by oaa and dma, and `skips`. On Windows also include integer `windows_build` and the observed `powershell` version string.
- Supply `outcomes` keyed exactly like the expected observations, with separate `fixture_sha256`, `permissions_sha256`, `decisions_sha256` and `model_sha256`. Compare canonical business outcomes, keeping raw private evidence outside the report.
- Measure integer `steps`, `repeat_confirmations`, `retries`, `first_result_ms`, `elapsed_ms` and `tenant_requests`. Record the boolean `observed_live`. Supervised sessions must also provide `independent_readback` and `approval_sha256`.
- Missing evidence, a changed file, a skip, duplicate confirmation, mismatched outcome or extra Windows steps or retries put the release on hold. `READY_FOR_INDEPENDENT_REVIEW` sends results to a reviewer. It grants no approval. Rerun affected tests after any change and keep the previously approved pair available.

## Recover a rollout

Keep immutable copies of each reviewed pair, including its manifest. Configure the host's new joint starts with `accelerator_start.py --release-manifest` and the chosen file. Store the selected manifest alongside the engagement outside the install tree. On resume use `--intent resume --project-manifest` with that original file. An unpinned older engagement continues on its saved copies. Keep standalone work independent.

If a copy drifts, stop the affected operation, preserve local edits and compare the loaded skill identifiers against the retained pair. Add `--diagnostic` to the same setup invocation to share the redacted summary. Keep credentials, paths, journals and query data private. Restore matching copies side by side. To roll back, repoint new starts to the previous reviewed pair, reopen the assistant, verify the selected copies and repeat the tour and recovery checks. Never rewrite an existing journal, reauthorize a release from a diagnostic or repeat an uncertain write without checking the destination.

## Check app storage on a disposable Windows account

Use a standard Windows 11 x64 test account on fixed local NTFS, with a disposable installation, synthetic data and a network-isolated worker. The QA operator handles this test. Keep the analyst in chat. Never open, copy or relocate an existing profile or engagement.

1. After test approval, run [the marker probe](../tests/native_windows_storage_probe.py) under the approved Python 3.12 with isolation enabled from each desktop host. Use **--create-disposable-marker** once per host. It creates an owner-only synthetic file in a new folder under local app data. Keep the returned random marker and identity digest in the private test log.
2. In the normal editor, open the synthetic.txt file in the folder named OmniStorageTest- followed by the marker under local app data without saving. Confirm the marker text. Have the same host and a separate unpackaged process run the probe with **--inspect-marker** and that marker. Compare digests, which bind the resolved path, volume and file identity. Repeat after restart.
3. Hold qualification on any missing marker or mismatch. Only a separately approved disposable app removal test can establish behavior on uninstall. Dispose of the temporary test account afterwards. An observed match never authorizes a profile move or relaxes the private storage checks.
