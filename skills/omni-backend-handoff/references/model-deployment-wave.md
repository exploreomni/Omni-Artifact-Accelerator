# Consume a model migration wave

## Looker dashboard migrations

Use the scoped registration below by default for new Looker dashboard migration waves. Existing untyped requests keep their original verification rules. Other sources, apps, refactors and new builds continue through their existing workflow.

1. Construct a `LookerWave(spec_path, main_target)` for every pinned dashboard and saved state at the same main destination. Keep the complete roster across waves. Build `groups` as a list of `(adapter, wave_id)` pairs.
2. Pass `omni_wave_parity.migration_portfolio(groups)` intact as the portfolio argument of DMA's `looker_workbook_plan.prepare_branch`. This registers the exact cases and dependencies without running queries. A scoped standalone model request carries the returned `looker_regression` key beside the remaining three-key portfolio. Keep the same scope through merge. Avoid reducing the registered list to the selected cases.
3. Review the pre-merge report, including unaffected cases, candidate reasons, plan and data counts. Safe additions use zero regression data queries. The default samples up to three distinct existing tiles per edited Topic and per Topic using a touched view, including aliases. Inspect `topic_samples` for eligible and sampled totals and any zero-sample reason. Set `sample_size=0` to skip the optional sample. Use `full_sweep=True` only on explicit request. Different SQL on a sample holds for review with no data run. A semantic candidate with changed SQL needs data comparison. Failures, incomplete results and unstable main observations hold the merge. Check first-time source parity on main separately.

For DMA's packaged Looker host, build the private companion in the approved
process using `omni_wave_parity.private_regression_inputs(groups, mode=mode, authenticate=verifier)`.
Use the same complete groups. Declare only genuinely first-time wave IDs in
`initial_waves`. The live route reopens the original pins and requires
independent authentication of prior comparison evidence. Keep the private
query bodies, filters and principal bindings out of the public registration,
chat and ordinary receipts. Pass the private object directly to DMA's
`LookerWaveHost`. A synthetic fixture cannot be upgraded to live evidence.

For repeated checks, keep DMA's private index on the same authorized wave.
Check both `portfolio_bound` steps for inventory freshness and counts. A cache
hit never substitutes for an independently checked workbook, identity or policy.
The receipt reader recomputes selection without the index. Keep predicate
comparisons and raw validation in the private store referenced by
`looker_governance.v2`. Legacy receipts remain historical evidence.

Display-only metadata edits should report zero document reads and zero
queries on the default path. A stale inventory is a hold. Review the redacted
governance proof for each changed access rule on both revisions. A pair of
unrestricted plans is insufficient. Require either a proven restricted-user
comparison or a dated, independently authenticated manual observation for
each affected Topic. Do not attach credentials or private observations to
the handoff. An older receipt remains historical evidence only.

For migrated workbooks add `regression_workbook` to the private comparison spec. Its `document` pins a single workbook audit document by path and SHA-256. Map source element IDs to saved query keys in `tiles`. Pin nonempty raw `controls` so their digest can be checked. Supply both component evidence and the verified combined readback for rebuilt merged tiles. Unknown references widen selection. Keep every component of a tile together. The qualified host must independently check current dependencies, workbook name conflicts, prior parity and access before any case can be excluded.

## Attach release evidence

Keep model changes with the selected model owner. The Artifact Accelerator supplies each dashboard's independent expectations and exact source query/filter state, including previously migrated dashboards. The model owner executes the governed wave. A frontend can then attach the resulting evidence to its existing engagement.

1. Save the original `omni_migration_wave` request and original `omni_migration_wave_receipt` privately. Pin each with its engagement-relative `path` and exact file `sha256`.
2. In a DMA-linked engagement, supply the current `access` pin from a checked DMA Topic access record with observed evidence. For standalone modeling, supply the current verified semantic `route` pin. The same instance, model and development branch must appear in the wave request.
3. Save a request with keys `plan`, `receipt` and `access` or `route`. Run `analyst_project.py semantic-model --project PROJECT --operation deployment-wave --request inputs/wave-handoff.json --output contracts/deployment-wave-WAVE.json` with the existing qualified interpreter.
4. Read `assessment.observed_status`, `execution_mode` and the original per-case results. A successful local attachment validates pins and scope. A simulated, blocked, rolled-back or unverified outcome retains that disposition. Current evidence is rechecked on replay. Preserve artifact query, row-access, UI and business acceptance as independent checks.

The receipt includes operation timestamps, approval references and native evidence hashes when available. A copied receipt confers no write authority. An extension overlay, an omitted default, a synchronization error or a rate-limited query needs complete resolved readback or case-level evidence before claiming parity.

## First-time source parity and legacy requests

Use `omni-bi-engineer/scripts/omni_wave_parity.py` from the approved host. Each `LookerWave(spec_path, main_target)` represents one dashboard and state. Legacy registrations use `baseline(binding_id,wave_id)` for each case. The scoped registration gathers the same source observations automatically. After merge, collect fresh main evidence only for initial source comparisons or for legacy requests requiring the full portfolio. Call `compare_main(registered_cases, current_main_revision, mode=host_mode, authenticate=host_evidence_verifier)` once for the complete pinned dashboard and state. Supply the resulting row to its DMA callback. Keep the selected tile scope, source definition, queries, independent expected results, mapped columns, tolerance, access and filter context intact.

This bridge independently reruns the underlying comparator over the source and target capture files. A qualifying comparison accepts duplicate-preserving row reorder and reviewed numeric precision differences while retaining both original raw result hashes in the evidence. Raw-byte equality is unnecessary. Changed scope, stale main revision, incomplete merged results, stale preflight or an unqualified source remain unresolved. Live mode requires independently authenticated evidence for the exact target and current revision. A simulation can only consume synthetic fixtures. Read the recomputed `case_status_counts` against the full `case_denominator` in the wave handoff.


### Compare an existing branch through Start Omni

For the [saved branch check](../../omni-artifact-accelerator/references/start-omni.md#saved-branch-check), keep the existing project, original coordinator and all registered Looker dashboard states. The trusted host binds the BI engineer’s `omni_wave_parity.branch_registration` to the approved `groups` and independent capture authenticator. Pass that callable directly to DMA’s `GuidedBranchCheck`. It reopens checked pins with the selected target, wave and execution mode. Missing prior comparisons require first-time parity before this check. Never write the returned private requests into decisions, project plans or chat.

Review only the sanitized counts. Keep the immutable comparison receipt with the host. A simulation or a branch comparison does not grant deployment authority. Retain historical local receipts. Retire a local `impact_check.py` only after the guided pilot meets the same acceptance cases.
