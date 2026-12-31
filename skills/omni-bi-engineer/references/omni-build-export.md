# Omni native build, readback and export

Use this with the [connected migration workflow](../../omni-artifact-accelerator/references/connected-visual-migration.md). Confirm the selected operation in the installed CLI or connected MCP tool. Its availability on a given tenant requires a separate check.

## Resolve the dashboard draft destination

For each migrated dashboard, match the source dashboard ID to its intended Omni destination. An approved Topic, model branch or folder identifies where content belongs. Editing a native draft also needs a **parent document ID**. Reuse the destination decision in the engagement when one exists.

| Destination | How to proceed on a draft-only request |
| --- | --- |
| Existing parent and matching active draft | List the drafts **on that parent**. Verify the draft ID, branch, workbook model and freshness. Read the named draft, prepare the owned changes and apply the authorized patch to `/api/v2/documents/{documentId}/draft/{draftId}`. The included helper supports this route. [List drafts](https://docs.omni.co/api/documents/list-document-drafts) · [Edit named draft](https://docs.omni.co/api/documents-v2/patch-draft) |
| Existing parent, no draft for the intended workspace | A qualified operator or transport can make the reviewed first patch with `PATCH /api/v2/documents/{documentId}/draft` (`documents v2-patch-draft`). Include the intended `branchId` in the body for a branch draft. Omitting it targets the main draft. Capture the returned `draftIdentifier`, list and read it back, then continue with the named-draft helper. On a conflict, reconcile drafts on the same parent and branch before another write. [Create and patch a draft](https://docs.omni.co/api/documents-v2/create-draft-and-patch-document) · [Read draft](https://docs.omni.co/api/documents-v2/get-draft-state) |
| Destination undecided or a brand-new document required | Ask which existing parent to use. If the user needs a new document, explain that `POST /api/v2/documents` publishes its initial state even when the content is empty. Ask separately about that specific published shell, model, intended folder and visibility. A subsequent draft can hold the migrated content. While the destination is unresolved, prepare the source-matched layout, queries, controls and reviewed payload locally. [Create and publish a document](https://docs.omni.co/api/documents-v2/create-document) |

Use the published schema, command help and readback from the designated parent for payload examples. If the parent is inaccessible, report the exact operation and missing access. An inaccessible parent or missing draft ID gives no evidence about other dashboards. Using an unrelated document or creating a sample artifact to infer the schema would broaden the request.

## Select the transport

MCP can discover content, list saved queries, run queries and download dashboards through `searchContent`, `listDocumentQueries`, `runSavedQuery`, and the `startDashboardDownload` / `checkDashboardDownload` / `fetchDashboardDownload` sequence. `askOmni` can build dashboards: edits to existing dashboards land in drafts, but **new dashboards publish immediately**. App reads and draft writes have separate tools; MCP `publishDraft` is app-specific and publishes the entire shared draft. Do not use it as a generic dashboard publisher. [MCP tools](https://docs.omni.co/ai/mcp/tools)

For controlled dashboard construction, prefer the configured CLI's document v2 workflow or its corresponding documented API. Inspect `omni documents v2-get`, `v2-get-draft`, `v2-patch-draft`, `v2-create`, and `v2-publish-draft` schemas. Old `documents update` and `put` commands were removed. App CLI commands are explicitly **alpha**, although Apps themselves and other document commands are described as stable. [Document commands](https://docs.omni.co/developers/cli/commands/documents)

The instance's `/api-explorer` and `/openapi.json` expose the current API contract. Use them to resolve payload structure, allowed fields, effective identity and response semantics instead of copying old examples. [API Explorer](https://docs.omni.co/api/api-explorer)

## Preparation and execution

The included [native draft helper](../scripts/omni_native.py) implements the bounded named-draft path below. Other operations still require a separately qualified tool or operator handoff.

If an existing target has a shared draft and the available tools cannot reliably inspect/read back that draft, prepare a local specification and obtain a qualified execution path or operator handoff. Download availability alone does not establish a safe authoring path.

1. Verify tenant, principal, model, destination and authorization. Inspect an existing target's current published state and draft, including other editors' changes. Save a recoverable before-state with exact IDs. Choose a dedicated development target when that matches the requested work.
2. Freeze the source-to-field/query crosswalk. Validate source and target rows independently before styling. Use a stable source placement → target tile identifier map; names alone are unsafe identities.
3. Inspect the current command help and request schema. Draft a request containing only selected tiles, queries, containers/layout, controls and theme references. Use request files, not shell interpolation of source strings. Do not embed secrets or customer rows in reusable scripts.
4. Use the route in the destination table. Record the exact document/draft IDs and the principal and model for readback. Confirm any dry-run, idempotency, rollback or compare-and-swap support before relying on it.
5. Preserve unrelated content and shared draft changes. Reconcile a conflict or uncertain outcome by reading state before retry. Match retained identifiers/content hashes to avoid creating duplicates after a timeout. Never use delete-by-name cleanup.
6. Retain the actual response and native readback. Check fields, query IDs, controls/listeners, layout, formatting and source mapping. Feed current native validation errors to the responsible owner; do not silently drop unsupported payload properties.
7. Export the exact candidate, compare, and only then execute separately required publication. Reread the published content; a write response alone is not the entire verification.

## Export the candidate that was actually built

The dashboard download API supports published content, drafts and individual tiles. Request `POST /api/v1/dashboards/{dashboardId}/download`, retain the job ID, poll status, then retrieve its file. Bind `queryIdentifierMapKey` for a tile, `filterConfig` for state and `containerPages` for the intended page; page-selection rules differ by format. A whole-dashboard PNG/PDF otherwise defaults to its first page. PNG/PDF provide visual evidence; CSV/XLSX or single-tile JSON provide result evidence. Only one concurrent download per dashboard/user is allowed; reconcile its existing job instead of resubmitting. [Download contract](https://docs.omni.co/api/dashboard-downloads/initiate-download)

The CLI exposes `dashboards download`, `download-status`, `download-file`, and filter inspection. Inspect command help and schema for the installed version before constructing a request. Do not assume the MCP wrapper exposes every REST option; use CLI/API when exact draft, tile or filter selection requires it. [Dashboard commands](https://docs.omni.co/developers/cli/commands/dashboards)

For each export retain document/draft/tile IDs, revision, requested filters, principal, timestamp, data watermark, requested format, output hash and limits. A draft rendered against one branch must not be compared to queries against another. Render Apps in their actual supported runtime and test interactions; a dashboard download is not proof of App behavior.

## Reuse without inheriting unsafe assumptions

Omni publishes a [Looker migration guide](https://docs.omni.co/guides/migrations/looker-to-omni-skill) with inspection and builder examples. Its sample builder deletes documents by matching name across folders and uses **beta** unstable export/import routes; the guide points toward v2 documents as the successor. Treat it as a reference for field/filter mapping, not an approved execution dependency. Use stable IDs and the current v2 contract; review any reused code before running it.

Optional official Omni skills and the CLI are external dependencies, not bundled or installed by this package. Record their exact versions and actual capability checks. Keep model changes with DMA or the selected model owner; a dashboard authoring tool does not expand backend scope.

## Included named-draft execution helper

### Local API drafts on Windows 11

Use the [Start Omni draft check](../../omni-artifact-accelerator/references/start-omni.md#check-a-windows-draft-before-building) once the user selects an existing destination. For the built-in API route, use the approved [private Omni user profile](../../omni-artifact-accelerator/references/api-setup.md) for that exact organization. This route requires neither an external managed service nor an installed CLI. DMA hands the private request to the verified Artifact Accelerator.

For an existing project, keep one foreground task open with `--draft-session-stdin`. Follow the [interactive request sequence](../../omni-artifact-accelerator/references/start-omni.md#built-in-draft-request-for-assistants). The initial read decision lasts at most ten minutes within that process. Stop on any change to the approved scope. Close the input when the user pauses or cancels. A standalone `--draft-request-stdin` step starts fresh and cannot inherit consent.

Windows Hello verifies the local user for the access check and separately for the exact change. Verify the Omni identity, edit permission, document, draft and current workbook. Keep all project, candidate and review checks. Opening a main draft leaves the parent unchanged. A named update, including first App content on a workbook draft, needs its own approval and readback. If verification fails, keep the project and pending work intact. Never silently switch methods, retry a write, discard a draft or publish.

For an existing App, check [local API publication](../../omni-app-engineer/references/authoring-preflight.md#local-app-publishing-on-windows-11) separately. Draft authorization does not carry over.

### Managed execution on Windows

For an explicitly selected managed CLI connection, use the independently verified desktop process and call `windows_draft_host.begin(entry, authority=..., executable=..., executable_sha256=..., private_parent=..., target=..., project=..., resume_sha256=...)` after consent. The entry is from the current Start Omni check. Use a reviewed Windows executable, private NTFS directory and selected account on the exact approved HTTPS Omni origin. The CLI integration also uses fixed Omni API requests. Disclose both components before the user chooses it.

- The target binds base URL, profile, document, model, principal and branch. Omit the draft ID only for a new main draft on an existing document. A named update also binds the draft ID and verifies its current branch and workbook. A new document requires separate publication consent.
- The desktop owns `credential`, `verify_choice`, `authorize_access`, `verify_access`, `authorize` and atomic `consume` callbacks. Validate the loaded release, trusted executable, protected identity, least privilege and actual user decision independently. Approve only the challenge-bound metadata check, including necessary baseline reads. Revalidate the returned access grant on every operation. A separate single-use decision binds the candidate, exact action, destination and request bytes. Public chat input, project files and hashes cannot substitute for this service.
- Keep the returned session private. A preliminary check without a project cannot write. Recheck the saved project after preparation. Blocked work stays in place. Keep the resume digest private and recheck the same scope without carrying permission forward. `review_draft` permits asking for approval only.
- After independent review, `session.open_draft(candidate_sha256)` opens an unchanged main draft and checks the returned ID and content. On a conflict or interruption, inspect the saved intent and receipt. Retry the check for readback only. Hold an unacknowledged result for investigation. For edits, check the selected named draft separately, then use `with session.named_draft() as adapter` and the normal preparation, execution and reconciliation methods. Neither path publishes, creates a published parent or discards drafts.

For a Windows project on a private local NTFS drive, a trusted operator integration can construct `NativeAdapter(project, target, managed_host=host)` or `AppNativeAdapter(project, target, managed_host=host)`. Use the adapter's existing inspection, preparation, execution and reconciliation methods. Keep the host outside the engagement. The default POSIX subprocess runner remains unavailable on Windows. If the managed connection is unavailable, offer the local API draft check or offline review and wait for the user's choice. No project setting, command flag or installed CLI supplies write authority.

The in-process host implements the following methods. Hashes use SHA-256 over UTF-8 JSON with sorted keys, ASCII escapes, compact separators and no non-finite numbers.

* `qualify_execution(policy)` independently verifies the approved tool, runtime, target and restrictions in `oaa-managed-v1`. Return `qualified: true`, `binding_sha256` for that policy and `executable_sha256` for the approved executable. The adapter rechecks the pin before each operation. Stop on drift or an unavailable capability.
* `authorize(binding)` checks the actual human's permission for the exact action, target, content and candidate. Return `authorized: true`, the exact `binding_sha256` and an opaque, non-sensitive `reference`. Each write needs a fresh decision. Preview, export, App construction and publication have separate scopes.
* `execute_bounded(binding, input_bytes_or_none)` accepts a fixed CLI argument vector without the executable path or an HTTP method and URL. Check the approved scope, digest, exact arguments and destination independently. Require the corresponding live approval for mutations. Keep credentials in the host and omit them from help and version checks. Use a private directory, minimal environment, no shell, no redirects, no installation and no retry. Enforce the supplied timeout and stream bounds during execution. Cancel and reap the full child tree before returning, including on timeout.
* Return `binding_sha256`, `executable_sha256`, `stdout` bytes, `stderr_bytes` as a count and `cleanup_verified: true`. CLI replies also supply integer `returncode`. For HTTP, return integer `status` and a `headers` dictionary. Discard stderr. Raised errors, incomplete receipts, cancellation, stale pins and oversized output fail the operation. After an attempted write, use readback before any further action.

This is a host integration contract. The package checks the returned evidence and cannot isolate an untrusted host or independently terminate a hung callback. Qualify the real executor with denied credentials, drift, timeout, cancellation and cleanup probes before use.

### Local CLI trust boundary

Real CLI-backed calls require operator-selected canonical absolute paths and SHA-256 pins in `OAA_OMNI_CLI_PATH` / `OAA_OMNI_CLI_SHA256`. A script entrypoint also requires its native interpreter in `OAA_OMNI_RUNTIME_PATH` / `OAA_OMNI_RUNTIME_SHA256`. A native CLI binary needs only the first pair. Symlinks, group/world-writable files, mismatches and implicit shebang/PATH interpreter discovery are rejected. Pins establish byte identity, not approval: the operator must separately approve the CLI, runtime and dependency closure under the [package-use policy](../../omni-artifact-accelerator/references/dependency-policy.md). Changing pins is not a way to grant execution.

The child receives a fresh private temporary home, configuration directory and working directory, fixed system PATH/locale, and only the configured Omni token for authenticated calls. Help/version calls receive no credential. Unrelated tokens, proxies, loader/preload variables and existing CLI profiles are not inherited. Environments needing custom certificates or runtime configuration require an explicit reviewed extension; do not restore ambient environment copying. The explicit `--base-url`/`--profile` flags remain in authenticated commands; any vendor dependence on saved profile state needs live qualification.

The first-party POSIX transport concurrently drains input/output, caps stdout at 8 MiB and stderr at 64 KiB, and enforces a 60-second deadline. Stderr is discarded, and failures never echo credentials or request bodies. On failure it kills the process group, closes pipes and reaps the leader. Process groups are cleanup for cooperating children, not isolation against a malicious executable that escapes its group. File pins assume a trusted private host; they do not eliminate every concurrent same-user filesystem race or authenticate loaded transitive code.

An interrupted write remains `outcome_unknown` with its existing durable intent. Reconcile the named draft; never replay automatically. Test runner injection is trusted in-process test/host code, not a user-supplied artifact field or approval mechanism. Source-only tests do not execute the vendor CLI or establish native compatibility.

`omni_native.py` supports capability inspection, target inspection, preparation, one authorized PATCH, reconciliation and draft exports. It never creates or publishes a document, changes a model, applies App HTML, deletes a document, or accepts arbitrary command/URL input. New documents must first be provisioned through a separately authorized workflow because `v2-create` publishes immediately.

### Selecting and checking a custom chart

For a one-to-one Looker dashboard, use `compile-visual` for any proposed renderer exception. A single value with a comparison or progress treatment starts as a native KPI. A simple bar starts as a native bar. A registered Looker plugin maps to an Omni custom visualization, even if a native chart looks similar. Bind its source registration and reviewed implementation using the [plugin mapping](../../omni-artifact-translator/references/looker-tile-parity.md). For a built-in Looker chart, a custom exception needs evidence of the precise source behavior the native chart cannot express. A cosmetic match in a screenshot or a generic reason such as “progress” is insufficient. A genuine Looker text tile may use Markdown.

For built-in Looker visuals, start with the native chart that preserves the source behavior. Native scatter and ordinary value/progress presentations qualify when they cover the source axes and interactions. For an exception, add `code_chart` to the reviewed placement binding. Record `source_type`, the unmet `need` (additional axes, stacked panes, gauge, progress, or specialized scatter), `native_sufficient: false`, the checked `native_capability`, a concrete `reason`, and the `interaction_tradeoff`. Use the corresponding machine values `additional_axes`, `stacked_panes`, `gauge`, `progress`, or `specialized_scatter`. Additional axes require `axis_count` greater than two. Include the inspected `renderer`, `chart_type`, and its `config` in `code_chart`. The compiler reads the source visualization type from the fidelity record. Keep each query column's model type and reference in the binding, or use the reviewed field map from the fidelity record. Verify pivoted data in long form and any requested legend toggling against the selected renderer.

When a dashboard is explicitly selected for Tableau, Domo, another source, or a new design, use the field and exception rules with a source-neutral template. Prepare the desired dashboard PATCH envelope locally. Each proposed custom tile contains its complete saved query and inspected `visConfig.visConfig` write shape with `visType` and `config`. In the private bindings file described below, supply the actual model field types and the native exception for each custom key.

```text
omni_native.py --workspace ENGAGEMENT --target contracts/target.json compile-charts --payload contracts/proposed.json --bindings contracts/chart-bindings.json --output deliverables/dashboard.json
omni_native.py --workspace ENGAGEMENT --target contracts/target.json prepare --payload deliverables/dashboard.json --chart-bindings contracts/chart-bindings.json --source requirements.json --semantic semantic.json --ownership ownership.json --review-ref REVIEW
```

Freeze the compiled payload and the local binding file with the candidate. Use the private engagement-relative path of the model capture as each tile’s `model_reference`. Preparation pins that capture and execution verifies it again. Registered source-neutral PATCH requests also recheck the published folder, owner, revision and document hash. Refresh registration and review the affected candidate when any of these changes. The source-neutral route permits additions and reviewed owned edits. A changed or unclaimed analyst chart goes through ownership review or the targeted repair workflow.

For a separately authorized **new dashboard**, check the proposed document body and local model bindings before review. The command uses files relative to the private engagement. The normal App-create workflow has its own contract.

```text
dashboard_rebuild.py --project ENGAGEMENT chart-create-check --state contracts/dashboard-create.json --bindings contracts/chart-bindings.json
```

The state contains the proposed `queryPresentations.data` entries keyed exactly as they will be saved. Bindings are a local mapping from each custom presentation key to `source_type`, `model_reference`, `model_fields` and `code_chart`. Each `model_fields` entry names the saved query column and gives its qualified model type. For timestamps, provide an object such as `{"type":"timestamp","display_zone":"UTC"}`. Use UTC for generated Vega time axes. The JavaScript module helper supports explicit IANA display zones. Keep calendar dates typed through sorting and filtering. The validator reads the actual proposed configuration, checks its helper fingerprint, records the native-chart decision and returns findings for unresolved metadata or unsafe expressions. `ready_for_render_check` advances the candidate to its rendered mark and tooltip checks. See the [visual verification and ownership procedure](../../omni-artifact-accelerator/references/dashboard-visual-parity.md).

The implementation was checked against installed CLI **1.0.6** help and current official schemas on 2026-10-21. The specific route is `documents v2-patch-draft-by-identifier`; it edits an existing named draft without creation/publication. It addresses tiles by `queryPresentations.data` record key, preserves unowned keys, and treats containers as a complete replacement. Server validation remains authoritative for nested query, visualization, filter and layout grammars. [PATCH contract](https://docs.omni.co/api/documents-v2/patch-draft), [merge rules](https://docs.omni.co/api/documents-v2/create-draft-and-patch-document)

Use a private engagement folder. The operator supplies an explicit target file containing no credentials:

```json
{
  "base_url": "https://customer.omniapp.co",
  "profile": "migration",
  "document_id": "sales-development",
  "draft_id": "sales-development-draft",
  "model_id": "MODEL_UUID",
  "principal_id": "USER_MEMBERSHIP_UUID",
  "branch_id": "BRANCH_UUID",
  "token_env": "OMNI_API_TOKEN"
}
```

`branch_id: null` explicitly selects the main unpublished workspace. Use actual IDs obtained from the target, not these placeholders. Supply a user-scoped PAT/OAuth token in the configured environment variable outside prompts and artifacts; the helper verifies its membership ID through `whoami`, and passes the same token to the CLI through its environment. Organization keys and impersonation are deliberately unsupported in this version. CLI profile/base URL are explicit on every authenticated invocation. [Identity contract](https://docs.omni.co/api/who-am-i/get-current-identity-and-permissions)

Preparation accepts a reviewed native PATCH file, source evidence files including exactly one `analyst_visual_requirements` file, the selected semantic handoff/candidate file, and this ownership shape. The package's visual-workflow validator rechecks the original source/inventory pins and complete requirement coverage; an explicit non-`unselected` route and decision reference are required before target inspection/preparation. The engagement must select the dashboard surface.

```json
{
  "query_keys": ["2"],
  "control_ids": [],
  "container_keys": [],
  "settings": [],
  "metadata": [],
  "tab_order": false,
  "control_order": false
}
```

Only the listed tile/control keys, container `instanceKey`s, settings keys and `name`/`description` metadata may change. Container updates retain unowned nodes, their parent/page placement and relative order. Adding/removing tiles or controls requires an explicit complete order. This helper supports semantic `query`, `blank` and `linked` presentations; foreign/model-editor/upload/raw-SQL/App conversions require a different qualified path. Nested payload fields must come from current readback or documented schemas; the helper does not synthesize a chart configuration from a chart name. Readback comparison is exact except for the documented server-managed `model_extension_id` on owned tiles. Added filters, limits, chart settings or other defaults require review and are never silently accepted.

From the package directory, substitute the actual private workspace and reviewed filenames:

```sh
python3 skills/omni-bi-engineer/scripts/omni_native.py --workspace /private/engagement --target target.json capabilities
python3 skills/omni-bi-engineer/scripts/omni_native.py --workspace /private/engagement --target target.json inspect
python3 skills/omni-bi-engineer/scripts/omni_native.py --workspace /private/engagement --target target.json prepare --payload reviewed-patch.json --source sigma-source.json --source contracts/visual.json --semantic selected-semantic.json --ownership ownership.json --review-ref review-record-1
python3 skills/omni-bi-engineer/scripts/omni_native.py --workspace /private/engagement --target target.json execute --candidate EXACT_SHA256 --authorization-ref approved-candidate-record
python3 skills/omni-bi-engineer/scripts/omni_native.py --workspace /private/engagement --target target.json reconcile --candidate EXACT_SHA256
```

Preparation writes a content-addressed candidate under `.omni-native/candidates/`, including exact source/semantic/payload/ownership hashes, before-state, selected branch, principal, capability fingerprint and expected readback. Execution rechecks all pins and current target state, persists an exclusive intent before sending the PATCH, then reads the named draft. It refuses a second write for the same candidate even after a timeout or failure. Reconciliation only reads the known target and writes a receipt; it never retries the PATCH. It can inspect an earlier mutation even after source drift, explicitly marking `source_evidence_current: false`; stale evidence still blocks writes and exports. Receipts distinguish `readback_matched`, `readback_mismatch`, `outcome_unknown`, `conflict_or_partial` and `before_state_observed`.

This helper requires the sibling accelerator skill and either a supported POSIX worker or the managed integration above. It uses a local file lock and checks for drift. A concurrent editor can still race between inspection and PATCH. Use a dedicated development draft and coordinate editing during execution. Retain the before-state for reviewed recovery and protect later edits. The operator's approval reference is an audit record. A chat-host bridge must bind a configured target and exact authorized candidate at startup and enforce its own authenticated user boundary.

### Durable draft export

For a selected migration dashboard with required files, apply the [renderer guidance](../../omni-dashboard-designer/references/migration-chart-mapping.md#file-delivery-for-a-selected-migration-dashboard) before building. Review each saved presentation with `dashboard_export_policy.review` against the prior tile and its ownership restrictions. Resolve a held design on a copy. Keep native KPI sections and annotations where appropriate. Carry the [delivery evidence](../../omni-artifact-accelerator/references/migration-fidelity.md#verify-requested-dashboard-exports) into QA. An export receipt alone cannot establish a visible plot.

`export-start --candidate EXACT_SHA256 --request export.json --state state.json --authorization-ref approved-export-record` starts one bounded job against the **draft ID**. `export-status --export-id EXPORT_SHA256` performs one status check, and `export-file --export-id EXPORT_SHA256` saves verified media bytes after a confirmed complete status. Poll externally at the documented interval; no tight loop is built into the helper.

The request uses the documented download schema. Supported formats are PNG/PDF and single-tile JSON/CSV; numerical exports require an explicit `maxRowLimit` from 1 to 100,000. The state file requires `state_id`, `filters`, `persona` (membership ID), `timezone`, `data_watermark` and `viewport`. Unknown watermark/viewport may be recorded explicitly; neither becomes verified evidence. Filters must exactly match the export request. CSV/JSON row-limit completeness and data-watermark equivalence remain independent QA obligations.

Exports use fixed REST routes at the same configured origin because the installed CLI's binary-file behavior was not qualified. Redirects are refused, output size/media signatures are checked, filenames are generated locally, and bytes plus receipts remain private. PNGs also require bounded valid non-interlaced pixel data. An existing-job conflict is retained without adopting the other job; an ambiguous start is never replayed automatically. Export identity depends on the candidate, target, actual request and readback, so changing an approval label, file alias or recorded viewport/watermark cannot bypass the intent guard. Repeating an identical export requires a separately reviewed recapture path; this helper only retrieves its existing job. Candidate content is checked before submission and again before/after file retrieval. This cannot prove that underlying data remained unchanged during the job, nor detect a draft changed and reverted between observations. [Export](https://docs.omni.co/api/dashboard-downloads/initiate-download), [status](https://docs.omni.co/api/dashboard-downloads/check-download-status), [file](https://docs.omni.co/api/dashboard-downloads/download-file)

Local fake-transport regression tests cover persisted intents/receipts, matching exports, source/semantic drift, wrong targets/principals/branches, concurrent draft changes, unowned content, ambiguous writes, no replay, invalid media and export conflicts. These checks establish adapter behavior only. No test fixture or `readback_matched` receipt sets `native_verified`, security acceptance, business acceptance or publication.

## Qualify native App consumers before handing off rows

For App-bound queries, use the [offline native-query qualification recipe](../../omni-app-engineer/references/native-query-qualification.md). Independently pin the requested connection/database/schema/model and named query, retain effective query readback and usable semantic metadata, and reconcile the whole requested population against a separate count/aggregate result. CLI JSON exports, native callbacks and contract-shaped fixtures are different lanes; empty metadata or exported blanks must not be silently patched into a claimed native capture. Query caps are not permission to narrow the cohort.

That guide includes observed in-development payload details (initial App HTML during document creation, the semantic draft payload's empty `userEditedSQL`, and typed filters). Recheck the current endpoint/schema and mutation side effects before use. If an accessible requested catalog is absent from model inventory, propose the exact smallest workbook-only SQL query-view and explicit source binding before an authorized write; do not change shared models/connection settings. Re-read cloned draft model identities and re-run the exact query. The offline helper never executes a query or grants native-write authority.

### Compile a preserve-mode dashboard candidate

Use the original pinned Looker fidelity output and one source-to-target binding per placement. Supply the registered publication revision (`updatedAt`) and canonical published-state digest from the rebuild inventory. A binding has this shape. Paths and identifiers in this example are illustrative.

```json
{
  "schema_version": "dashboard-native-bindings.v1",
  "dashboard_id": "source-id",
  "capture_sha256": "<source capture SHA-256>",
  "target": {"origin": "https://tenant.example", "document_id": "document-id", "folder_id": "folder-id", "owner_id": "owner-id"},
  "revision": "<registered published revision>",
  "document_sha256": "<published state SHA-256>",
  "placements": [
    {"element_id": "element-id", "layout_id": "layout-id", "placement_id": "component-id",
     "container_key": "owned-stack", "query_key": "1", "category_field": "source.category",
     "series_fields": ["source.measure"]}
  ]
}
```

Supply the reviewed Looker-to-Omni field crosswalk once, under each fidelity metadata pin’s `fields` object. For example, `"source.amount": {"target":"facts.revenue","label":"Revenue","type":"number"}` binds the source measure to its existing Omni field. The translator resolves field identifiers in sorts, series, axes, column order and conditional-rule targets. Axis titles, labels, pivot values, and expressions retain their original meaning. The compiler holds an operation if a typed field is missing from the selected saved query or a pivot literal collides with a field name.

Use the destination's **actual** Topic field IDs for `category_field`, `series_fields`, and optional `pivot_field` / `comparison_field`. A merged result needs its reviewed `binding_id` and an independently verified single-result query. The compiler accepts a text placement bound to an owned inline-text node with `query_key: null`. For a query tile bind the owned stack carrying `metadata.attachedQueryKey`. Include the existing title child's key in ownership if it must be removed. An explicitly owned `title_container_key` permits adding a missing title. Distinct placements of a shared query may carry different layout settings. Conflicting query-level styles need separate reviewed presentation bindings.

```sh
python3 -I -S -B omni_native.py --workspace PROJECT --target target.json compile-visual \
  --fidelity inputs/fidelity.json --bindings inputs/placements.json --ownership inputs/ownership.json \
  --output deliverables/dashboard.json --snapshot evidence/named-draft-inspection.json
```

The optional `--snapshot` runs the compiler locally on Windows or POSIX using a retained named-draft inspection in the same shape as `inspect`, including its target and canonical snapshot digest. Omitting it uses the configured read-only inspection. The compiler turns resolved source settings into an owned PATCH plus its immutable `.build.json` receipt. It preserves the saved query, Topic, controls and access definitions. It leaves unencoded options and semantic handoffs visible in the receipt. A subsequent run with the same evidence and filenames is idempotent.

The v2 profile supports cartesian axes/series, source order, supported table formatting, native KPI labels/progress/comparisons, polar geometry and inline text. The renderer expects an inner specification nested under `config` on write and may flatten it on GET. The compiler verifies the normalized readback. The field-tested automatic-chart mode omits manual-series flags. Set the placement's `automatic_vis` from an observed target profile when a specific explicit-renderer mode is needed. [Omni visualization envelope and type reference](https://github.com/exploreomni/omni-agent-skills/blob/32a3ec459f77d347131067a8fd1c56a95a51b603/skills/omni-content-builder/references/visConfig.md)

For renderer-dependent settings, including a categorical date axis, exact bar spacing, gradients and custom formats, a placement may supply `qualifications`. Each entry binds `rule_id`, semantic `property`, canonical source `value_sha256`, `reference_key`, `reference_tile_sha256`, a retained `observation_ref` and `paths` (arrays of keys below the inner config). Use a reviewed native example in the same owned destination, with the same renderer and selected fields. The compiler transfers only the evidenced setting from the allowed display subtree. It rejects changed references, unsafe content and incompatible fields. Absent evidence produces a review item. Query/filter changes, source HTML logic and calculations still need independent qualification. A compiled option remains unverified until the candidate renders.

Freeze both the payload and receipt. The existing `prepare` command discovers the sibling receipt or accepts `--visual-build`. It re-runs compilation and verifies the registered folder, owner, document, published revision, published content and named draft. In a managed engagement, a qualified host can call `NativeAdapter.preview(candidate_sha256, authorize)` for pre-review native evidence. Its callback receives the candidate, exact payload and receipt pins, target and engagement binding. It returns `authorized`, `binding_sha256`, `private_draft_verified` and its approval reference. The adapter rechecks ownership and freshness and sends at most one named-draft PATCH under its durable intent. Continue with the existing export route against that exact draft. The normal release gate and separate publication decision still apply. [Folder and owner metadata](https://docs.omni.co/api/documents/list-documents)

For a code chart or analyst-authored custom visualization, start with the [published tile inventory and approved repair workflow](../../omni-artifact-accelerator/references/dashboard-visual-parity.md#audit-and-rebuild-custom-charts). The compiler preserves external presentations and checks model-typed date behavior before a reviewed visual write.
