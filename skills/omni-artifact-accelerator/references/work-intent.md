# Choose the artifact workflow

After [Start Omni](start-omni.md) routes a new artifact request here, resolve only missing intent by asking **“Are you migrating an existing artifact or building something new in Omni?”** Offer **Migrate an existing App, dashboard or report** and **Build a new artifact**. An explicit opening request counts as the answer. If a user names an existing Omni artifact to fix, continue its focused enhancement. On resume read the saved mode, treatment and stage.

For one report, first reuse or ask for its name or link. Then, only if the migration treatment remains unclear, ask **“Should we preserve the existing experience, or redesign it while retaining its required capabilities?”** A request to reproduce the source selects preservation. If “make it better” leaves scope unclear, show the two choices before committing to either. Record the actual answer in the private brief. A source system or a DMA Topic identifies data, not the user's intended artifact. A new App on an existing Topic is net-new development unless the user identifies an artifact to migrate.

| Work | Stage E decision | Evidence for completion |
| --- | --- | --- |
| Migrate and preserve | Review one source-matched specification with its views, controls, behavior and proposed deviations. Confirm that exact specification under the engagement's selection policy. | Map source views and controls to target destinations and verify the frozen candidate against matched source states. |
| Migrate and redesign | Review three distinct concepts against the same pinned source scope. Choose one, then resolve detailed design. | Retain the accepted source obligations across all concepts, target mappings and QA. |
| Build new | Qualify data, create a narrative and interview for the product before presenting three concepts. Resolve the selected concept before building. | Verify the chosen experience, its governed queries and original product requirements. |

### Optional migration workbook

