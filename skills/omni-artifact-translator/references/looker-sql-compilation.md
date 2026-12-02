# Capture generated Looker SQL for a migration

Use this route when a migration needs the physical tables or calculations behind specific dashboard tiles and the authored definitions are unavailable. Work in a private engagement folder beside the checkout. A BI Archive, a LookML subset, and SQL compiled by Looker can each contribute evidence. Label each with its origin. Looker documents SQL as a result format that returns the generated statement without executing the data query. [Saved query API](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/Query/run_query) · [Inline query API](https://docs.cloud.google.com/looker/docs/reference/looker-api/latest/methods/Query/run_inline_query)

## 1. Select a dashboard and the states that matter

Start with dashboard and tile IDs. From the dashboard controls, tile listeners, saved query and available Explore metadata, identify which defaults and parameter variations could change the SQL. Pick representative values for each relevant branch and add multi-control combinations only where the behavior depends on them. Record the requested timezone, locale and source principal. Mark an unavailable source revision with JSON `null`. Each dashboard gets a default case automatically. The plan also lists discrete options found in dashboard configuration. To include additional one-control-at-a-time variations, explicitly set the dashboard's `auto_control_limit` from 1 to 16. The default of 0 keeps execution within the named cases.

For example, a reviewed intake could contain the following synthetic scope. Use the actual IDs, API origin, identity and review references for an engagement.

```json
{
  "schema_version": "looker-compile-intake.v1",
  "context": {
    "source_instance": "https://looker.example.invalid",
    "expected_user_id": "user1",
    "principal_ref": "reviewed-viewer",
    "authorization_ref": "local-review",
    "source_revision": "reviewed-model-revision",
    "timezone": "UTC",
    "locale": "en-US",
    "data_time_policy": "fixed fixture",
    "evidence_mode": "synthetic_fixture"
  },
  "dashboards": [{
    "id": "inventory::exceptions",
    "element_ids": ["tile-trend"],
    "cases": [{"state_id": "east", "controls": {"Site": "East"}}]
  }]
}
```

`controls` uses dashboard filter names. `parameters` uses source fields whose bindings the retained query or tile listener can establish. Omit `element_ids` to inventory the selected dashboard. An unbound parameter, missing listener, ambiguous saved query or merged result becomes an explicit gap. A known branch with no usable definition can also be recorded in the dashboard's `definition_gaps` list with `element_id`, `state_id`, `kind` (`unseen_branch`, `materialized_table_only` or `source_file_required`), `required_source`, and a supporting `reference`.

## 2. Reconcile the local evidence

Run the local planner, supplied-file checks and exporter from the reviewed checkout. The [native Windows preview](../../../docs/windows-setup.md) supports those offline steps with existing files. Live `capture` and its MCP server require the qualified POSIX runtime. If a Windows engagement already has the captures, pass them directly to planning and handoff. Write each new plan to a fresh private directory. Replace the uppercase paths with private engagement paths. Consult separately retained Explore metadata to select cases and interpret fields, joins and access filters. The planner reads dashboard and query captures directly. Its metadata capture covers the dashboard and its Look, query and merge dependencies.

The planner reads local files and prints a path and counts. Its `plan.json` lists every requested state, the reason for its status and any generated request filename.

```sh
tools_dir=skills/omni-artifact-translator/scripts
python3 "$tools_dir/looker_compile_plan.py" --request INTAKE.json --directory PLAN_1 \
  --archive BI_ARCHIVE
```

Omit `--archive` when there is no archive. Pass one `--capture CAPTURE.json` per retained capture from the same scope. The planner reads the archive's `manifest.json` and follows the SQL path attached to each selected tile. Archive SQL with unknown capture context remains useful for inspection. To count it as coverage, supply `--archive-receipts RECEIPTS.json` with an independently reviewed, matching record for the exact query, SQL bytes and state. Never fill in missing provenance from the current user's settings. The receipt format is `looker-archive-sql-receipts.v1` with `archive_manifest_sha256` and `rows`. Each row supplies these fields:

| Group | Fields |
| --- | --- |
| Source binding | `dashboard_id`, `element_id`, `state_id`, `source_query_id`, `source_query_sha256`, `query_fingerprint` |
| Archived bytes | `sql_path`, `sql_sha256`, `receipt_reference`, and the original `evidence_mode` |
| Compiler context | `context` from the original observation, including source instance, API version, observed user, workspace, revision and requested state |

When definitions are missing, the first plan can return metadata requests. Run each such request under the existing read grant in its own capture directory. Use the host's approved secret mechanism to feed the existing access token directly to stdin. Keep all tokens outside chat, arguments, inputs and source control.

```sh
python3 "$tools_dir/looker_capture.py" capture --request PLAN_1/METADATA_REQUEST.json \
  --directory METADATA_DIR --allow-source-read --token-stdin
python3 "$tools_dir/looker_compile_plan.py" --request INTAKE.json --directory PLAN_2 \
  --archive BI_ARCHIVE --capture METADATA_DIR/RETURNED_CAPTURE.json
```

## 3. Compile only the missing states

The planner uses the retained tile's saved query for an unchanged definition. For an alternative state it derives an inline request from the same saved definition and changes only the reviewed filter bindings. It retains the request fingerprint and verifies the original query hash. Requests for a given state can include multiple tiles. Inspect the actual changes and expected call count before dispatch. The estimate counts SQL generations. Each capture also reads the identity and brackets the dashboard and its query dependencies with metadata reads before and after compilation. Budget for those reads when sizing a dashboard wave.

```sh
python3 "$tools_dir/looker_capture.py" capture --request PLAN_2/COMPILE_REQUEST.json \
  --directory COMPILE_DIR --allow-source-read --allow-source-compile --token-stdin
python3 "$tools_dir/looker_capture.py" check --capture COMPILE_DIR/RETURNED_CAPTURE.json
```

Use one directory per request and the envelope filename actually returned. A partial capture can be resumed under the ordinary [capture rules](looker-source-contract.md). The packaged MCP runner checkpoints between operations to fit its time limit. A checkpoint with `progress_stalled=true` needs operator review before another resume. Preserve a denial, unknown submission outcome or source drift for reconciliation. Re-plan with the metadata capture and all completed compilation captures. Matching evidence can satisfy repeated tile obligations while preserving their separate identities. Review each unresolved row and request the smallest missing source definition. A materialized table name alone leaves its defining SELECT and persistence rules open.

## 4. Hand state-specific findings to the modeler

```sh
python3 "$tools_dir/looker_compile_handoff.py" --request INTAKE.json --directory PACKET_DIR \
  --archive BI_ARCHIVE --capture METADATA_DIR/RETURNED_CAPTURE.json \
  --capture COMPILE_DIR/RETURNED_CAPTURE.json
```

Repeat the same archive, receipts and capture inputs as the final reconciliation. The private packet contains `packet.json` and one file per distinct SQL digest. Coverage keeps observed, unresolved and out-of-scope cases. Review the SQL alongside Explore fields, joins, measures, access filters and parameter metadata. Compare compiled variants to isolate a parameter's effect. Record physical tables, joins, measure behavior and branch differences against the specific case that supports each observation. To include those findings, map `case_id` to a list of `{"kind":"parameter_effect","description":"..."}` records in a local JSON file and rerun the exporter with `--observations FILE` and a new packet directory. Keep generated SQL and its filter literals in private storage.

Register the resulting packet with the existing DMA engagement:

```sh
python3 DMA_CHECKOUT/skills/data-model-accelerator/scripts/guided_workflow.py \
  record-evidence --run DMA_RUN --kind looker_compiled_sql_evidence \
  --path PACKET_DIR/packet.json --no-render
```

DMA can use the observations in a draft Topic. A branch that was never selected, an imported view definition, or a backing PDT may still need authored source. A predicate compiled for the API identity describes that observation only. Reconcile results and allowed/restricted personas separately before accepting the migration. Resume artifact work against the reviewed Topic and field IDs in the standard [DMA handoff](../../omni-backend-handoff/references/cowork-contract.md).
