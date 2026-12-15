# Verifying a Looker dashboard in Omni

Use the tile comparison alongside the numerical, rendered, interaction and access lanes. It produces one result for each selected tile query, including individual source queries inside a merged tile. The dashboard builder separately verifies the combined merge behavior, visual layout and controls. All paths below are examples inside a private engagement. Use the operator's existing source-read and query grants for each action.

## Inventory the selected tiles

From the translator's scripts directory, run the following against a checked Looker capture. Repeat `--tile` for each selected tile. Omitting it uses the capture's element scope.

```sh
python3 -I -S -B looker_parity.py plan \
  --capture /private/run/source/capture-000009.json \
  --tile selected_tile --directory /private/run/tile-plan
```

`plan.json` includes the source dashboard ID, tile and component identities, query definition hashes, source fields, filters, table calculations, original placements, visual metadata and a builder handoff per tile. A missing merge definition, uncertain filter listener or unsupported source shape remains visible. The plan writes a validated SQL-format capture request alongside each executable binding. Acquire each request through the existing scoped capture host. For a separately approved direct read, use the capture command.

```sh
python3 -I -S -B looker_capture.py capture \
  --request /private/run/tile-plan/ACTUAL_BINDING.json \
  --directory /private/run/sql-1 --allow-source-read --allow-source-compile --token-stdin
```

The approved host supplies the token on stdin. For dashboard render evidence use the original scoped dashboard or tab render request through the same capture host with its separate source query grant. Keep the original PNG and dashboard state. SQL generation and CSV evidence alone do not verify appearance. [Looker capture and render contracts](looker-source-contract.md)

## Run each side under matched access

Run the shared migration preflight with independently observed source and target identities, row-access predicates and effective visible populations. A verified unrestricted pair needs separate observations for each identity. Retain the preflight result privately.

The `looker-parity-spec.v1` manifest binds the following inputs. Both clone- and capture-based preflights must explicitly cover the raw file SHA-256 of this original capture and its source origin. Execution and comparison also require the observed target origin and model ID. Supply the preflight file to `plan --preflight` to check the binding during inventory as well. Every file reference is a relative `{path,sha256}` object. Put the manifest beside its private inputs. The examples and fixture in the source tree use fictional data.

| Input | Contents |
| --- | --- |
| `capture`, `scope` | Checked metadata capture and exact scoped element IDs. |
| `preflight` | Shared `migration-preflight.v1` result with matched principals and access. |
| `target` | `instance_url`, `model_id`, `topic`, `table` and an explicit `branch_id`. A JSON null branch selects main. |
| `topic_defaults` | Capture of this target's defaults. Contains the same `target`, `profile: omni-query-typed-v1`, explicit `filters` and `filter_contract:{version,reference,supported}`. An observed empty defaults list is valid. The capability list uses signatures such as `number/LESS_THAN`, `composite/AND`, `null` and `boolean`. |
| `cases` | Dictionary keyed by emitted `binding_id`. Each executable case has `compilation`, `mapping`, `columns`, `profiles`, `freshness` and `observation` inputs. |

The case's `mapping.fields` covers every selected source field and preserves its order. `mapping.filter_map` is keyed by source filter field with `{source_value,target_filter}` for each effective filter. A target filter is a reviewed typed meaning, for example `{"field":"items.qty","type":"number","op":"gte","value":5}`. The harness checks the recognized Looker source expression and lowers it to the exact target profile, combining explicit Topic defaults with all matching query conditions. It preserves NULL distinctions, requires a right-hand date for BEFORE, uses a dedicated null filter for dates, and requires independently anchored bounds on relative periods. A version or filter shape absent from the destination capability evidence keeps the case open. Check the actual destination filter schema and generated predicates under the effective user. [Omni query filter reference](https://github.com/exploreomni/omni-agent-skills/blob/main/skills/omni-query/references/filter-expressions.md)

An already-qualified Python host calls `looker_parity.run_bound(root, spec, binding_id, host, directory)` to execute the pair. The host must independently authorize the exact compiled SQL digest, source model, the two read-only identities, visible populations, target origin/model/branch and allowed operations. It implements:

- `authorize(scope)` checks the exact operation grants, including the SQL Runner query registration and warehouse-read permissions.
- `reserve(stable_key, scope)` atomically reserves the entire attempt before any POST and refuses duplicate or uncertain attempts. The local runner also records an immutable execution intent. Reconcile uncertainty before another submission.
- `request(side, method, path, body)` uses the fixed source or target client and returns `(HTTP status, exact response bytes)`. Requests register the exact retained SQL in the original model, run that registered query as CSV and execute the checked semantic query through Omni. The target branch sits at the top level of the request. Credentials, destinations and connector implementations remain host controlled.
- `observe(side, scope, result_file_pin)` supplies independently grounded principal identity, effective scope and applied predicates, the executed query digest, watermark, timezone, completeness reference, raw row count, observed effective row limit (`null` for a confirmed unbounded service response), cutoff state and destination identifiers. Returning the request's assertions without observing the result does not establish equivalence.
- `collect_watermarks(root, spec, binding_id, lineage_pin, host, directory)` accepts reviewed complete base-table lineage and calls the approved host's `latest_date(table, date_field, scope)` once per table. It writes `freshness.json` with observed dates and owners. A retained equivalent observation may also be used.

