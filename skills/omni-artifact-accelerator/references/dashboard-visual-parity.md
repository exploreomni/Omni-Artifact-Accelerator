# Preserving a Looker dashboard’s presentation

Use this path for a preserve-mode migration to a native dashboard. One source dashboard maps to one destination document, and each merged-results tile remains one visible tile. Keep the existing source-query comparison, Topic handoff, restricted-viewer checks and normal release approval.

## Capture and compile

1. Include the original `looker-visual-capture.v1` file in the reviewed source baseline’s `source_evidence`. If the same dashboard has multiple captures for query states, add `dashboard_visual_captures` listing the single presentation capture path for each dashboard. These paths must already appear in `source_evidence`. Retain the private Looker archive preview and its filter state, persona, data cutoff and viewport alongside the capture.
2. Run the existing [Looker fidelity command](../../omni-artifact-translator/references/looker-tile-parity.md). Each asset’s `visual_parity` carries the original setting paths, placements, typed operations, model handoffs and checks. Inspect explicit empty values and conflicting settings across the dashboard element, result maker, merged result and query. An unrecognized setting remains visible in the handoff.
3. Use the [native dashboard adapter](../../omni-bi-engineer/references/omni-build-export.md) with `compile-visual`. Supply the fidelity file, reviewed source-to-native placements and field bindings, target draft and ownership. Review the payload and compiler receipt. Freeze **both files** with the candidate. If a merged tile needs a new binding, give the model owner its grain, join keys, expected unmatched rows and all access filters. Resume against the verified Topic after independent value and access checks.
4. Use a separately authorized named-draft preview to observe the frozen candidate. A new document’s initial publication and a final publish each need the appropriate existing release workflow. Preserve-mode migration uses the original dashboard as the selected design.

For a selected-tile migration, record the reviewed IDs in `dashboard_scope.element_ids_by_dashboard` and use the same tile set in the fidelity recipe and render spec. Full dashboards include every element by default. A partial export or a supplied LookML file can still support the existing migration workflow. To qualify its presentation, also retain a dashboard export that identifies the source elements and their placements.

## Legend titles and notes

For native charts preserve an explicit legend title or its deliberate suppression. Where a title depends on the source default, bind `observed_legend_title` to the reviewed source render. Leave missing or conflicting evidence for review. Keep the native chart. For visible expanded notes use an empty, owned text slot in the matching position. Verify the note appears once. Preserve hidden content as hidden and flag unsupported hover, collapsed, ambiguous or unsafe notes for review.

## Batch guide for QA

For a Looker dashboard migration, supply the optional pinned `source_inventory` described in [migration workbook review](migration-workbook.md) to each dashboard review spec. Check stale, missing and retirement flags with the owner before QA. The guide groups observed platform limitations with their affected tiles and retains each dashboard's blockers. Verify product version and behavior before attributing a difference to the platform. A guide grants no release approval.

```text
python -I -S -B dashboard_rebuild.py --project PROJECT review-batch --spec first.json --spec second.json --output evidence/guide.json
```

## Review a candidate or published dashboard

The QA reviewer collects evidence independently of the translation. The review spec is a private JSON file relative to the engagement. Every file pointer is `{"path":"…","sha256":"…"}`, relative to the engagement root. Store captures once and reuse pointers. The [executable render fixtures](../../../tests/test_dashboard_render.py) illustrate a complete spec and independent observations.

For each data tile, QA derives the expected renderer from the captured Looker visualization and compares it with the saved Omni presentation and its dashboard placement. A plain KPI, horizontal bar or vertical column must retain its native renderer. Screenshots and matching values can both pass while a renderer substitution fails. A native KPI can store its number, comparison and progress sections in `markdownConfig`; check the section types and bound fields. A literal Markdown replica has a different result.

For a registered Looker plugin, bind the captured source type and registration to an Omni custom visualization (`omni-custom-vis`). Check the saved module and placement against the reviewed implementation and exercise the source interactions. An unknown plugin identifier needs its registration evidence.

