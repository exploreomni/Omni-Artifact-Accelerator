# Source baseline and control parity

Use the same source baseline for a faithful migration and an explicit redesign. A redesign can change the presentation while retaining the source analytical behavior. Record any agreed scope changes against the original control IDs. Work in the existing private engagement, outside the package checkout.

## Capture the source

Write one source manifest with `schema_version: 1` and the fields below. All file references are paths relative to the engagement. Use source definitions, inert assets, screen captures, query results and recorded observations appropriate to the artifact. For a Pro-code App, include the applicable manifest, source code and assets, plus evidence of what the controls actually did. An opaque asset or unexplained control belongs in `unresolved`.

| Field | Content |
| --- | --- |
| `source_evidence` | Original files identifying the selected artifact, version and audience. |
| `views` | Each view has an `id`, `title`, human-readable `layout`, `components` containing source placement/output IDs, `controls` containing source control IDs and `evidence` paths. Use placement-specific IDs when behavior differs between placements. |
| `controls` | Each entry has an `id`, `label`, `kind`, `default`, `affected` and `exempt` component IDs, and `evidence` paths. Preserve which outputs remain fixed as well as those that change. |
| `cases` | Each entry has an `id`, the `controls` exercised, a repeatable `action`, a comparable `persona`, the source `state` keyed by control ID, expected `outputs` keyed by placement/output ID, and original `evidence` paths. Include a default and changed state for each control. Add material combined, reset, navigation, empty and access cases. Include a case-level `context` object for consequential comparison settings such as reporting timezone, grain, population or snapshot watermark. Use exact, consistently typed values on both sides, including canonical strings for exact decimals and dates. |
| `deviations` | Use an empty array when there are none. Each entry requires a `control_id`, `disposition` of `adapt` or `omit`, a `reason` and `decision_evidence` paths pointing to the actual scoped decision. An adaptation retains all analytical obligations. An omission can excuse missing cases exercising only omitted controls. Mixed cases retain their output expectations. |
| `unresolved` | Optional array of uncertainties, each with an `id`, `reason` and `evidence` paths. These keep the comparison partial. |
| `no_controls_evidence` | For a static report or other confirmed noninteractive surface, supply the evidence for that observation, empty control lists, and at least one case with the expected displayed outputs. |

For example, a dealer selector can change a dealer subtotal while the all-dealers total holds. A date range may affect both. Capture both totals with defaults, with only the dealer changed, with only the date changed, with both applied, and after reset. Preserve the reporting timezone, selections, persona and grain in the original observations. The [synthetic fixture](../../../tests/test_migration_fidelity.py) shows the full two-control input.

```sh
python3 -I -S -B skills/omni-artifact-accelerator/scripts/migration_fidelity.py \
  --project /absolute/private/engagement baseline --baseline contracts/source-baseline.json
```

The command prints the views, controls, cases, exceptions, `baseline_sha256`, and the exact file pins. Revisions to any referenced source or decision evidence change the baseline identity.

## One-for-one document scope

For a request naming source dashboards to reproduce individually, include `"dashboard_scope":{"source_dashboard_ids":["east","west"],"request_evidence":["inputs/latest-request.txt"]}` in the baseline. Use actual stable source IDs as strings. Give every view its `source_dashboard_id`. The gate checks that every selected dashboard has views, and pins the original request along with source evidence. Keep complete supplied filter URLs and state evidence private.

In the selected design, give each destination an `id`, `journey_id` and `document_key` identifying its local target document. Multiple tabs can share that key. Record the existing purpose, primary action, evidence, drill, return and responsive behavior from the source. The existing `view_coverage` maps each source view to destinations. Every destination must be mapped and each selected source must correspond to exactly one distinct document. The pinned source supplies the presentation. Retain explicit treatment, quality, control, journey and QA obligations. This mapping confers no native write authority.

## Compare the frozen candidate

After candidate freeze, create a separate observations JSON with `schema_version: 1`, the reviewed `baseline_sha256`, the frozen `candidate_sha256`, `controls` and `cases`. Use the candidate digest reported by the stage journal. Each observed control contains its source `id`, a distinct actual `target_locator` and target `evidence` paths. For a repeated control, list each actually observed source view in `source_views`, retaining its corresponding target location in the evidence. Each case contains its source case `id`, `persona`, observed `state`, observed `outputs`, the matching `context` when specified, and target `evidence` paths. Translate native locators to the baseline IDs, preserve the mapping in target evidence, and retain the actual native values. Record how the two principals and query states correspond. A missing observation stays absent.