The host must constrain the database connection to read-only execution. SQL Runner passes SQL to its database, and registering a runner query creates a source-side query resource. A metadata or compilation grant alone does not authorize this work. Source row-access SQL is sent byte-for-byte. If suitable principals cannot be matched, resolve that gap before running. For operator-assisted transfers, retain the same exact runtime and file bindings as the checked host observation. [Looker SQL Runner query creation](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/Query/create_sql_query) · [SQL Runner execution](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/Query/run_sql_query) · [Omni Query API](https://docs.omni.co/api/queries/run-query)

## Compare and hand off

For like-for-like dashboards, follow [dashboard visual parity](../../omni-artifact-accelerator/references/dashboard-visual-parity.md) from source baseline through compiled tile settings, render review and the published build stamp. Numeric parity and saved-query execution each have a separate receipt.

```sh
python3 -I -S -B looker_parity.py compare \
  --spec /private/run/compare-spec.json --directory /private/run/comparison
```

Each observation records `schema_version: looker-parity-observation.v1`, `binding` from the actual compiled SQL and target request, and `observations.source` and `observations.target`, each containing a pinned file relative to that observation and its runtime evidence. The result distinguishes arithmetic matches, unmatched duplicates or values, inconclusive execution, verified ties and evidenced source failures. It includes source, target, preflight, defaults and request digests for review.

For a confirmed mismatch, `arithmetic.diagnostics` reports unmatched row counts in each direction, exact rows unique to each side and shared rows whose occurrence counts changed. If both sides contain the same distinct rows, the receipt identifies a duplicate-count difference. For equal-size groups sharing the same nonnumeric values, the harness checks whether each numeric distribution fits its declared tolerance and whether NULL counts agree. A diagnostic can report up to 16 zero-based column ordinals per condition, alongside the total affected column count. Diagnostics expose counts and column positions. Raw identifiers, field values and sample rows stay in the private captures. An explicit budget limits optional numeric detail; the underlying multiset comparison still covers the admitted population. Suggested investigations remain separate from observed differences, since these observations alone cannot establish an upstream cause.

Each column mapping binds the captured `source_field` and selected `target_field` to the decoded result names `source` and `target` and their `type`. Account for every selected field, pivot axis and supported calculation. Numeric tolerance requires a nonnegative `absolute_tolerance` and a recorded `basis`. Duplicate rows retain multiplicity and require one-to-one matches. The CSV profile supplies exact ordered headers, a declared null token and one mapping per ordinal. A pivot measure maps each occurrence to `{ordinal,field,pivot:{dimension:value}}`. This allows repeated header text while preserving every cell, null and duplicate. Retain subtotal rows as explicitly identified rows. Unsupported subtotal and calculation semantics remain open.

A stale table reports its owner, observed maximum and the last common loaded boundary. Compare a separately captured, equal half-open window before using that result. A clipped result can use `narrow --spec narrow.json --directory ...` with a pinned `capture`, `binding_id`, ordinary `control` and reviewed `values`. This emits a new source request and matching target filter intent for a strict subset. It never certifies the original population. For an order tie, provide a `cutoff` pin holding the comparison `binding`, independently established `observations_complete:true` and `cohorts:{key,descending,limit,source,target,reference}`. The harness checks both sorts, all rows above the boundary, full captured cutoff cohorts and membership of all observed differences.

A failed source request that is ambiguous, inaccessible or missing evidence stays inconclusive. Corroborated source-definition failures can identify a working substitute from a separately matched binding. The owner must approve its semantics. When every scoped tile is demonstrably broken, the receipt can suggest retirement for review. It cannot retire a source.

For a builder handoff, run `fidelity --spec visual.json --directory ...` with `capture`, `scope` and `metadata` keyed by binding ID. Each metadata pin captures a `reference`, `fields` keyed by source field with `target,label,type` and a `palette_catalog` mapping observed collection or palette IDs to colors. Output records source headers and order, explicit color overrides, conditional rules in first-match order, missing versus empty field lists, inferred-control gaps, template link fields and attribute-dependent Liquid. For a supported single `pivot_offset(${field}, n)` calculation it emits `OMNI_PIVOT_OFFSET(${field}, 0, n)` for builder verification. For a destination that explicitly qualifies `Omni.OMNI_PIVOT_OFFSET/3`, the numerical harness emits the three typed AST operands and selects the calculation in `query.fields`. Pivot execution retains the original SQL Runner baseline and separately requests Looker's native query CSV with table calculations enabled. It binds this additional request before ordinal unpivot. More complex expressions, link targets, Liquid and opaque configurations require explicit review. [Omni query calculation objects](https://github.com/exploreomni/omni-agent-skills/blob/main/skills/omni-query/references/table-calculations.md)

The functional test `tests/test_looker_parity.py` is a complete synthetic example of the private manifest, approved host interface, preflight, SQL compilation, original CSV files, scoped query and recomputed receipt. A synthetic success qualifies the local path. Native visual fidelity, combined merged results, restricted-user access and business acceptance require their own observations.

## Local comparison budgets

The bounded reader currently admits up to 100,000 decoded rows per side, 256 comparison fields, 1,000 CSV positions and 160 candidates within one ambiguous multidimensional tolerance group. The watermark helper accepts up to 128 base tables per lineage. These figures describe this helper's memory and work budgets. The effective service limit, retained result size, stale interval, expected all-values control behavior, palette, acceptable tolerance and target capabilities must come from the actual source, destination and project evidence. Exceeding a local budget leaves the case open. Use a separately evidenced narrower comparison if needed and retain the original scope in the record.

### Rebuilt merged tiles

When multiple captured Looker source queries map to one rebuilt saved Omni presentation, set `rebuilt_merges[element_id]` in the comparison spec to a pinned `rebuilt-merge-comparison.v1` record. A component mapping marked `merge.rebuilt: true` selects the same route. Legacy `merge.rebuilt_on` accepts true, nonempty text or a nonempty list of nonempty strings. The marker selects the combined check and cannot supply its result. The normal run helper refuses an individual component-to-combined-tile comparison. The original component order and query fingerprints come from the captured merge definition.

The record binds the original capture, component binding IDs and hashes, state, model target, preflight, exact candidate or published readback and saved query key. Its source and target pins point to independent observations of the combined Looker result and the exact saved Omni query. Supply the full projected row mapping, result file and profile on each side. Include the effective principal, access-scope digest, filters, population completeness, count, grain, unmatched rows, totals, cutoff, timezone and watermark. The source runtime's request hash covers the captured merge definition and dashboard state. The target's covers the saved query. A comparison reuses the ordinary multiset and tolerance checker. It exposes a separate `merged_results` entry and keeps unresolved merges on the handoff. An unattended component skip cannot produce a match. See [the end-to-end merged fixture](../../../tests/test_looker_parity.py).

### Registered Looker custom visualizations

For a like-for-like dashboard migration, match the effective source `vis_config.type` to the visualization ID in the LookML project manifest or the Looker Admin Visualizations page. A chart title, an unfamiliar type, and its screenshot alone cannot establish plugin identity. The metadata can come from an approved offline export. [Looker manifest visualization fields](https://docs.cloud.google.com/looker/docs/reference/param-manifest-visualization) and [Looker Admin visualization IDs](https://docs.cloud.google.com/looker/docs/admin-panel-platform-visualizations).

In the fidelity recipe, add the optional `custom_visualizations` map keyed by the exact captured type. Each value is a private `{path, sha256}` pin. Reuse one pin for all placements of the same registered type. For example, the pinned evidence for a project registration can contain

```json
{
  "origin": "looker_manifest",
  "source_instance": "https://source.example",
  "project": "example",
  "visualization": {"id": "range_bands", "file": "visualizations/range_bands.js"}
}
```

Use the exact `source_instance` from the capture. The visual ID must match directly or match the captured `project::id` when the registration identifies that project. A manifest entry supplies its `file` or `url`. For an Admin registration use `origin: looker_admin` with the captured `id` and `main` entrypoint. The accelerator uses the entrypoint as registration evidence and never executes the source plugin.

For each affected placement, use the governed Looker visual compiler with `code_chart.need: source_plugin` and `source_registration_sha256` set to that pin's digest inside `code_chart`. The source registration justifies the custom renderer even when a native chart could resemble it. Supply the preservation `reason`, `interaction_tradeoff`, `renderer: omni-custom-vis`, the inspected `chart_type`, and the reviewed `config` containing the custom visualization module. A Vega-Lite code chart can still qualify for a separately evidenced feature of a built-in source chart. A registered source plugin requires an Omni Custom Visualization. Bind the query's field types through its source-to-target mapping or reviewed model reference. QA replays the source evidence, compares the saved custom configuration with the reviewed configuration, and requires the usual data and render evidence. An ambiguous registration or unavailable custom equivalent remains open. If an analyst changed the tile, the compiler preserves the live content and QA reports any outstanding mismatch.