For an existing analyst visualization, attach the pre-build published snapshot and frozen compiler receipt under `custom_chart_baseline`. QA can then report an untouched external presentation separately from a newly generated substitution. A receipt must identify the skipped placement, and the saved tile and its placement must match the baseline. A missing baseline leaves an unexplained mismatch open for review.

| Input | What the reviewer supplies |
|---|---|
| Identity | `phase` of `candidate` or `published`, frozen engagement `candidate_sha256`, and `target` with origin, folder ID, owner ID, document ID and exact revision. |
| Inventories | Supply pins for `capture`, `fidelity_spec`, `fidelity`, `bindings` and `readback`. The reviewer replays the original fidelity recipe to check every setting and placement. Input paths inside that recipe are relative to its directory. Readback contains the independently observed target, phase, candidate digest and complete document `state`, including saved helper queries. |
| Render pairs | `contexts` containing separate source PNG, Omni PNG and observation pins. Inspect each placement at 1280 and 1440 CSS pixels in a matching data/filter/viewer state. Record intentional source scrolling or a genuine empty result. Include a compact tile crop for a questioned setting. |
| Runtime | Supply a `saved_audit` for the persisted queries. The data lane uses `dashboard-equivalence.v1` bound to the reviewed document revision, phase, candidate and `readback_sha256`. Each visible query case carries its source element, `query_key`, `query_sha256` and pinned source/target results. To reuse a matched Looker model-level receipt as the data lane’s `evidence`, attach this same candidate comparison as `candidate_equivalence` and include the model receipt’s `source_parity_sha256` in it. The original receipt also supplies source-health findings. Keep access, interactions and applicable platform differences in their own observations. The host can use `dashboard_render.audit_saved_queries(root, spec, host)` with its approved read transport. |

Run the helper from `skills/omni-artifact-accelerator/scripts` using existing Python. All paths after `--project` in this example describe files in the private engagement.

```text
python -I -S -B dashboard_rebuild.py --project PROJECT review --spec evidence/review.json
python -I -S -B dashboard_rebuild.py --project PROJECT review --spec evidence/review.json --comparison 0 --html evidence/review-pair-0.html
python -I -S -B dashboard_rebuild.py --project PROJECT saved-query-requests --spec evidence/review.json --output evidence/saved-query-requests.json
```

Missing, stale or inconclusive evidence keeps the corresponding check open. The HTML shows the exact source and target page and their tile crops. Setting names, expected behaviors and observed results remain independently inspectable. For platform differences, qualify only the affected setting and version. Recheck Y-axis title orientation, native pie geometry and legend percentages, currency expressions in Vega-Lite labels, and the population used for totals on that target. A difference in a total goes back to numerical QA. Preserve owner decisions and score source-broken, stale and inaccessible cases separately.

Add `dashboard_render_specs` to the usual candidate-bound migration observations. It maps each reviewed Looker dashboard ID to its **candidate** review-spec path. Stage QA reopens the pinned evidence, matches every source tile and target to the frozen candidate, and holds unresolved parity. Inspect `migration_baseline.render_required_for_dashboards` in stage status. Previously recorded journal events keep their original assurance. A later build can enter the new path by recording the current source baseline.

## Rebuild an owned portfolio

Maintain a private `dashboard-rebuild-portfolio.v1` inventory. Each row in `assets` has a `source` with platform, origin and dashboard_id, a `target` with origin, folder_id, document_id and owner_id, a source `capture` pin and a current `published` readback pin. Read the published document through the authorized operator. Keep the initial readback immutable through the operation and collect a fresh one for the next planning run.

```text
python -I -S -B dashboard_rebuild.py --project PROJECT plan --portfolio evidence/portfolio.json --limit 8
python -I -S -B dashboard_rebuild.py --project PROJECT record --portfolio evidence/portfolio.json --delivery evidence/delivery.json
```

