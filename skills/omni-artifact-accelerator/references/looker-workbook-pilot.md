# Looker dashboard workbook pilot

Use the existing coordinator after a Looker migration has selected an Omni dashboard. Inventory authorized published documents before proposing changes and after any external rebuild. Reuse the saved audience and decisions. For a missing audience, ask once per group whether anyone will have Viewer or Restricted Querier access. Preserve per-dashboard exceptions. Leave other sources, Apps, standalone exploratory workbooks, refactors and new builds on their existing paths. A filename, chart type or folder cannot establish lineage.

This is read-only assessment. Continue the current migration interview and existing gates. Keep evidence and reports private. Never clear a workbook, publish, merge, run an importer or change a tracker through this pilot. The Omni workbook model is separate from the optional Excel priority tracker.

## Run the pilot

1. Use approved reads or exports to collect the scoped inputs below. Compare the authorized roster with the complete published inventory, including native tiles and dashboards rebuilt by others. Keep unresolved entries visible. Never query unregistered documents just because a folder contains them.
2. From this checkout run the audit below. Omit `--output` for a summary. With it, create a new private report. Give DMA the report and exact captured main snapshot for the same project. DMA runs `skills/data-model-accelerator/scripts/looker_workbook_plan.py` with `--audit`, `--baseline` and a new private `--output` path.
3. Recheck the inventory, then pass DMA's private response to the second command. Review each field, its original and proposed destination, affected queries and controls, protected tiles and evidence gaps in one conversation. If any inputs changed, refresh the proposal. A matching digest establishes consistency only.

Set the project variable to your existing private project. Use the same absolute path in both checkouts. Run from the OAA checkout with the selected isolated Python launcher. Keep OAA evidence paths relative to the project with forward slashes. Use a new report name each time.

On macOS or Linux use the shell.

```sh
project="$HOME/Omni/pilot"
audit="$PWD/skills/omni-artifact-accelerator/scripts/looker_workbook_audit.py"
python3 -I -S -B "$audit" --project "$project" --captures evidence/captures.json --output evidence/audit.json
# Run the DMA review in its checkout before continuing here.
python3 -I -S -B "$audit" --project "$project" --captures evidence/captures.json --review evidence/review.json --output evidence/recap.json
```

Only the agent runs these commands. Keep user choices in chat. On Windows the agent can use PowerShell on a fixed local NTFS drive.

```powershell
$project = Join-Path -Path $HOME -ChildPath 'Omni\pilot'
$audit = Join-Path -Path $PWD -ChildPath 'skills\omni-artifact-accelerator\scripts\looker_workbook_audit.py'
py -3 -I -S -B "$audit" --project "$project" --captures evidence/captures.json --output evidence/audit.json
# Run the DMA review in its checkout before continuing here.
py -3 -I -S -B "$audit" --project "$project" --captures evidence/captures.json --review evidence/review.json --output evidence/recap.json
```

Check `expected_documents` and `inspected_documents` at each step. A successful command can produce an `incomplete` inventory. Missing evidence counts toward the final holds, including when no documents could be inspected. Resolve gaps and audience questions before proceeding beyond review. A saved Viewer or Restricted Querier requirement remains in force across capture defaults, groups and assets. A conflicting downgrade holds the affected documents until the inputs agree.

The baseline, audit, review and recap each have an **8 MiB** limit including encoding, whitespace and the final newline. For an oversized report, recapture a smaller complete dependency group and refresh all pins. If the baseline itself is too large, obtain a smaller complete model snapshot first. Never truncate evidence.

The [synthetic fixture](../../../tests/test_looker_workbook_audit.py) shows the capture format. The [two-checkout test](../../../tests/looker_workbook_journey.py) runs both real CLIs with temporary inputs via `--dma-checkout PATH` pointing at a trusted local DMA checkout.

## Inputs for the agent

Use `audit(project, spec, page, read, records)` for a trusted read adapter. Supply the saved project, authorized roster, page and document callbacks from the rebuild workflow and the publication registry. The adapter independently checks authorization, completeness, tenant and revision identity. Replayed pages only prove consistency within the capture. Recapture before subsequent assessments.

For private replay use a project-relative JSON index with the following keys. A pin means the existing pair of project-relative `path` and exact file-byte `sha256`. No credentials. Use a bounded cohort per shared model. Keep each file within the existing private input limits.

