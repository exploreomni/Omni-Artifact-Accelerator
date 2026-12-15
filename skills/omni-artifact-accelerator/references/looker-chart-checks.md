# Looker dashboard migration chart checks

Use these instructions only for a Looker migration targeting an Omni dashboard. Keep the selected surface and migration treatment. The Looker fidelity contract identifies the source during compilation and review. Inventory and repair use the migration project, dashboard surface and source platform from routing or verified source records. A folder name alone cannot select this path. Keep captures, snapshots, observations and results in the private engagement.

## Choose the renderer before freezing queries

Prefer native KPIs and editable charts for equivalent Looker visuals. Preserve a registered source plugin with its reviewed custom binding. Record the specific missing capability, reason and interaction tradeoff for every generated code chart. Check existing analyst edits against the last published tile hashes before writing. A review of a neighboring tile gives no permission to replace one.

For a point map, supply the location's `type` as `location` and its label. Bind its `target` to distinct numeric `latitude` and `longitude` model fields. If using source SQL, provide the pinned field metadata as in this example.

```json
{
  "type": "location",
  "label": "Site",
  "location_sql": {"latitude": "${TABLE}.LAT", "longitude": "${site.longitude}"},
  "coordinate_fields": {"site.LAT": "places.lat", "site.longitude": "places.lon"}
}
```

Direct references can also be a comma-separated pair, latitude first. The translator looks up each reference without executing SQL. Conflicting or computed references need review. Give the parity mapping the resolved coordinate pair for that source field and compare both numeric components using separate observed source positions. Preserve the source grain, access context, filters, aggregates and row counts. If the model lacks the fields, request a shared-model review through DMA.

Set visible fields' `role` to `dimension` or `measure`. For value coloring use the first visible measure, then the last eligible dimension after the label. For fixed coloring supply the source hex color. The query carries both coordinates as hidden columns. Tooltips follow the visible source order.

Supply `model_reference`, numeric `model_fields` and a reviewed `map_example` on the placement. The example contains a saved outer `vis_config` with `chartType` equal to `map`, an `observation_ref` and `paths` mapping latitude, longitude, tooltip and color to key arrays within the inner config. To reuse it, include the original `reference_fields` with those four roles. Use the compiler's `fingerprint` of the example excluding `observation_ref` and `sha256` as its `sha256`. Preserve the slot types, tooltip count and color role. Only the reviewed slots may change. [Synthetic bindings and rejection cases](../../../tests/test_looker_maps.py) illustrate the format. Never substitute a test template for a saved native example.

Under `map_checks[query_key]`, pin a `looker-point-map-observation.v1` capture of the actual map. Include `phase`, `target`, `candidate_sha256`, `readback_sha256`, `tile_key`, `config_sha256` of the outer visConfig and `query_sha256`. Verify the street basemap and record `street_basemap` as true with observed `before` and `after` states. Each state contains a `center` pair in latitude, longitude order and numeric `zoom`. Demonstrate both pan and zoom. Missing evidence holds review. Region-only lookups remain a table preview with an explicit QA hold.

## Check the calendar and the saved result

A projected `[date]` is a calendar day. Supply model metadata and retain the original `looker_type` or `source_type` when a target is text. Resolve ambiguous metadata before compiling. Use the packaged calendar helper for all new DATE reads. Never adjust a tick by one day. A reviewed existing ISO-text module can use an exact split into year, month and day followed by a local constructor. A TIMESTAMP retains its instant. Use UTC for the Vega scale and labels. A custom module can declare UTC or America/Chicago for the timestamp helper.

Follow [custom chart marks and tooltips](dashboard-visual-parity.md#custom-chart-marks-and-tooltips). For each Looker fixture add `query_result_evidence` pointing to the actual saved-query result JSON array. The saved audit must hash those exact bytes. Use those same ordered rows in the fixture. Include the types for every query field and pivot dimension, with one long-form row per observation. Keep a stable unique record ID for the Vega probe.

- Run the qualified observer in Chicago, UTC and Tokyo for DATE data. The `looker-calendar.v1` input contract supplies midnight-UTC Date objects to Vega and ISO days to `mountLooker({data, column})` for modules. The helper tests also exercise epoch milliseconds.
- Compare first, last and peak coordinates and tooltips. Record visible calendar label text through Vega `ticks` with `day` and `label`, or per-mark DOM `tick`. Set `probe.axis_mark_name` to identify the temporal axis when its calendar ticks are numeric epoch milliseconds. Keep the axis bound to dates.
- Specify the source presentation in `probe.axis_format`, `tick_format`, `value_format` and optional `value_prefix` or `value_suffix`. Defaults are `%-m/%-d/%Y` and grouped numbers. Use `timestamp_format` of `en-US` for the JS timestamp helper. A missing time-zone database or unsupported label format needs review.
- After publication pin a separate `looker-chart-hover-observation.v1` under the hover record's `observation_evidence`. Bind the same eight identity fields as for map observations, plus `renderer`, using the chart binding's config hash. Include `method` of `native_point_hover`, actual `zone` and the displayed `tooltip` object with `axis` and `value`. The known row uses the same saved-result pin as the fixture. Missing or conflicting evidence holds a changed chart. Untouched protected tiles keep the existing static-only path.

## Inventory and repairs

Run the [folder inventory](dashboard-visual-parity.md#audit-and-rebuild-custom-charts) first. Check both coverage and `looker_date_review.status`. A complete scan can still contain unsafe or untyped charts. The queue includes known owners, revision, original hash, findings and the next step. Retain unknowns for review. For an older captured folder, record the verified source platform on its page records. A migrated Look can use `look_id` in place of `dashboard_id` in the portfolio. Rebuilds require a verified dashboard capture containing that one Look. An isolated Look without such evidence can still be audited.

For each reviewed tile copy only its proposed `repair_request` into the [repair dry run](dashboard-visual-parity.md#repairing-an-analyst-authored-tile) and add `--looker`. Check the exact diff and the note for the owner. A missing or ambiguous match leaves the tile alone. The dry run makes no native calls and sends no messages.

Only a qualified, separately authorized host can use `RepairWorkflow(host, looker=True)`. Preserve the full source snapshot. The host creates a unique private `zz-` copy with the folder omitted, checks its identity and privacy, and verifies saved data and a known rendered point before live approval. After an interrupted creation, use `reconcile_copy` with the durable `copy_intent`. Confirm ownership before separately approved cleanup. Never retry an uncertain write automatically.

A main draft or HTTP 409 holds that document. Use the reported draft identifier and same-tenant UI link to check ownership. Save and compare the complete draft against published content even when it looks unchanged. Retain the snapshot and obtain separate named approval bound to the current draft before archiving. Keep the [combined comparison](../../omni-artifact-translator/references/looker-tile-parity.md#rebuilt-merged-tiles) for rebuilt merges.