The planner compares the current builder fingerprint and source capture against each document’s last verified stamp. It identifies older builds, changed source, legacy assets lacking stamps, target drift and ownership changes. `in_batch` limits work per run. A qualified host may call `run_batch(root, portfolio, host, limit)` to prepare and verify candidates, confirm the existing release permission, reserve each operation once, and recheck the published revision before advancing. An active main draft or confirmed draft conflict holds its document and the batch moves to the next one. An uncertain write stops the batch for reconciliation. Reconcile against the existing operation before retrying. On recovery, the owner can use the prior verified revision and its evidence for rollback.

For a build with an empty patch, the host supplies `review_published(operation)` for the existing revision. Requalification can update the local stamp with zero publication calls. A changed payload uses `authorize_publication`, `reserve_once` and `publish_candidate`. Both paths reconcile the published document against the complete expected state, including saved queries, controls and access-related metadata. Inspect `blocked_assets` and `remaining_eligible` before closing the portfolio. A bounded run can finish its batch while other eligible dashboards await processing.

For an operator-assisted run, `delivery` contains the same `source`, the planner’s `previous_stamp_sha256` (null for initial enrollment), a `build` pin for the frozen compile receipt and a `review` pin for the **published** review spec. Record after readback and saved-query audit. The helper checks the original target, current frozen artifacts and published evidence under a cooperating process lock. Repeating the same delivery leaves the stamp intact.

