# Native authoring preflight, creation and enhancement

Use `scripts/native_authoring.py` for offline preparation and supplied-capture checks. It uses the existing Python standard library, writes a new private output, and never connects to Omni, reads secrets, executes SQL/HTML, creates drafts or publishes. These checks reduce repeated glue code; they do not authenticate evidence or grant a host permission to write.

Before requesting logs, identify the unknown. For an App creation payload, run the packaged create-spec preflight against the actual request. For a runtime filter callback, identify the exact query, expected field or event, and missing observation. Reuse the authorized target or supplied redacted observation. If a disposable App is genuinely needed, explain the missing evidence, destination and effects and obtain separate creation permission first. Raw browser logs and trial Apps are not routine migration inputs.

## Select the real route

Honor the selected connection. When undecided, [offer Omni MCP, guided CLI setup or offline planning](../../omni-artifact-accelerator/references/omni-cli-setup.md). Verify operation coverage and ask before changing methods or using an API. Keep profile, HTTPS origin, key scope, principal/membership, model, document and named draft explicit. A missing MCP connector is a host capability gap; do not install one automatically.

All operations use `--input /private/input.json --output /private/new-result.json`; output must not exist. Paths inside an input record resolve relative to that file. Do not put credentials in any input/output.

```sh
python3 -I -S -B skills/omni-app-engineer/scripts/native_authoring.py route-check \
  --input "$OAA_RUN/inputs/route.json" --output "$OAA_RUN/evidence/route-check.json"
```

An original synthetic route record:

```json
{
  "cli_version": "1.0.6",
  "help_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "available_commands": ["documents list-drafts", "documents v2-get-draft", "query run"],
  "required_commands": ["documents list-drafts", "documents v2-get-draft", "query run"]
}
```

Replace the illustrative hash with the retained installed-help hash and record actual discovered commands. The checker assesses this supplied inventory; it does not discover a CLI itself. A command missing from this inventory needs discovery or an official API route, never a guessed alias. Validate saved CLI output with `cli-json --shape list` or `--shape object`. `[]` can be a valid empty list; an empty response, duplicate keys, wrong shape and nonfinite values are rejected. Shape checks alone do not establish correct source identity or complete pagination.

## Prepare and qualify a query

`query-body` takes `{"model_id":"reviewed-workbook-id","query":{...}}`, optionally `"user_id":"reviewed-membership-id"`. Supply the complete inspected query, including fields/SQL, filters, sorts, limits, calculations and fill/totals defaults. The result places `modelId` inside `query`, retains the remaining properties and selects JSON/unformatted export. A conflicting existing model ID is rejected. This does not execute the query or turn export labels into native field keys.

For `plan-check`, supply a documented projection of retained generated SQL, actual field metadata and rows:

```json
{
  "expected": {"database":"PRODUCTION","schema":"CURATED","fields":["jobs.id"]},
  "planned_sql":"SELECT ID FROM PRODUCTION.CURATED.JOBS",
  "columns":[{"name":"jobs.id","type":"STRING"}],
  "rows":[{"jobs.id":"job-1"}]
}
```

This synthetic shape is not an Omni response schema. Preserve raw captures/hashes and the exact projection; never manufacture metadata or re-key rows to pass. The helper screens explicit three-part references after skipping literals/comments. Missing references remain unresolved. SQL aliases, unqualified objects, dynamic identifiers, views and dialect-specific constructs still need physical plan/source review. Database/schema strings use the exact normalized identifiers from the actual plan (unquoted Snowflake identifiers are uppercase). Multiple authorized schemas need separate review; do not suppress a mismatch. Result counts, scalar/null types, completeness, grain and independently derived totals belong to [native query qualification](native-query-qualification.md).

## Prepare one existing App draft

For an enhancement, capture these values through the current official APIs/CLI:

1. `whoami` for the exact model; retain actual `keyScope` (`organization` or `user`) and user/membership IDs. Broad organization identity is not effective end-user access.
2. The selected item from `documents list-drafts`: matching published/document ID, active named draft, workbook ID, branch and `draftOutOfDate: false`.
3. Exact `documents v2-get-draft DOCUMENT DRAFT` output, including all queries and `app.url`.
4. Exact App GET for `/api/v2/documents/DOCUMENT/draft/DRAFT/app`, including HTML and settings.

Retain raw responses separately and compose `baseline.json` with keys `target`, `identity`, `draft`, `document`, `app`. `target` contains exactly:

```json
{
  "base_url":"https://example.omniapp.co",
  "document_id":"operations", "draft_id":"draft-1",
  "model_id":"model-1", "workbook_model_id":"workbook-1",
  "key_scope":"organization", "user_id":"user-1", "membership_id":"member-1"
}
```