For a new assessed single Sigma preservation report, mention the template briefly at setup. Defer any broader listing and batch offer until [pilot review](migration-routing.md#review-a-single-sigma-pilot) or a request for batch planning. Keep a prior choice on resume.

Reuse the [setup choice](start-omni.md#optional-migration-setup) for preserve and redesign. Ask only if missing. Confirm a scoped source listing or approved inventory before prefill. Use the existing workbook action after observing the inventory. If the user skips before inventory, retain the choice in the conversation and continue without a listing or workbook command. Never infer source visibility from an Omni check, a credential or a file path.

Use `execution_lifecycle` with operation `migration_workbook`, or `analyst_project.py migration-workbook --project DIR --request requests/workbook.json`. The agent prepares that project-relative JSON and performs the following steps. All paths in it resolve inside the private engagement.

1. **Observe the listing.** Outside that pilot, qualified Looker and Sigma source-host responses surface the offer automatically. For another connector, call `observe` with `source` pointing to the retained inventory, `access` set to `read_only_listing` or `approved_export`, and `reference` identifying the actual source-read or export approval. Use the canonical asset listing from the [workbook contract](migration-workbook.md), a validated native Sigma inventory, Looker capture, Domo portfolio or the accelerator's source inventory. For a Domo portfolio supply `scope` and `captured_at`. For an offline OAA/DMA adapter projection also supply `instance`. Keep native source IDs and report the scope and coverage. A workbook-scoped name, tile locator or generated export hash alone cannot identify a published asset. A later capture can be observed explicitly as a new source revision.
2. **Record the choice.** For `create`, name a new `tracker` such as `deliverables/migration.xlsx`. For `use_existing`, retain the authorized file under the engagement and supply its path as `tracker`. A project-relative `config` file supplies the source instance and column or tier mapping when needed. For `continue`, the action alone records the skip. For an updated inventory, `create` with a new filename and `previous` referencing an earlier generated workbook preserves its human entries.
3. **Review the first wave.** Run `preview` after the owner fills in priorities. Show the proposed assets, their owners, held rows and reasons. Only after the owner confirms these exact rows run `confirm` with the returned `digest` (the `preview_sha256` value) and a `confirmation_ref` to that decision. The immutable, project-local wave preserves the reviewed source, tracker and configuration hashes. Stage status and `execution_status` surface the saved selection. Changes to source, tracker or mapping require a fresh preview and decision.
4. **Dispatch and reconcile.** For a confirmed wave, supply each worker assignment with `migration_assets`, a list of its assigned `asset_type` and `asset_id` pairs. Packets check those pairs against the current confirmation and bind the immutable wave digest. Return scoped data or formatting issues, notes, evidence and target mappings with `migration_work_log.py`. The coordinator reviews these updates before proposing tracker edits. See the [workbook and work log](migration-workbook.md).

**Handoff from DMA.** Retain the original normalized inventory bytes and the business user's existing choice evidence in OAA. Observe that file as an approved export. For an explicit skip, call `continue` with `handoff` pointing to the retained DMA workbook decision entry. OAA matches its source identity, scope and inventory byte hash. For a confirmed wave, supply the same tracker and mapping, re-run `preview` and compare the digest. For `confirm`, pass the original `confirmation_ref` and `handoff` pointing to DMA’s retained confirmed-wave JSON. OAA requires the full replayed receipt to match before adopting it. Reuse the original decision only for that exact scope. Show a fresh preview and obtain a new decision when inputs or approved rows differ. This handoff authorizes prioritization only.

### Choose the migration target

For **a new 1:1 Sigma migration**, follow [migration routing](migration-routing.md) first. Explain the proposed result in everyday language and confirm where to build it. A single editable analysis can fit an Omni workbook. A page with several charts, tabs or shared filters can fit a dashboard. If people need to change input values or follow a custom workflow, explain why an App may be necessary. Asking to edit the analysis and asking to edit its underlying data mean different things. Resolve uncertainty before recommending a destination.

Keep the user's viable explicit selection. Supply the assessment and confirmed `--surface` together. With no assessment or destination, `init --mode migration --migration-treatment preserve --source-platform sigma` returns the next step without creating a project. An explicit manually scoped dashboard or App can still start standard review. Only a verified assessment can qualify a workbook or the single-query shortcut. Resume a saved project with its original decision.

For **other migrations**, use a destination the user requested or selected in a handoff. On resume, read the saved surfaces. For a new migration without a selected destination, the host supplies the identified source product and artifact kind to `init`. Check the captured filters, cross-tile actions, custom visual behavior and navigation. When those fit a native Looker-to-Omni dashboard, supply the observed basis using `--dashboard-fit`. An unknown Looker fit keeps the App default. The agent can make this assessment from existing evidence. The helper returns the selected surface and the reason in `surface_routing`.

| Source and intent | Default Omni target |
| --- | --- |
| Preserve a Looker dashboard one-for-one, including a supported mix of ordinary charts and custom visualizations | Dashboard. Pass `--source-platform looker --source-kind dashboard --dashboard-fit "Date and region controls filter the bars and the native drill opens detail"` with the preserve treatment, using a short source-based explanation. Map built-ins to native charts and source plugins to reviewed custom visualizations. |
| The source requires App behavior, such as a multi-step workflow that dashboard controls cannot reproduce | App. Pass `--requires-app` and retain the actual capability gap in the brief. |
| Redesign a Looker dashboard, migrate a standalone Look or Looker Studio report, or migrate another platform such as Tableau, Domo or Power BI | App. Preserve source obligations and apply the selected treatment on that surface. |

If the source is still unidentified, the default is App. Use the user's request or retained evidence for the platform and kind. A dashboard named as the **source** only identifies what to migrate. Supply `--surface` when a **destination** was selected, including an explicit dashboard, App, both, or report. When that destination cannot reproduce required behavior, explain the specific gap before changing the scope. A preserved custom visual on an App needs its own component and behavioral checks. Native dashboards use the placement-level renderer check.

### Start or resume

From the selected checkout, use the existing standard-library helper. With missing work intent it returns the question and choices. A choice prompt creates no engagement.

```sh
OAA_PROJECT=skills/omni-artifact-accelerator/scripts/analyst_project.py
python3 -I -S -B "$OAA_PROJECT" init
python3 -I -S -B "$OAA_PROJECT" init --mode migration
```

After the answer, initialize once with a private sibling directory. For redesigned migrations use `--migration-treatment redesign`. For new development use `--mode net-new` and omit the treatment. Under the strict host policy use the qualified verifier. For ordinary chat explicitly configure the conversation-evidence selection policy shown below.

```sh
python3 -I -S -B "$OAA_PROJECT" init --output "$OAA_RUN" --name 'Service reporting' \
  --mode migration --migration-treatment preserve --source-platform tableau --source-kind workbook --selection-policy conversation-evidence-v1
```

A continuation initialized from a handoff may already have a migration project with a pending treatment. From that project, record the user’s answer with `migration-select --project "$OAA_RUN" --migration-treatment preserve` (or `redesign`). Connected hosts can submit the same answer through `execution_lifecycle/migration_select` with a request containing `migration_treatment`. A repeated identical selection is safe. Existing engagements without a treatment keep their recorded workflow. Reuse the selected DMA Topic and the host's [CLI or MCP connection](omni-cli-setup.md) on either route.

### Review and build a migration

1. At A–D, identify the exact source App, dashboard or report, revision and audience. Collect authorized source definitions and state observations, verify the intended Omni Topic, analyze results, and confirm the user’s requested treatment. A screen capture can identify visible controls. Source configuration or observed changes establish which queries and outputs they affect. Keep open questions explicit.
2. Prepare the [source baseline](migration-fidelity.md) in the private engagement. For preservation, use the ordinary E `stage-record` with `{"stage":"options","migration_treatment":"preserve","evidence":{"source_baseline":"contracts/source-baseline.json"}}`. Show its views, control behavior, assumptions and deviations. Use the returned `choice_bindings["source-baseline"]` and actual user confirmation for the existing `choice` checkpoint. For redesign, add `migration_treatment: "redesign"` and the source baseline evidence to the usual three-option request. Each concept declares `migration_scope` with the baseline digest, source view IDs and retained control IDs.
3. Resolve design against the confirmed baseline. The migration experience handoff (schema version 2) records `source_baseline_path`, `source_baseline_sha256`, `view_coverage`, `control_coverage` and `quality_coverage`. Provide `treatment_coverage` for applicable selected visual treatments in preservation. Redesign also binds the chosen concept manifest. Retain target destinations and concrete control bindings through the build. A changed baseline requires review and confirmation of the changed scope.
4. During F compare default, changed, combined, reset and other material states for the frozen candidate. The QA review can attach `evidence.migration_observations`. A resolved QA review needs matching observations. Missing controls, unavailable source behavior or unobserved results remain visible to the user. A user may explicitly adapt or omit scope with retained evidence. Track native execution, effective access, visual quality and publication under their existing separate checks.

### One-for-one dashboards

Use this procedure once a native dashboard destination has been selected. Read the last scope decision before planning or resuming. List the distinct source dashboard IDs and capture each supplied URL verbatim in private evidence, including repeated and empty filter parameters. Tabs, tiles and filtered URLs for the same dashboard are views or test cases within that document. Replace stale host tasks immediately when the user adds or removes a dashboard. Retain earlier captures as history. On a changed scope, record a revised baseline and bind the user's confirmation to that revision. A prior choice covers the scope it actually showed. If the saved engagement explicitly selected a different treatment, preserve its history and start the corrected route using the existing source evidence.

Use the [dashboard scope and document mapping](migration-fidelity.md#one-for-one-document-scope). The technical handoff maps source tiles, layout, saved Topic queries, filter bindings, interactions and expected results. Use source evidence for the visual decisions. Produce one local candidate per selected dashboard. Learn the payload from the packaged native contract, or read the specifically authorized target parent when needed.

“Build drafts” selects draft preparation. For a native draft, identify the designated existing parent for each dashboard and verify the draft operation and its authority. If a parent is missing, finish local preparation for that dashboard and ask for its parent or a separately authorized new-document creation. A new-document create publishes immediately. [Dashboard operator guide](../../omni-bi-engineer/references/omni-build-export.md)

### Run the same workflow in Cursor

Open the checkout as the workspace and start from its root `AGENTS.md`. See [Cursor entry](cursor-entry.md) for the project rule, multi-root workspaces and how to diagnose conflicts. On an explicit Domo Pro Code migration, register the typed intake and route the [source specialist](../../omni-domo-migrator/references/pro-code-apps.md) before designing. For a blind test give only the business request and authorized source material. Inspect the resulting mode and treatment, retained source coverage and QA result at the end. Use the packaged [App creation preflight](../../omni-app-engineer/references/authoring-preflight.md) for a request-format question. For an uncertain runtime event, explain the missing observation and request only its redacted evidence. A disposable native App requires its own authorization.