For a changed Looker dashboard, also [recapture the newly published workbook](looker-workbook-pilot.md#recheck-after-a-confirmed-publish). Supply its `workbook_captures` pin when recording offline. If the batch reports `published_new_revision` with a held workbook review, reconcile that publication before resuming. Repeating the write could replace analyst work.

Provide a source-broken or retirement recommendation to its owner with the evidence.

### Custom chart marks and tooltips

For **Looker dashboard migrations**, use the [Looker chart checks](looker-chart-checks.md) for native maps, renderer input shapes, saved rows, required hover evidence and safe repair. Keep other sources and net-new dashboards on the source-neutral checks below.

For a selected Vega-Lite or Omni custom visualization, add `custom_chart_checks` to the same review spec. Key it by the persisted query-presentation key. A tile entry accepts a pinned `fixture`, a list of pinned `offline` observations and, after publication, a pinned `hover` observation. Unobserved offline renders hold qualification for newly generated or changed charts. For an enrolled dashboard with a preserved analyst chart, add `custom_chart_baseline` with the pinned pre-build published state (`published`) and frozen compiler receipt (`build`). The review compares recorded ownership, the actual frozen writes and both complete tile records. An untouched, externally modified chart may be reported as `preserved_external_static_only` while unrelated reviewed changes proceed. A failing measurement still holds the review. The report also records each outstanding published hover. A mismatching hover holds the handoff.

Use `dashboard_render.custom_chart_requests(root, spec, key)` to prepare the actual saved visualization configuration and its test cases. The `chart-probe.v1` fixture contains the saved query digest, a field-metadata reference and a pinned `field_metadata` capture (`chart-field-metadata.v1` with model reference, saved query digest and complete field types), the qualified runtime profile digest, query rows and independently transcribed expected axis/value tooltip labels for each row. Set `probe.axis_field` and `probe.value_field`. For timestamps include their display zone. The verifier selects the first, last and peak comparable rows, retaining repeated values and checking each selected row once. The source-neutral date series runs against strings, UTC-midnight JavaScript dates and epoch milliseconds in Chicago, UTC and Tokyo. Keep fixtures under the private engagement. The [custom render tests](../../../tests/test_dashboard_render_custom.py) include the request, evidence shape and the date regression.

For **offline diagnostics**, follow the [dependency policy](dependency-policy.md#diagnostic-execution). Prepare a separate, fully synthetic `chart-probe.v1` with `data_origin` set to `synthetic`, only declared fields and no `query_result_evidence`. Never copy or relabel saved rows. Keep independently authorized saved-result evidence, including Looker qualification, on its governed review path. A synthetic test cannot establish saved-result parity or native hover.

`collect_custom_chart(root, spec, key, host)` holds external resource references and embedded datasets before dispatch. For each remaining case, the trusted host's `acquire_offline_chart(scope)` receives the pinned request, minimized payload digest, isolation requirements and a fresh nonce. It must independently verify the exact approved runtime and dependency closure, the configuration and synthetic input hashes against trusted records, and enforce a local, credential-free worker with outbound traffic and arbitrary file access blocked. It returns a one-use callable with `binding_sha256 = dashboard_render.digest(scope)` or declines. The callable checks the exact request, configuration and payload again at use. Only `data_origin`, `rows`, `field_types` and `probe` from the fixture go to the worker. The digest, fixture label and static resource checks cannot establish provenance, approval or isolation. This package supplies no production host. If the host is unavailable, leave the test unverified. Never use a third-party page or CDN script as a fallback.

The callable must expose a `runtime_profile` mapping each engine and dependency name to an exact numeric `version` (three or four components) and lowercase `sha256` of its local bytes. Include `vega` and `vega-lite` for Vega charts, or `browser` for DOM probes. The fixture's `runtime_profile_sha256` must equal `dashboard_render.digest(runtime_profile)`. The observed engine, version and profile digest must match the approved job. The host verifies provenance and approval of the complete closure before loading anything. A profile supplied by an agent cannot grant access.

The [renderer adapter](../scripts/dashboard_render_custom.mjs) accepts approved Vega and Vega-Lite handles, injects the typed data into the fixture's named dataset, renders SVG and observes the actual marks, axis scale and tooltip fields. Set the probe's compiled mark, dataset and scale names, stable row ID, axis channel and tooltip titles. The DOM adapter accepts an isolated module mount, a pointer-hover operation and unmount. Supply chart, mark, independently labelled axis tick and tooltip element selectors for that renderer. For canvas or unsupported chart structures, retain the unobserved result until a qualified adapter can measure them.

Use `collect_custom_hover(root, spec, key, known_row_pin, host)` with an independently authorized native observer, or supply an operator capture. For a published `chart-hover.v1` observation, record the actual point-hover method, rendered chart type, browser zone, tooltip, independent native capture and known saved-row evidence. The `query_result_evidence` pin contains the decoded saved-query rows as a JSON array. The verifier requires the exact named row to occur in that result. Both records bind the exact target revision, readback, tile key, candidate, configuration and saved query. Record the observed fallback if Omni presents a results table. A saved fixture or a previous revision cannot substitute for that observation.

On a rebuilt merged tile, supply the [merged-result comparison](../../omni-artifact-translator/references/looker-tile-parity.md#rebuilt-merged-tiles) as the data lane's parity evidence, or through its `merged_parity` pin when using candidate equivalence evidence directly. The review checks that it covers the combined saved query, candidate and readback revision.

## Audit and rebuild custom charts

Start with the read-only inventory for the selected migration folders. It follows pagination, includes workbook documents with a single migrated Look, and identifies a tile by tenant, document and presentation key. A presentation used twice keeps both placement keys. The report retains incomplete listings and unreadable documents. Resolve those gaps before declaring portfolio coverage.

```text
python -I -S -B omni_native.py --workspace PROJECT --target TARGET chart-inventory --folder FOLDER --output evidence/chart-scan.json
python -I -S -B dashboard_rebuild.py --project PROJECT chart-inventory --captures evidence/chart-folder-captures.json --output evidence/chart-scan-offline.json
```

For the live reader, pass `--field-types evidence/model-fields.json` to associate a type with a saved field. The file maps document ID → presentation key → `{revision, query_sha256, fields}`. Obtain the types from the bound model and retain the source with the engagement. Missing or stale metadata leaves a finding. Use the offline command on Windows or with an existing MCP capture. Its `custom-chart-folder-captures.v1` input contains the HTTPS `origin`, `folders`, `pages` keyed by folder ID and request cursor (initially null), and `documents` keyed by folder and document ID. Each entry has a project-relative `pin` with path and SHA-256. Each captured page contains `records` with origin, folder_id, document_id and revision, and the original `pageInfo`. Each document contains phase `published`, the matching `target`, full `state` and optional model `field_types` by presentation key. See the [Omni folder listing contract](https://docs.omni.co/api/documents/list-documents).

A verified publish stamps the type, original config and query hashes, builder, helper version and placement keys. A generated marker is confirmed against the frozen build and published readback. Audit output keeps origin, date safety, first sighting and available owner evidence separate. A valid marker on a legacy chart alone leaves ownership unverified. Date-unsafe tiles enter the repair list. Unknowns need a type binding, an inspectable renderer or independent evidence.

For native net-new dashboards and migrations from other BI tools, run the [source-neutral chart compilation and preflight](../../omni-bi-engineer/references/omni-build-export.md), then freeze the submitted payload, expected state, model bindings and source capture with the candidate. After the authorized operator publishes, use [record_publication](../scripts/custom_chart_publication.py) with the frozen build pin, candidate hash, authenticated readback host and prior stamp hash. For a new document, pass `None` as the prior stamp hash. The host verifies the actual publication and provides independently captured staged and published states, access evidence and render checks. Recording a receipt writes only to the local engagement registry. Later audits and rebuilds use that same registry.

During a rebuild, compare the latest verified receipt with fresh published content. A change restricted to presentation records can be rebased. Preserve analyst changes, new or rekeyed presentations and legacy custom charts. Changes to the model, access, controls or layout require reconciling the baseline. The default reviewed build skips protected tiles. To explicitly replace one, add a `tile_overrides` row in the reviewed binding with the registered target, published revision, query_key, live tile_sha256, action `replace_presentation`, named approver and reference. The host must confirm that decision against the exact candidate and replacement hash before writing. For a mixed dashboard, the candidate and published review specs can carry `custom_chart_baseline` with `published` and `build` pins. The reviewer checks the previously registered owner, frozen payload and identical chart contents before carrying an external tile forward with static inspection. Retain normal publication approval.

For an already-reviewed main draft, the portfolio may include `authorized_draft` with its draft_id, operation_sha256 and snapshot_sha256. The host verifies the binding before reuse. If preparation creates a main draft, the host returns its exact `draft_id` and re-reads it for comparison with the reviewed candidate. A definite 409 from the host is classified with `REPAIR.DraftConflict.from_409(host,target)`. Unknown transport outcomes require reconciliation of the reserved operation.

### Repairing an analyst-authored tile

Run the packaged patcher against a private readback first. Its report shows the precise change, a note for the owner, and a status per tile. It can also report an already-applied fix or a skipped pattern. Preserve prompt, manifest, saved query, controls, order and other modules. The registry accepts exact, reviewed transformations. Unrecognized code goes to its owner for review.

```text
python -I -S -B custom_chart_repair.py --project PROJECT --published evidence/published.json --requests evidence/chart-repairs.json --output evidence/chart-repair-plan.json
```

Each request carries the stable `tile_key`, model field, `field_type` and a rule from the [patch registry](custom-chart-patch-patterns.json). A qualified host uses `RepairWorkflow` for named approval, a private copy, saved-query and mark/tooltip checks, a fresh live preimage and readback. Use its cleanup action on the recorded copy and its rollback action only while the repaired tiles still match the write receipt. Existing drafts can be saved and compared in full. Archiving one is a separate named decision. The offline CLI creates only the local proposal. [Repair workflow and host interface](../scripts/custom_chart_repair.py)