This helper requires an already existing query-backed App on the selected draft. It does not provision documents, create a draft, acquire a credential or extend the model. Capture `current.json` again before preparation. Any change from the baseline needs reconciliation, including benign metadata changes; do not erase differences to pass.

`app-prepare --project "$OAA_RUN"` input is `{"target":{...},"baseline":"baseline.json","current":"current.json","html":"deliverables/candidate.html"}`. The HTML path is relative to the engagement. It requires a real project, current [stage gates](../../omni-artifact-accelerator/references/stage-gates.md), four consulting dispositions and exact recorded candidate bytes for gated work. It checks target, identity, draft status and exact snapshot equality, then generates one bounded `PUT` request containing **only HTML**, its hash, baseline hash and local engagement bindings. Settings, queries, permissions and shared models are outside this request. Offline preparation supports the explicit conversation-evidence policy after the recorded user choice, resolved design and reviews; strict engagements still need their in-process verifier. Neither route authorizes execution. Review the candidate's resource use and dependency authorization before execution; HTML hashing is not a script security audit.

The trusted host may execute the prepared fixed route within the user's existing authorization using its configured secret store and official transport. Pin the origin, reject redirects before credential forwarding, bound responses, redact errors and retain a durable attempt record before a mutation. Recheck the target immediately before writing; local checks cannot provide server-side compare-and-swap or eliminate a concurrent-editor race. On an uncertain response, read the known draft and reconcile before any retry. Never take an agent-writable receipt or flag as authorization.

After the host writes, capture the same five-part snapshot as `after.json`. `app-verify` takes `{"prepared":"request.json","baseline":"baseline.json","after":"after.json"}` and verifies exact HTML, unchanged settings/document/query definitions, identity and draft branch. A mismatch returns nonzero and must remain visible. It does not perform automatic rollback. Publication is a separate official operation with its own immediate whole-draft review and readback under existing user authorization.

## Prepare one new personal App

Use this separate route for a new query-backed App. Reuse the user's selected product and current A–F evidence. Resolve the actual query bridge and source/security checks; do not embed saved analytical rows as a substitute for governed query access. Keep unobserved native behavior explicit under CLI/API-only constraints.

1. Stage the final HTML and `contracts/create-spec.json`. Include the specification and applicable `contracts/native-data-consumers.json` as supporting artifacts on `candidate-freeze`. For another specification path, set the freeze request’s `create_spec` to that path. The portable assembler also accepts `--create-spec`. Freeze validates the complete serialized request and its consumer references before the security, UI/UX, product-owner and QA reviewers receive the candidate. A schema failure leaves the review journal untouched.
2. The specification has exactly `base_url`, `slug`, `name`, `description`, `model_id`, and `queryPresentations`. The last value contains the complete inspected query presentations and their order. Each is a semantic query tile with its own `topicName`, base `query.table`, selected fields and bounded limit. A base view name can differ from its Topic; when `join_paths_from_topic_name` is present it must match the Topic. No SQL, folder, permissions, endpoint, settings or overwrite overrides are accepted.
3. Run `app-create-prepare --project "$OAA_RUN"` with input `{"html":"deliverables/app.html","spec":"contracts/create-spec.json"}`. It serializes `slug` as the official API's `identifier` and prepares `POST /api/v2/documents` with locked App settings. External allowlists stay empty and enabled; navigation, downloads, clipboard, modals, fullscreen and default map providers stay disabled. This narrow route supports self-contained assets and the platform's injected query bridge. Other resource requirements need a separately reviewed route, never a policy workaround.
4. The actual host verifies current identity, new identifier availability, exact payload and **separate creation/publication authorization** before sending anything. Omitted folder targets the caller's personal My documents; creation immediately publishes the initial version. Record the attempt before execution, reject redirects before credential forwarding, and reconcile an ambiguous response before any retry. The preparation file is not an approval. The legacy native mutation guards remain unchanged.
5. Retain the actual `201` creation response, then read `/api/v2/documents/IDENTIFIER` and `/api/v2/documents/IDENTIFIER/app`. Use `app-create-verify --project "$OAA_RUN"` with input keys `html`, `spec`, `prepared`, `created`, `document`, and `app`. The last four are local capture paths. Each capture has exactly `{base_url, method, path, status, body}`; these are observations, not authenticated receipts. The helper rebuilds the prepared request from current reviewed files, requires the returned identifier to match, and compares all supplied metadata, query presentations, HTML and settings. It derives the new workbook model ID only from the matching document read.