- Set `schema_version` to `looker-workbook-pilot.v1`. Include `project_id` and `assets`. Each approved asset uses the rebuild register's `source` (Looker origin and dashboard_id or look_id), `target` (Omni origin, folder_id, document_id and owner_id), `source_revision` and `capture_sha256`. Match the registry or provide the original Looker `capture` pin. Do not synthesize missing identities. Use `audience`, named `audiences` and per-asset `audience_group` or `audience` for saved decisions. Unknown roles remain open.
- Pin `baseline` to DMA's complete main snapshot with instance_url, model_id, null branch_id, revision, authored, resolved and schema. Retain exact file text. The independent CLI reads the JSON subset of YAML. For native YAML use the trusted programmatic path with an approved duplicate-rejecting `yaml_parser` in both packages. Do not rewrite main to make it parse.
- Include `pages` with folder_id, cursor (initially null) and pin. Each listing contains `records` with target identity and revision, plus `pageInfo` with hasNextPage and nextCursor. Include `documents` with folder_id, document_id and pin. Callbacks receive tenant, folder and cursor or document ID respectively, returning the pinned contents. Pass the actual snapshot as baseline to the callback API.
- A published read contains phase, target and state as in dashboard rebuild, including identifier, modelId, workbookModelId, queryPresentations.data and controls. Include `drafts` with draft_id and branch_id, the effective policy and identity digest `access_sha256`, `helper_paths` including indirect merge and prior-period dependencies, and `dependencies_complete` only after checking the full graph. Supply authoritative `view_names` for qualified paths. Include `layer` with current workbook id, model_id, revision, complete, baseline_sha256 and authored. Here authored is a map of parsed workbook-only extensions by native path. The resolved base includes inherited definitions. A missing or unreadable layer stays unresolved.
- Supply each field's semantic evidence under `contexts[view.field]` per DMA's Looker workbook contract. Never infer a join from a field name. Provide [row-count and repeated-run observations](looker-row-limits.md) keyed under `observations.helpers[path]` and `observations.tiles[queryKey]`. The first pass returns the required scope_sha256. Bind new observations to it, including the captured access policy. Re-read after a limit or sort correction. Preserve original queries, review changed totals and never reuse stale proofs.
- Evidence hashes use SHA-256 of sorted compact ASCII JSON with finite numbers, except the explicit raw file pins. The private handoff contains model definitions and query shapes. Never share raw reports with unrelated users.

## Inspect workbook access

Keep the policy assessment (`workbook_verdict`) separate from the observed result (`access_inspection.status`). A Querier's formatting change can pass the policy check while the same workbook still blocks Viewer delivery. [Omni documents access warnings when publishing a draft](https://docs.omni.co/content/develop/drafts). The absence of a warning dialog alone does not establish a complete inspection.

When an approved inspection supplies a complete result, include `access_inspection` in the pinned document. Use the audit's exact `scope_sha256`, `complete: true` and a `warnings` array of codes or objects with `code` and optional `message`. This is the accelerator's capture format. Keep original evidence private and use a fresh pin for the updated capture.

- An observed empty list for that scope is `clean`. Missing, incomplete or stale inspection is `unavailable` and holds the review.
- Counts distinguish `TOPIC_CHANGES`, `FORBIDDEN_OPERATOR`, `UNPARSEABLE_CAST` and `OTHER`. All warnings require review. The summary omits warning text.

## Recheck after a confirmed publish

1. Preserve the pre-publish capture. Read the published document again, including its identifier, new revision, shared model and current `workbookModelId`. Fetch the workbook by that ID even if the ID appears unchanged. Include `document_id` and `document_revision` on the new `layer` and refresh its access inspection. Reusing the old scope invalidates the review.
2. A connected host provides `observe_published(target)` and `capture_workbook(binding)`. Both return private pins. The first returns the published document, and the second returns a fresh capture index as defined above. The binding contains the target with revision, `model_id`, `workbook_model_id` and `document_sha256`. The reader checks the published document before and after capture. For an operator-recorded delivery, supply the separate index pin as `workbook_captures` in the delivery file. Offline replay checks consistency only.
3. A changed Looker dashboard cannot earn a new rebuild stamp while its workbook review is held. A hold after a confirmed publish calls for reconciliation against that revision. Do not publish again or clear fields. For `dma_review: true`, add `--workbook-output evidence/post-publish-audit.json` to the offline `dashboard_rebuild.py record` command. Choose a new private path. A held review can still export this evidence. Confirm `workbook_report_saved`, then hand the private audit and pinned baseline to DMA. Match `audit_sha256` and the edit IDs in `dma_review_edits` before reviewing field-level changes. Keep the original decision, analyst changes and prior stamp intact.

Workbook verification covers this revision only. Row proofs, release approval and actual audience checks remain separate.

## Interpret the review

Coverage and readiness are distinct. Viewer or Restricted Querier delivery requires zero effective workbook edits as a conservative pilot policy. For Querier-only work, security, joins, helper definitions and true shared overrides block. Business metrics, groupings and reusable logic warn. Local display and simple one-document fields can stay local. Unresolved changes, stale evidence and unknown audience hold review. An optional authenticated retention decision can only defer a recommended promotion for Queriers. The callback verifies the exact action `retain_local`, document_id, scope_sha256, edit_id, approver, reason, reference and future timezone-aware expires. Place decisions in `exceptions` by edit ID. Files alone do not approve them.

Keep formatting on the intended tile or control. Rebind only reviewed consumers. Protected edits require their owner. A pending count, unstable preview or security ambiguity requires follow-up. A proposal, passing workbook verdict or a model receipt alone can never authorize production delivery. Pre-merge regression and access checks, approved draft handling, current published workbook readback and actual user verification remain separate work.
