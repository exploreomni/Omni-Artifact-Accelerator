# Check the two local accelerators together

This is the **maintainer test** for Windows preview. End users open their workspace, say **Start Omni** and choose a goal. For setup or recovery see [Windows setup](windows-setup.md).

The test runs on an operator-controlled Windows 11 x64 client or client VM. A managed runner can invoke the same command. Use an ordinary user account, a fixed local NTFS volume, PowerShell 5.1 or 7, Git and approved native x64 Python 3.9 or later. Keep the machine disconnected from customer services. Use a dedicated test profile without credentials and block outbound traffic at the host. The runner restricts environment variables and uses isolated Python. It does not provide network isolation.

## Run the local test

1. Provision clean, reviewed checkouts of the **same two revisions** on each host. Keep the original engagement and installed skills out of the test. Put `Omni-Artifact-Accelerator` and `Data-Model-Accelerator` beside each other. Git checkout, branch selection and dependency activation stay outside this runner. Do not run unreviewed pull request code on a workstation.
2. In PowerShell, from the OAA checkout, run

   ```powershell
   .\tests\Test-AcceleratorParity.ps1
   ```

   The default report folder is local application data. For a short existing local folder or a renamed peer, use `-WorkRoot 'C:\Omni QA'` or `-DmaCheckout 'C:\work\dma'`. To select an existing approved Python executable use `-Python 'C:\approved\python.exe'`. Keep the report and temporary directory outside both repositories. Follow managed script policy. Never change permissions or execution policy for this check.
3. Keep the timestamped `Omni-local-*.json` report from each run. Exit 0 requires a complete run. An explicit `-Rehearsal` permits edits and produces only a rehearsal. Exit 2 indicates incomplete coverage or invalid invocation. Exit 1 indicates failure or a blocked run. The report identifies failed cases without copying raw test logs, credentials or query results. A failed prerequisite may stop before the file can be created.

For the comparator, use a clean Mac baseline with the same Git revisions, preferably the same interpreter release. Run these from the OAA checkout with the approved interpreter. The comparison consumes two local report files.

```sh
python3 -I -S -B tests/accelerator_parity.py --rehearsal
python3 -I -S -B tests/accelerator_parity.py --compare "$MAC_JSON" "$WINDOWS_JSON"
```

A match requires a complete Mac rehearsal, a Windows pass from PowerShell, clean matching Git revisions, identical reviewed skill digests, the expected suites and test counts, and all nine native NTFS cases. Both platforms verify the same synthetic expectations. A match checks report consistency. Authenticate the reports separately through the controlled runner. It cannot establish production readiness, performance parity, live permissions or which skills an assistant actually loaded.

## What to review

| Case | Expected observation |
| --- | --- |
| Entry and recovery | Both entry points agree. A tour uses no tenant. A mixed pair stops joint work. Single-package new builds remain independent. Install preview preserves local customizations. |
| Windows files | Check private ACLs, two-process locking, interrupted writes, identity, links, aliases, separate-process resume and short names. DMA runs native guided recovery and delivery. The Mac rehearsal uses a delivery test double and expects exactly nine Windows-only skips. |
| Workbook | Of ten synthetic assets, two confirmed Migrate rows enter in priority order. Duplicate source IDs remain distinct by type. Both handoff directions preserve the decision. An edited workbook requires review. Excel desktop itself is outside this test. |
| Read-only Looker pilot | The original 82 checks cover OAA audit, DMA review, OAA recap, missing captures, changed audience and file protections. All 82 must run on Windows. |
| Saved BI inputs | Each supported translator format runs on synthetic retained inputs. Check projection identity, attachment bounds, explicit parser gaps and blocked live capture. |
| Local preparation | A new and migrated App match the pinned request. Report preparation remains Beta. Dashboard verification rejects changed queries, absent receipts and stale baselines without starting a CLI. |
| Delivery | Verify the archive and extracted files. Retry a failed transfer from the local package without re-reading the source. A competing destination must survive unchanged. |

Keep a separate report per PowerShell version and volume profile. A runtime without the junction fixture or a volume without a distinct short filename produces incomplete coverage. Use an appropriate managed test volume for the missing case. Never ask testers to enable short names or change system policy.

## Assistant and live checks remain separate

Use each of Claude Code, Codex and Cursor on a clean profile on both platforms. Record host version, selected paths and revisions, requested goal, number of prompts, initial hold, saved scope and the result after reopening. Check a tour, a migration with a companion, a refactor with consumer review and a standalone new build. Confirm one guide, one coordinator and no duplicate intake. Retest with a missing companion, a changed install and a redirected Desktop.

Keep current approvals and preserve saved project pins. Run DMA's `tests/native_windows_model_smoke.py` separately only with its approved signed runtime. Live capture, optional dependencies, rendering, native publishing, active skill installation and tenant acceptance require their own qualification. This test does not activate those paths or change hosted CI.