For this create route the report distinguishes `exact`, `equivalent` and `unresolved` parity. Each difference records a JSON pointer and typed values or fingerprints. It retains the original canonical capture hashes. The CLI also hashes the exact bytes it parsed in `capture_file_sha256`. Keep those source files. The report records its total and omitted counts when more than 512 differences occur.

Equivalence applies only to server-added, type-exact inactive presentation defaults: null `aiConfig`, `subTitle` and `sourceQueryPresentationKey`, false `automaticVis` and `prefersChart`, empty array `filterOrder`, empty object `resultConfig`, and the fixed empty version-0 `visConfig` structure in the comparator. The only additional sandbox field accepted is boolean `allowLocalNetwork: false`. Removing a requested field, adding unknown metadata, type-coercing a filter, injecting a query version or widening any permission requires review. Inspect the captured paths and preserve the original request. A matched sample of query results cannot settle filter or permission changes.

The handoff derives the viewer location `<same origin>/apps/<created identifier>` from the matching document model and App API binding. Open it using the authorized host before calling it observed. If available, attach local input `navigation` with the same capture envelope, method `GET`, canonical viewer path, status 200 and body containing the observed `final_url`, `document_id` and `basis: "native_host_navigation"`. Populate it from the actual signed-in host opening the intended App. Preserve the original host evidence. A login redirect, document URL, API URL, different origin or simulated opening leaves the viewer link unconfirmed. A matched supplied navigation capture corroborates only this viewer route. Use the [delivery handoff](../../omni-artifact-accelerator/references/first-delivery.md#native-app-delivery-handoff) to record each remaining observation.

## Qualification limits and sources

For the bounded new-document route, use decimal string presentation keys. The
order array lists each key once and each live consumer references the actual
saved key and fields. In every semantic query retain the inspected arrays
`calculations`, `fill_fields`, `pivots`, records `column_totals`, `row_totals`,
and empty string `userEditedSQL`. Empty arrays and records are valid when they
express the reviewed query. Preserve nonempty calculations, totals and pivots.
The validator reports missing or mistyped fields and leaves the inputs intact.

### Publish the complete reviewed main draft

`app-publish-prepare --project "$OAA_RUN"` accepts
`{"html":"deliverables/app.html","snapshot":"contracts/draft-snapshot.json","current":"current.json"}`.
The snapshot is the complete five-part draft capture described above. Freeze both
it and the selected HTML as candidate artifacts before completing the four reviews.
For the new App release policy also freeze `contracts/native-data-consumers.json`.
`current` is an independently refreshed capture. Every field must match, including
queries, controls, settings, identity and the exact named draft. Branch-attached
drafts are rejected by this main-draft route. Missing rendered observations remain
unverified; local review readiness is not publication authorization.

The helper prepares only `POST /api/v2/documents/DOCUMENT/draft/publish`, with no
body. The host must re-read and independently authorize that exact main draft
immediately before sending. This does not provide server-side compare-and-swap.
Afterward, `app-publish-verify` takes `prepared`, `response`, `document` and `app`
capture paths. Captures use the same fixed `{base_url,method,path,status,body}`
envelope as creation. Read the published document ID and its published App route.
Only the documented `draftOf` field and App URL change on promotion; every other
supplied document field, saved query and App setting must match. New or unexplained
fields remain mismatches. Reconcile unknown responses before another action.

An optional `semantic_snapshot` capture supports the existing DMA Topic policy.
This operation never changes source Topics or falls back to new query views.

### Local App publishing on Windows 11

Before building, show **Save draft** and **Publish App** separately. If the
user chose API, Start Omni can publish an existing App's exact reviewed main
draft with a private Omni user profile and a fresh Windows Hello confirmation
for that publication. The built-in integration enforces the write gate locally.
No separate managed service is needed. Draft approval never authorizes publish.

Recheck the current draft against the frozen candidate before submission.
If the draft changed or the outcome is uncertain, keep the project and
reconcile before continuing. If publishing is unavailable, offer the
[draft route](../../omni-bi-engineer/references/omni-build-export.md#local-api-drafts-on-windows-11)
when available or let an authorized editor publish the reviewed draft in Omni.
Keep other write routes and new document creation under their existing controls.

#### Assistant integration

Run the [Start Omni publication check](../../omni-artifact-accelerator/references/start-omni.md)
from the verified Artifact Accelerator. With `check_app_publish_access`, use
`--publish-request-stdin` for a single private JSON object. Keep every request
and response out of shared transcripts. Show the destination, account, change
and next decision in chat. Never take a credential, approval or URL path as
part of the request.

Every request includes `operation` and a `target` with the selected `base_url`
(Omni HTTPS origin), `profile` (alias), `document_id`, `model_id`,
`principal_id` (membership ID) and `branch_id` set to null. For a named draft also
include `draft_id`. Use the following steps.

1. **Check.** Send `check` before building. This metadata check can precede the
   draft and project. A verified editor still needs a reviewed version and a
   separate publish decision. A branch draft follows the model workflow.
2. **Capture.** After saving a draft, use `capture` with the confirmed draft ID,
   `project` (one private folder name under the checked work parent) and
   `snapshot` (a fresh project-relative `contracts/draft-snapshot-<version>.json`).
   Freeze and review the complete snapshot with the exact selected App HTML.
   Existing snapshots stay unchanged. Repeat for any new version.
3. **Prepare.** Use `prepare` with the same fields and the project-relative
   `html` path. Compare the returned candidate and draft digests with the
   version reviewed. Explain that publication includes all queries and settings.
4. **Publish.** Only when requested, use `publish` with the same fields and
   the returned `prepared_sha256`. It identifies the proposal and conveys no
   permission. Confirm the exact destination and version in Windows Hello.
   A draft save or previous approval cannot authorize this operation.
5. **Reconcile.** For uncertain results, use `reconcile` with the same fields as
   publish. This operation only checks existing evidence and reads Omni.
   Report success only on `exact_publication_readback`. If a response is
   missing, a draft remains or the live content differs, keep the attempt
   on hold and check with the owner. Never resubmit automatically. Keep visual,
   audience and interaction checks separate.

For one interactive task with a reviewed draft, `--publish-session-stdin` can
carry `check`, `prepare` and `publish` as separate UTF-8 JSON lines. Include the
same project and named target from the first turn. Wait for each response and
echo its `next_step_sha256` only on the next turn. End the session if the user
stops. Only the read check can be reused within the task for up to ten minutes.
The final Windows confirmation is always required.

### Operator-integrated write boundary

`scripts/native_write_gate.py` exposes `execute(project, prepared, host=driver)`
only as a programmatic API. There is no default network transport or CLI mutation
command in this module. For external integrations the operator supplies trusted code with `authorize(binding)` and
either the [managed execution contract](../../omni-bi-engineer/references/omni-build-export.md#managed-execution-on-windows)
or the existing POSIX `send(request)` method. Windows requires the managed contract,
which the built-in API integration provides locally for supported operations.
On POSIX, defining `qualify_execution` on the host class selects the same managed route.
Authorization must return exactly
`{authorized: true, binding_sha256: <canonical binding hash>, reference: <host reference>}`
after independently checking the actual user's authority for that action. The
request is reconstructed through the existing preparation helper, checked again
after authorization, and durably recorded before transport. Agent-controlled
JSON cannot select a driver, tool, executable or credential.

Draft actions require `read_draft(target)` and, for DMA-bound work,
`read_semantic(target)`. Creation requires `preflight_create(binding)` returning
true only after the host checks the current principal, audience and unused target.
The POSIX `send` method receives the reconstructed request plus its fixed `base_url`.
The managed path checks the executable again and binds each `execute_bounded`
request to the approved HTTP method, destination and exact body digest. The host
rejects redirects before forwarding credentials and bounds responses/timeouts.
The gate never returns raw transport exceptions. A recorded attempt prevents
automatic replay even after a process crash. The host retains raw captures
privately and invokes the matching verification helper afterward. Successful
submission always returns `submitted_readback_required`, never published/accepted.

The gate constrains only calls through this integration. Separately privileged
CLI/API/MCP/shell routes require host mediation and actual denied-write probes
before claiming enforcement. This package does not install or activate such an
integration in an external host. Preview and demo exceptions retain their own
scope and pending observations.

Retain source, constructed-input, numerical, native callback, rendered, access, human and publication outcomes separately. A prepared request or successful readback cannot establish that the App rendered or ran. CLI/API-only work leaves prohibited observation lanes unrun; do not use a headless workaround.

Publication contract reviewed 2026-11-06 against [Publish draft](https://docs.omni.co/api/documents-v2/publish-draft)
and [Get document state](https://docs.omni.co/api/documents-v2/get-document-state).

Contract reviewed 2026-10-24: [query envelope](https://docs.omni.co/api/queries/run-query), [identity](https://docs.omni.co/api/who-am-i/get-current-identity-and-permissions), [new document creation](https://docs.omni.co/api/documents-v2/create-document), [named App draft replacement](https://docs.omni.co/api/apps/replace-app-content-on-a-draft). App APIs are **currently in development and may change**. Recheck the schema when the host/version changes; package examples are not release guarantees.