```sh
python3 -I -S -B skills/omni-artifact-accelerator/scripts/migration_fidelity.py \
  --project /absolute/private/engagement parity \
  --baseline contracts/source-baseline.json --observations evidence/target-observations.json
```

The CLI replays the engagement journal and verifies the frozen candidate files. Inside a gate, call `baseline(project_root, baseline_relpath)` or `parity(project_root, baseline_relpath, observations_relpath, candidate_sha256)` and pass the gate's current frozen digest. Pin the returned dependencies with the review. A stale baseline or candidate binding fails validation. Missing controls, missing cases, components lacking source expectations, state/role/value mismatches, and unresolved source behavior produce `partial`. If all cases are excused and no target case is compared, the result also stays `partial`. A `matched` report covers the supplied observations and lists any explicit exceptions. Verify native behavior, visual fidelity, effective access, publication and business acceptance under their respective checks.

## Verify requested dashboard exports

Use this only for a selected migration dashboard. Respect the [confirmed channels](interview-decisions.md#delivery-for-a-selected-migration-dashboard). An open choice waits for clarification. An absent choice makes no file claim. Keep interactive parity, Apps and other deliverables on their existing paths. Never infer the destination or change one to solve an export issue.

### Before building

1. Check the [renderer and interaction tradeoffs](../../omni-dashboard-designer/references/migration-chart-mapping.md#file-delivery-for-a-selected-migration-dashboard). Review the original, preserve protected edits and test any proposed replacement on a copy.
2. Add `dashboard_exports` to the reviewed source manifest. Key it by source view ID. Each value contains `document_id`, `page` (page instance key, empty string for a flat layout), `placements` (map each container instance key to the source component ID) and `cases` (selected source case IDs). Include every dashboard page and repeated placement. In combined projects leave App-only views out of this map. Record the complete source scope before selecting a representative filter state. Revise the baseline through review if the mapping changes.
3. Use a case with a known, observable output per component and the original persona and filters. Include `timezone` and `data_watermark` in its `context`. If the target uses different identifiers, specify the reviewed `principal_id` or `export_filters` there. Retain source control and access checks. A file observation cannot authenticate an identity.

### Obtain the files

For downloads use the [durable draft export](../../omni-bi-engineer/references/omni-build-export.md#durable-draft-export) for the exact frozen payload and named draft. Set `state_id` to the case ID. Explicitly request one page via `containerPages` for each page, omitting it only on a flat layout. Preserve intent, input pins, receipt and original bytes. Prepare under the existing review gates. When a private preview is unavailable, keep QA open until an authorized operator can provide a matching draft. Never bypass a release check to create evidence.

For scheduled files require the actual delivered attachment and a separate private delivery record. Include `status` of `delivered`, `schedule_id`, `delivery_id`, `channel`, native `candidate_sha256`, `target`, `authorization_ref`, `request`, `state`, `artifact` pin, matching `readback` pin and canonical `readback_sha256`. Use the same request and state fields as a download. Only use an approved test delivery and retain no recipient details. This workflow never creates a schedule or sends a file.

### Review each file

Add a `dashboard_exports` list to the target observations. Each row supplies `view_id`, `case_id`, `channel`, `receipt` and `review`. The last two are distinct private, project-relative file paths. Include one row per planned view, case and required file channel. Keep each review separate.

- Record `reviewer` (the independent QA reviewer ID), `channel`, `case_id`, `page`, native `candidate_sha256`, `artifact_sha256`, `sheet_count` and ordered `sheets`. Use one sheet for PNG. Number sheets from one with `number`.
- For PDF, independently check the page count and page images with an approved offline viewer. On each sheet include the original `pdf_sha256` and a `raster` pin for the corresponding PNG. Pins contain `path`, `bytes` and `sha256`. Image provenance and page count require human review. Without that review keep the evidence pending. Never upload files for conversion.
- Map each sheet's `placements` by instance key. Inspect the plot itself. Record `plot` as [left, top, width, height] in image pixels excluding the title and frame. Record the observed typed `value`, plus booleans `marks_visible`, `labels_readable`, `unclipped` and `no_error`. For source row digests use visible totals or the visible row count. Retain full numerical comparison separately. A title above a blank plot fails.
- Run the same parity check and record QA against this exact iteration. Keep the original evidence immutable. A changed answer, stale capture, missing page or unreadable chart calls for fresh review. A match describes supplied observations only. It grants no access, write, schedule, publish or release permissions.
