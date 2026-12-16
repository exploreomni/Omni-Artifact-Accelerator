# Editable Omni workbook for a Sigma analysis

Use this path for a preservation migration with one verified existing Topic query and either no control or one date control working on the tab. The destination must be explicitly selected as `workbook` in the assessed migration. Keep the [Excel prioritization tracker](migration-workbook.md) separate. When a shared dashboard filter, multi-tile layout or action is required, explain that gap and request a destination decision. Resume any existing write before changing course.

Prefer an authorized, named, workbook-only draft. The helper changes one owned tab and preserves other tabs and their relative order. It has no publish-draft, discard, delete, dashboard conversion, SQL or model-write operation. [Omni Documents v2 creation](https://docs.omni.co/api/documents-v2/create-document) **publishes immediately**. A new workbook requires separate approval of its exact content, identity, model, location and visibility. The serialized create body must include `"containers": null`. Omitting this key requests a dashboard. A [named-draft patch](https://docs.omni.co/api/documents-v2/patch-draft) sends only `queryPresentations`.

## Prepare locally

1. Retain the authorized definition and Topic observation with the route. Complete the normal source confirmation and selected design. Map the source placement, editable fields, calculations, control states, audience and unresolved behavior. Use one owned positive-integer tab key, represented as a string. Never infer write ownership from a matching name.
2. Under the private engagement prepare a JSON spec containing `action` (`patch_draft` or `create`), `document`, `key`, `tab` and `binding` (project-relative JSON path). For a draft include `before`, a project-relative path to a fresh complete inspection. See the [synthetic spec and observation builders](../../../tests/test_analytical_workbook.py) for worked examples. Use real observed values in each engagement.
3. Supply `document` with the published parent or new slug in `identifier`, the selected `draft_id` (null for create), `name`, `folder_id` and effective `visibility`. A new personal document uses null folder and `private`. Visibility describes verified access. It cannot grant or change permissions.
4. Supply the full editable `tab` with `type: query`, `isSql: false`, `name`, `topicName` and `query`. Include selected `fields`, source `table`, a bounded `limit`, typed `filters` and `sorts`, optional `version`, empty `calculations`, `fill_fields`, `pivots`, empty objects for `column_totals` and `row_totals`, and empty-string `userEditedSQL`. Optional `resultConfig.columnOrder` covers all fields. Reuse verified Topic labels and formats. If these cannot match, retain the gap. Avoid silently flattening logic.
5. Compile once and freeze the output as the selected workbook’s primary candidate. Keep inputs immutable. Use a fresh path per revision. The local commands use the existing Python standard library on Windows or POSIX.

```sh
python -I -S -B skills/omni-artifact-accelerator/scripts/analytical_workbook.py prepare --project PROJECT --spec contracts/workbook-spec.json --output deliverables/workbook.json
python -I -S -B skills/omni-artifact-accelerator/scripts/analytical_workbook.py verify --project PROJECT --candidate deliverables/workbook.json --observations evidence/workbook-observations.json
```

### Evidence binding

The `binding` JSON names the route's `source_ids`, source `revision`, exact `target`, effective target `principal`, confirmed `baseline_sha256`, and `query_sha256` for the complete query. Use SHA-256 of `analyst_project.canonical` JSON for structured hashes. Derive `lineage_sha256` from the verified target semantics and `access_sha256` from `{"principal": principal, "access": semantics["access"]}`. Verify effective access independently. A digest proves consistency only.

- Preserve displayed `columns` in order, each with `field`, `label`, `format` (nullable) and `source_field`.
- Set `date_control` to null for a proven static analysis. Otherwise supply `source_control_id`, its target `field` and a typed date `changed_filter` with explicit boundaries. Only this filter changes during replay.
- Derive `result_sha256` per `default`, `changed` and `reset` from complete independent source result rows normalized to the target field names. Use only `default` for a static tab. The helper compares these digests with the selected Sigma capture’s independent case rows and verifies each target context. Preserve exact types, row ordering, grain, timezone, population and persona. Recheck unstable results at a common snapshot before qualification.

Shared context contains `target`, `target_revision`, `principal`, `document`, `access_sha256` and `lineage_sha256`. A draft inspection adds its `revision`, `workbook_model_id`, `draft_conflict: false`, `has_dashboard: false`, `has_app: false` and full `state` with model ID, name, tab data/order and unrelated content. Use normalized metadata outside the state for changing revision and effective-model IDs. Require actual inspection of the document type, draft ownership and branch. An omitted or empty layout alone cannot establish the type.

### Verification

Retain `candidate_sha256` of the plan file bytes, `phase` (`candidate`, `draft` or `published`), `image` and `runs` in the observations object. The image is a structured readback. It includes shared context, `phase`, `state`, `revision`, `workbook_model_id`, `has_dashboard`, `has_app`, effective `columns` and `editable`. A candidate preview is evidence only for that candidate. Supply separate evidence from the actual named draft or published document when available.

Each run records `scenario`, `key`, `principal`, `revision`, `workbook_model_id`, observed `context` including timezone, watermark and population, exact executed `query`, `complete` and `rows`. Run the saved query exactly, then the changed filter and reset in sequence when applicable. Missing states, incomplete results, unrelated edits, different sorts, lineage drift and metadata differences block verification. Keep normal migration observations, visual coverage, effective access checks, independent reviews and business acceptance separate.

## Qualified host integration

The CLI is offline. Only a trusted in-process host can call `apply(root, candidate, host)` or read back a pending write via `reconcile(root, candidate, host)`. An installed CLI, connector name, local file, chat selection or test double supplies no live authority. Qualify the transport independently per environment. If unavailable, retain the local candidate and identify which capability is missing. The helper uses the shared project lock and portable file operations, with no dependency on the packaged POSIX CLI transport.

The host must implement these callbacks. Never resolve one from project input.

- `capabilities(binding)` returns independently checked `qualified`, `transport`, `principal`, `target` and an `operations` list of supported callbacks. Verify identity and authorized query/read scope at every invocation.
- `authorize(binding)` authenticates a fresh user decision and exact owned query key. Return `authorized: true`, `binding_sha256`, named `approver` and a private approval `reference`. Honor the frozen request and separate immediate publication from draft-only authority. Serialize competing writers and enforce revision checks at the final operation.
- `inspect(binding)` returns the complete current draft inspection or the shared context plus `identifier_available: true` for new creation. Detect stale or unowned drafts, ambiguous ownership, access changes and pending operations before mutation.
- Implement just the authorized `patch_draft(binding, body_bytes)` or `create(binding, body_bytes)`. Send those exact bytes once to the fixed route under the verified tenant. Return HTTP `status`, `identifier` and, for a draft, `draftIdentifier`. Preserve the caller's principal and no additional privileges. Never retry an uncertain write.
- `readback(binding)` returns the observed image. `run_query(binding, revision, workbook_model_id, scenario, query)` runs the exact requested query in that context and returns one observed run. Read back effective field metadata and actual query data independently of the expected results.
- `confirm_write(binding)` is required only on recovery. Return the binding digest only after independently correlating the exact attempted operation with its remote outcome. A matching slug alone is insufficient.

The private `evidence/analytical-workbook-intent.json` records `outcome_unknown` before transport. A timeout, conflict or failed readback requires reconciliation. Never erase the intent or another user's draft. A verified outcome retains the private observations and prevents duplicate delivery. The initial pilot supports one delivery per engagement. Never copy private query results, credentials or host messages into diagnostics.
