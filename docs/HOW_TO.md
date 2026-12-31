# Use Omni Artifact Accelerator

Start with a business question, a migration source or an existing model. The orchestrator coordinates the relevant specialists and keeps a saved engagement with decisions, editable deliverables and evidence. You can stop at a design handoff or continue to a separately authorized native candidate.

## Installation and updates

For first use, follow the [three-step local quick start](../README.md#quick-start). Say **Start Omni**. The guide uses both local packages for migrations and refactors. Artifact projects stay in a separate folder.

The complete skills bundle carries its [license](../skills/omni-artifact-accelerator/LICENSE) and [notice](../skills/omni-artifact-accelerator/NOTICE.md) inside the orchestrator directory. When packaging a permitted standalone skill or subset, include those two files with the material you distribute. Keep applicable component notices with their files, including the [DMA attribution and license](../skills/omni-bi-engineer/references/semantic-modeler/LICENSE-DMA.txt) when including the adapted semantic modeler.

### Resume a project on its original version

Reopen the original workspace, select the same checkout and ask the assistant to continue the existing project. Source checks include the checkout path, revision and product files. Moving an identical clone or pulling new product files into the active checkout can make the saved startup stale.

For a new project on a later release, use a separate workspace. To deliberately upgrade an active project, keep its journal, prepare a new entry and startup, then follow [workflow requalification](../skills/omni-artifact-accelerator/references/stage-gates.md). The package checks which earlier decisions remain current and requires a fresh candidate and reviews for an eligible upgrade. Preserve the historical evidence and inspect any remaining blocker before continuing. A downgrade of an upgraded engagement requires separate verification.

### Optional checks for operators

To validate a checkout, run `python3 -I -S -B scripts/check_package.py` from the repository root using an existing approved Python 3 runtime. The check uses the standard library. For package development and release checks, see [testing](TESTING.md).

If your organization already maintains a separate skill installation, use the read-only comparison below. Installing or updating dependencies and activating skills require the approval described in the [package-use policy](../skills/omni-artifact-accelerator/references/dependency-policy.md).

```sh
OAA_SKILLS_DIR="$HOME/.codex/skills"
python3 -I -S scripts/install_skills.py --destination "$OAA_SKILLS_DIR"
python3 -I -S scripts/install_skills.py --destination "$OAA_SKILLS_DIR" --verify
```

The public `--apply` path is disabled pending a qualified host approval gate. Do not use manual copies as a bypass. A reviewed `--upgrade-from` archive can support a read-only comparison; its manifest proves integrity only, not approval or publisher authenticity. Preserve customizations and resolve any conflict before a future authorized activation.

The agent can review the orchestrator directly in the checkout. Role planning does not launch workers or install tools. Once separately authorized activation is implemented and verified, refresh the host's discovery and retain the exact installed-source evidence.

## Native Reports Beta

Use `--surface report` for a report engagement and follow the
[report workflow](../skills/omni-artifact-accelerator/references/report-workflow.md).
The report designer and builder reuse A–F, branding, BI and independent QA.
Start with the report's decision and data, then ask about page geometry, grouping,
parameters, output formats, freshness and delivery. Confirm the source specification for a faithful migration or select among three concepts for a new or redesigned report. The existing `both` option still selects dashboard plus App.

Example: “Prepare a native Report for regional operations, with parameterized
detail, group totals and a branded header. I need a readable PDF and a separate
Excel output with stable sheet names. Keep existing caching, do not create a
schedule, and confirm the beta's supported authoring and export behavior.”

Local contracts/routing are implemented. Native Report API writing, renderer
activation, tenant qualification and SSRS/RDL/Crystal conversion are separate
work; no browser or package-install fallback is implied.

## New dashboard or App

Follow the [data-first A–F workflow](../skills/omni-artifact-accelerator/references/data-first-product-workflow.md):
verify data and the user's access, analyze/query, create the reusable narrative,
conduct artifact discovery, present three viable product options for user selection,
then resolve design and implement with security/UI/UX/PO/QA feedback each iteration.
The setup commands create a gated engagement; they do not perform the analysis or
authenticate access. [Executable gates](../skills/omni-artifact-accelerator/references/stage-gates.md)
enforce order at package entrypoints. All new modes are gated, including enhancement
and migration. Existing evidence can be reused when current. For normal chat,
explicitly configure `--selection-policy conversation-evidence-v1` at initialization
and follow the [chat-choice handoff](../skills/omni-artifact-accelerator/references/stage-gates.md#continue-an-existing-chat-choice).
It retains the actual reply for local design/coding without claiming authenticated
approval. Strict engagements never fall back automatically; native writes and
dependency use retain separate controls.

### 1. Create a private engagement

From the checkout root, have the agent initialize a new project beside the checkout. The two folders share the workspace you opened. Choose a new name or resume the existing project.

```sh
OAA_RUN="$(dirname "$PWD")/operations-pilot"
python3 -I -S -B skills/omni-artifact-accelerator/scripts/analyst_project.py init \
  --output "$OAA_RUN" --name 'Operations pilot' --mode net-new --surface both \
  --selection-policy conversation-evidence-v1
python3 -I -S -B skills/omni-artifact-accelerator/scripts/analyst_project.py plan \
  --project "$OAA_RUN"
```

Choose `dashboard`, `app` or `both` here. For `report`, follow [Native Reports Beta](#native-reports-beta). Use `--mode enhancement` for a change to an existing experience. Resume an engagement by reopening it; do not initialize over its existing files. Helpers reject symlink paths, so use canonical paths and keep all relative file references inside the engagement.

After each A–F checkpoint, use `stage-record --project "$OAA_RUN" --request <request.json>`
and `stage-status --project "$OAA_RUN"`. Before coding, the host must pass
`stage-check --project "$OAA_RUN" --action build` through its configured selection policy; native mutation authority remains separate.
See the [record schemas and host contract](../skills/omni-artifact-accelerator/references/stage-gates.md).
Do not work around a blocked gate by using a raw file writer or another authoring helper.

The initial structure is:

| Location | Purpose |
| --- | --- |
| `START_HERE.md` | Current decision, deliverable links, gaps and next action |
| `project.json` | Mode, selected surfaces, source/artifact register and decisions |
| `contracts/` | Working metric, query, design, brand and QA records |
| `inputs/` | Retained source material and imported evidence |
| `tasks/` and `requests/` | Scoped specialist work and backend exchanges |
| `deliverables/` | Editable design and implementation outputs |
| `evidence/` | Versioned checks, observations and findings |

### 2. Give the agent a concrete task

Supply what you already know about the audience, decision, requested surface, available Omni model/Topics and completion stage. A short request starts source/access qualification and analysis. After the storyteller creates the reusable narrative, the product owner asks only missing artifact questions and coordinates three distinct product options for your choice. You do not need to specify a layout or coordinate specialist interviews. Unresolved metrics need an owner, not an invented definition.

> Use $omni-artifact-accelerator to design a native operations dashboard. Supervisors need to spot late orders, compare teams and inspect exceptions. Verify access to our existing Topics, qualify the analysis and create a refresh-safe narrative, then clarify artifact requirements and show me three viable product options. After I choose, resolve the design and prepare a local reviewable handoff. Keep unknown targets and freshness explicit; do not write to the tenant yet.

For an App:

> Use $omni-artifact-accelerator to design a native Omni App for capacity planning. Let a viewer choose a region, adjust a clearly hypothetical scenario, inspect the governed baseline and reset. Keep applied results separate from pending inputs. Identify which calculations belong in the model and which are presentation-only. Prepare the task flow and implementation contract before native construction.

For `both`, assign each requirement to dashboard, App or both. Shared metrics can use one governed definition; each surface still needs its own composition, target document and evidence.

For a substantial App, carry the intended experience alongside the metrics:

> Use our existing audience, metric, website and logo decisions. Create a branded introduction leading into a focused investigation workspace; returning users should be able to enter the work directly. Keep the selected period and entity through navigation. Compare frontend treatments of this same task and resolve type/image hierarchy, useful detail, narrow behavior and purposeful motion. Use CLI/MCP only; retain rendered checks as unrun.

Use the [shared experience brief](../skills/omni-design-systems/references/experience-brief.md) and [named requirement examples](../skills/omni-artifact-accelerator/references/design-intent.md#experience-requirements) to retain these choices in existing contracts. Reuse supplied answers; ask only about consequential missing choices. A direct workspace without imagery is equally valid when selected. The [context-transfer studio](../skills/omni-design-systems/references/experience-context-studio.md) demonstrates contrasting original treatments of the same task.

### 3. Design and implement the selected scope

For substantial work, use the [product-intent guide](../skills/omni-artifact-accelerator/references/product-intent.md)
to add product context to the existing intent specification and select it. Keep
attributable notes inside the private engagement. Then generate its readable view:

```sh
python3 -I -S -B "$OAA_HELPER" product-brief --project "$OAA_RUN" \
  --output deliverables/north-star-v1.md
python3 -I -S -B "$OAA_HELPER" product-check --project "$OAA_RUN"
```

Here `OAA_HELPER` is the selected `analyst_project.py`. The North Star is a versioned
projection, not another authority; edits become proposals for a new selected intent.
Packets carry current product context. Focused repairs reuse existing decisions and
need no extra interview. Product fit, independent creative critique and correctness
are separate reviews; neither these commands nor role planning activates skills.

Analyst and BI engineering establish meaning, queries and evidence before design. Storytelling is required for the new-product narrative; it feeds the artifact interview and three-option comparison. After user selection, designers, branding and design systems resolve the product, with motion and other specialists for relevant selected behavior. Engineering implements the resolved handoff against available target capabilities.

Use the [Data Experience Design Studio](../skills/omni-design-systems/references/experience-curriculum.md) when developing a substantial design, addressing craft feedback or practicing a new technique. Select the relevant role lessons, write a concrete design thesis and compare suitable visual structures from the pattern atlas. The worked studios demonstrate how to diagnose and revise a generic starting composition; ordinary engagements need only the lessons that improve the actual task.

For a substantial new experience or material redesign:

1. Complete A–C access, analysis and reusable narrative, then retain the D artifact brief: audience/task, website/brand authority, experience ambition and target constraints.
2. For new products/reconception, present exactly three viable, materially different visual concepts on the same analytical scope and accepted quality ambition, then wait for the user's selection. Change experience structure or interaction, not only palette. Each concept retains a representative visual and requirement coverage; three prose pitches are insufficient. Original static SVG specimens are an explicitly unrendered CLI-only route. Focused work or an already selected product reuses the current direction.
3. Resolve type/spacing roles, native grid or App geometry, chart axes/labels/units, states, keyboard path and exact query dependencies. Check native feasibility before committing to an unsupported interaction.
4. Implement a cohesive candidate, then obtain security, UI/UX, PO and independent QA feedback on each iteration. Return permitted captures and material deviations to the designer; correct findings and repeat affected checks.
5. Keep independent numerical, craft, native behavior and human-usability evidence separate. Update the engagement index and artifact/query records; missing testing remains visible.

Use a focused review for a narrow correction. Preserve a faithful migration's source obligations and record adaptations rather than imposing a redesign.

Respect explicit tool constraints. If browser/rendering work is prohibited or unavailable, continue with supported specifications, code and CLI/MCP checks. Mark rendered alternatives, native appearance and native interactions as `not_run` where unobserved; do not claim prose alternatives or an API readback close those lanes. This limitation does not create a new permission gate for already authorized work.

For reproducible review evidence, author the scoped specification described in [design evidence](../skills/omni-qa-analyst/references/design-evidence.md), then freeze it after the selected checks:

```sh
python skills/omni-artifact-accelerator/scripts/analyst_project.py design-freeze \
  --project "$OAA_RUN" --spec "$OAA_RUN/contracts/design-review-spec-v2.json" \
  --output contracts/design-review-v2.json
python skills/omni-artifact-accelerator/scripts/analyst_project.py design-check \
  --project "$OAA_RUN"
```

The checker detects missing or stale recorded evidence. It cannot judge visual quality, authenticate a reviewer, or grant customer acceptance. Keep unfinished lanes visible and create a new review after changed inputs and affected retests.

Use the [ideation playbook](../skills/omni-design-systems/references/ideation-playbook.md) for material new concepts, [dashboard patterns](../skills/omni-dashboard-designer/references/dashboard-patterns.md) or [App patterns](../skills/omni-app-designer/references/app-patterns.md) for composition, and [usability testing](../skills/omni-qa-analyst/references/usability-testing.md) for task evaluation. A focused edit need not restart discovery. Mark mock data and unimplemented actions clearly; without participants, provide the test script and retain `not_run` status.

When native construction is requested, inspect the actual target and permissions first. Follow [native build/export](../skills/omni-bi-engineer/references/omni-build-export.md) for dashboards and [the native App contract](../skills/omni-app-engineer/references/native-app-contract.md) for Apps. Initial App construction starts from an operator-created workbook-only named draft, inspected governed queries and a reviewed runtime bridge. The helper does not create those prerequisites or certify an invented browser API.

For net-new provisioning or a tool/authentication configuration outside the migration adapters, use [bounded native authoring](../skills/omni-artifact-accelerator/references/native-authoring.md). Record the exact official tools and capabilities used so the workflow is reproducible. Preserve complete tile definitions for styling/title updates and inspect the exact draft before publishing.

## Keep context current

When feedback changes the design, create a new intent version and select it through the existing [design-intent workflow](../skills/omni-artifact-accelerator/references/design-intent.md). `intent-check` exposes a derived current/historical intent index. Update the engagement's `START_HERE.md` with the selected experience, source/query/runtime references, brand/content mode, usable content width and height, and remaining verification gaps. List replaced proposals as historical; do not rewrite frozen review evidence.

For an App, the BI and App engineers resolve the [exact data-input contract](../skills/omni-app-engineer/references/native-data-input.md). Mark each payload as observed or simulated and distinguish CLI exports, source templates, assembled HTML and the native runtime. For a demo, branding resolves [original, verified or fictional presentation names](../skills/omni-branding/references/demo-presentation.md); geography and source identity retain their own evidence. These choices fit existing structured requirement values and query/runtime records.

For a specialist handoff, start with the reviewed inputs inside the private project. Get their current file hashes before preparing the [assignment](../skills/omni-artifact-accelerator/references/task-routing.md#assignment-and-execution).

```sh
python3 -I -S -B skills/omni-artifact-accelerator/scripts/analyst_project.py packet-bindings \
  --project "$OAA_RUN" --role app-engineer \
  --input contracts/queries.json \
  --input contracts/runtime-v1.json \
  --input evidence/callback-v1.json
```

Use the returned bindings in `tasks/assignment-v1.json`. Specify the role, task, scope, dependencies, outputs and acceptance conditions. Review the assignment and pass it with `--assignment`. Passing it as an ordinary input leaves the work untracked.

```sh
python3 -I -S -B skills/omni-artifact-accelerator/scripts/analyst_project.py packet \
  --project "$OAA_RUN" --role app-engineer \
  --input contracts/queries.json \
  --input contracts/runtime-v1.json \
  --input evidence/callback-v1.json \
  --assignment "$OAA_RUN/tasks/assignment-v1.json" \
  --output "$OAA_RUN/tasks/app-engineer-v1.json"
python3 -I -S -B skills/omni-artifact-accelerator/scripts/analyst_project.py packet-check \
  --project "$OAA_RUN" --packet tasks/app-engineer-v1.json
```

If the task needs an alias manifest, add it as an `--input` to both commands that select files and refresh the bindings before writing the assignment. Register reviewed versions with `register` where appropriate. Paths mentioned inside other JSON files do not automatically include their bytes. Recheck before dispatch/resume; a stale packet returns nonzero and must be regenerated against the resolved selection. This checks declared input consistency, not complete dependency coverage, permissions or native execution. Keep the existing 256 KiB packet limit and reviewed host handoff for larger assets.

## Migrate an existing experience

Begin with a bounded source scope: one report, Page, dashboard, workbook or analytical workflow. Preserve original files and IDs, independently list all selected objects and retain unsupported behavior. An image is useful appearance evidence; configuration, original results, observed state and permissions supply different evidence.

Resume an existing migration by its saved project. For new work, follow [migration routing](../skills/omni-artifact-accelerator/references/migration-routing.md). Reuse an explicit destination or ask how people will use the result. For a one-to-one Looker dashboard, observed fit can support a dashboard recommendation. For a 1:1 Sigma analysis, check whether an editable workbook or native dashboard can reproduce the selected behavior. Use the BI Importer only on explicit request.

Check the [source matrix](parser-coverage.md#choose-a-source) before starting a project. For a new [Lightdash pilot](../skills/omni-artifact-accelerator/references/lightdash-migration.md), stop at read-only review and the optional comparison. Skip the build steps below.

For a build, omit `--surface` when the destination is open. The helper returns the [next question](../skills/omni-artifact-accelerator/references/work-intent.md#choose-the-migration-target) without creating a project. This example assumes the user chose a dashboard and wants to preserve the original analysis. Run it from the accelerator root with an approved private parent and a new sibling folder. Use the conversation policy for an ordinary chat. Keep the default host-verified policy where required.

```sh
OAA_MIGRATION_RUN="$(dirname "$PWD")/migration-pilot"
python3 -I -S -B skills/omni-artifact-accelerator/scripts/analyst_project.py init \
  --output "$OAA_MIGRATION_RUN" --name 'Migration pilot' \
  --mode migration --migration-treatment preserve --surface dashboard \
  --selection-policy conversation-evidence-v1
```

For example: “Use the Periscope migrator inside this accelerator to inventory the
selected CDT dashboard and preserve its filters and metric definitions in Omni.
Reuse our existing Topic if compatible; identify real backend gaps for DMA. Keep
unsupported behavior and manual evidence explicit, and prepare a reviewed native
candidate before publication.” Supply the existing scope, files or URLs and
authorization; do not paste credentials. A real source/target pilot still needs
independent numerical, visual, interaction and effective-access evidence.

For Metabase: “Use the Metabase specialist inside this accelerator to migrate the
selected dashboards and questions. Preserve tabs, repeated cards, filters and
metric definitions; show unsupported behavior before proposing adaptations.
Reuse compatible Omni Topics and send genuine semantic gaps to DMA. Keep source
query permission separate from publishing the Omni candidate.” Supply the
instance/version, selected IDs and available files through approved channels.
At E, confirm one source-matched specification for preservation or choose from three equally scoped redesigns. See [work intent](../skills/omni-artifact-accelerator/references/work-intent.md). Reuse valid answers and record the desired App refresh
policy when an App is selected; no custom policy is a valid answer.

### Try a small Sigma migration

For a [single Sigma report](../skills/omni-artifact-accelerator/references/sigma-interview.md), start in the folder containing both accelerators.

> Read `Omni-Artifact-Accelerator/AGENTS.md`. Migrate this Sigma page 1:1. Check my existing Topic and recommend where to put the analysis before building. Here's the page link and the date range I use.

A link starts discovery. If the agent cannot read the definition, it will identify the missing input. An editable **Omni workbook** holds the analysis. The optional **Excel tracker** records priorities and sign-off. A shared date control may favor a dashboard. Live workbook writes require a qualified host and separate authorization.

To resume, name the saved engagement in the same workspace. To evaluate an import instead, ask explicitly for “BI Importer preflight only.” [Routing, checks and recovery](../skills/omni-artifact-accelerator/references/migration-routing.md)

### Review a Domo Page

Follow the [source guide](../skills/omni-domo-migrator/SKILL.md) and [visual pilot](../skills/omni-artifact-translator/references/domo-visual-pilot.md). Preserve Card metrics, repeated placements, filters, Beast Mode calculations and access rules. Confirm the modeling route before implementation. The local source wrapper requires an approved runtime and read scope. Use the [accepted companion contracts](parser-coverage.md#what-this-package-implements-now) and [visual capture](../skills/omni-artifact-translator/references/domo-visual-run.md) for the build handoff. Verify both the visual evidence and backend references even when reusing a Topic.

### Try the offline reader with a synthetic example

This example demonstrates file intake only. It is a tiny supplied Looker API-shaped object, not a customer export or complete migration. It deliberately leaves query, filter, security and layout evidence unavailable.

```sh
cat > "$OAA_MIGRATION_RUN/inputs/sample-dashboard.json" <<'JSON'
{
  "id": "synthetic-dashboard",
  "title": "Synthetic operations overview",
  "dashboard_elements": [
    {
      "id": "synthetic-note",
      "type": "text",
      "title": "Scope note",
      "body_text": "Synthetic example. No customer data or live query."
    }
  ]
}
JSON
python3 -I -S -B skills/omni-artifact-translator/scripts/translate_artifact.py \
  "$OAA_MIGRATION_RUN/inputs/sample-dashboard.json" --format looker-api \
  --output "$OAA_MIGRATION_RUN/inputs/source-inventory.json"
python3 -I -S -B skills/omni-artifact-accelerator/scripts/analyst_project.py register \
  --project "$OAA_MIGRATION_RUN" --kind sources \
  --path inputs/sample-dashboard.json --id source-original-v1
python3 -I -S -B skills/omni-artifact-accelerator/scripts/analyst_project.py register \
  --project "$OAA_MIGRATION_RUN" --kind sources \
  --path inputs/source-inventory.json --id source-inventory-v1
```

Inspect the inventory and its gaps. Translation saves a bounded projection; it does not create Omni content, establish export completeness or prove equivalent behavior. Use a fresh output filename for a new source version.

For a real pilot, ask:

> Use $omni-artifact-accelerator to migrate the selected source dashboard into a native Omni dashboard. Keep every selected placement, control, content item and unsupported action in the inventory. Preserve metric meaning and the observed source state. Propose clearer labels and layout separately from parity. Reuse our existing Topic where its bindings are compatible; send only actual model gaps to DMA. Start with source inventory, scope and a local candidate plan.

The normal sequence is **inventory → choose route → freeze scope → bind metrics → design/build → compare → review**. Every object receives an explicit migrate/defer/exclude disposition; unsupported does not mean completed. When both surfaces are selected, freeze and reconcile their assignments separately. Follow the [migration lifecycle](../skills/omni-backend-handoff/references/migration-lifecycle.md) for exact scope and return contracts.

Connected acquisition needs its own configured credentials and allowed operations. Retain the whole capture directory, not just its JSON envelope. Do not replace missing attachments with remote paths a host cannot access, execute extracted source code, or silently substitute a different chart interaction.

## Work with Data Model Accelerator

For existing warehouse tables, try “Our tables are ready. Use the Omni-only modeling lane to translate our existing metrics, create a Topic if needed, and build the App. Our regional managers may see only their own regions.” The coordinator checks ownership first, inventories the available Topics, and prepares a branch change only in the selected scope. [Standalone modeling steps](../skills/omni-artifact-accelerator/references/standalone-modeling.md)

[Data Model Accelerator](https://github.com/exploreomni/Data-Model-Accelerator) owns upstream work and the semantic objects in its handoffs. An OAA-only engagement can own a scoped Omni semantic change on existing warehouse objects.

For an existing DMA delivery, give the orchestrator its curated `omni/SEMANTIC_REVIEW.json`, the saved engagement context and any independent report inventory. Ask the agent to use the [DMA handoff contract](../skills/omni-artifact-accelerator/references/dma-handoff.md). The importer retains a pinned candidate and unresolved definitions; it does not execute the source project or deploy a model.

> Use $omni-artifact-accelerator with this Data Model Accelerator handoff. Preserve the selected domain, route and accepted decisions. Design the requested dashboard and App against the current definitions. Send missing grain, metric or field requirements back through $omni-backend-handoff, with affected assets and independent expected cases. Reconcile returned changes and reopen affected QA; keep backend deployment and frontend acceptance separate.

The exchange is `request → respond → receive → select`. A response accounts for each requirement as proposed, unresolved or declined; selecting it only chooses a local working candidate. Use the [cowork contract](../skills/omni-backend-handoff/references/cowork-contract.md) for exact commands. The [optional saved-state integration](../integrations/data-model-accelerator/README.md) records checked frontend scope/returns as supporting evidence in DMA without replacing its stages or finalizer.

Compatibility is explicit. Read the declared producer revision and schema in the source guide before importing a DMA source inventory. Do not spoof a revision to make a newer producer pass. The current DMA repository and a supported historical producer contract are not automatically interchangeable.

## Brand and reusable assets

The branding specialist reuses existing decisions and asks for the company website URL and approved guidelines, logos, fonts or images when missing. Website observations inform a proposal; they do not establish asset reuse rights or formal brand approval.

If you explicitly choose a supplied brand authority and no website research, the agent records a `website` requirement as explicitly omitted with your decision reference and selected surfaces. The helper then preserves that answer instead of repeating the generic website question. Supplying a logo alone does not imply this omission. See [saved interview decisions](../skills/omni-artifact-accelerator/references/design-intent.md#one-short-interview-persistent-decisions).

> Use $omni-branding for this customer dashboard and App. Use the company website URL and approved assets I supply. Separate observed styling from accepted brand rules, preserve image/font provenance and permissions, and map the shared colors and typography to each supported Omni surface. Keep category colors stable and provide a fallback where an asset cannot load. Produce the brand contract and previews without changing a shared theme.

Use the [brand interview and contract](../skills/omni-branding/references/brand-contract.md). Keep application theme, dashboard/document theme and App CSS mappings distinct. Check actual contrast, font fallback, logo legibility, keyboard focus and reduced motion. Public visibility does not authorize broad crawling or unrestricted asset downloads. Organization-wide theme changes are separate from a local design request.

## Give a specialist a bounded task

Design-context packets now include motion and storytelling roles, and expose `design_context.selected_intent`. Before dispatch or resume, reconcile this pin with the current `intent-check` result and recheck the declared input hashes. Regenerate a stale packet; it is not a live connection to later user decisions. Direct specialist calls use the same current selection. Large assets/candidates still need the existing explicit bounded host handoff when they exceed packet limits; do not silently exclude them.

Follow the [assignment example](#keep-context-current) with `--role data-analyst` and the reviewed metrics contract. Use `packet-bindings` first, then pass the resulting assignment via `--assignment`. Run `packet-check` before claiming work. The helper records hashes of the selected files and saves the assignment. The coordinator reviews disclosure, claims the task and chooses a worker or inline execution.

Keep the selected inputs within 256 KiB. Split larger tasks and record any missing dependency explicitly. See [task routing](../skills/omni-artifact-accelerator/references/task-routing.md) for the assignment schema and claim procedure.

## Verify and hand off

```sh
python skills/omni-artifact-accelerator/scripts/analyst_project.py verify \
  --project "$OAA_RUN"
```

`consistent` means checked structure and recorded file hashes agree. Empty working contracts are reported, and unregistered files are outside this check. It does not mean the design is complete, values are correct, permissions are equivalent, the App works or publication occurred.

A useful handoff contains the editable design/code, metric/query and brand contracts, source-to-target crosswalk, current candidate references, independent numerical and interaction evidence, known gaps and the next action. Keep `START_HERE.md` current. Freeze versioned deliverables before registering them; changing registered bytes is a freshness finding, not an invisible update.

Use [QA and delivery guidance](../skills/omni-artifact-accelerator/references/qa-release.md) to distinguish local checks, native behavior, effective access, usability, business acceptance and publication. A native draft is reviewable work; publication is a separate action. Reconcile uncertain writes before retrying and preserve unrelated editors' work.

### From a local candidate to native delivery

**Creating a new App document publishes the initial version immediately.** Obtain separate approval for the exact candidate and destination through a qualified host. For existing documents on Windows 11, [Start Omni](windows-setup.md) can check draft access and App publication separately through its built-in API integration.

| Intended operation | Implemented route and boundary |
| --- | --- |
| Build or update a native dashboard | [Dashboard adapter](../skills/omni-bi-engineer/references/omni-build-export.md) on an existing named development draft |
| Add an App to an existing workbook | [Initial App adapter](../skills/omni-app-engineer/references/native-app-contract.md), using inspected queries and a reviewed runtime bridge on a workbook-only named draft |
| Update existing App HTML | [Authoring preflight](../skills/omni-app-engineer/references/authoring-preflight.md) prepares and verifies an exact named-draft HTML-only change. Queries and security settings stay outside that request |
| Create a new App document | [Bounded native authoring](../skills/omni-artifact-accelerator/references/native-authoring.md) prepares reviewed HTML, semantic queries, model, new identifier and locked resource settings after A–F review |
| Publish the complete main App draft | `app-publish-prepare` checks the previously frozen and reviewed whole draft, including queries, controls, metadata, settings and HTML. `app-publish-verify` compares supplied publication/readback captures. Branch-attached drafts are outside this route. See [publication preflight](../skills/omni-app-engineer/references/authoring-preflight.md#publish-the-complete-reviewed-main-draft). |
| Prepare a native Report | [Reports Beta helpers](../skills/omni-artifact-accelerator/references/report-workflow.md) prepare definitions and retain qualification/readback/export evidence. No report execution, publication or distribution tool is enabled |

The preparation helpers run locally. An authorized host sends the request. Where configured, the [operator-integrated write gate](../skills/omni-app-engineer/references/authoring-preflight.md#operator-integrated-write-boundary) rechecks the request and records the attempt before sending. If the result is uncertain, reconcile it before trying again. For a dashboard and an App, retain separate documents and evidence for each.

## Host configuration and troubleshooting

The optional local stdio host is `skills/omni-artifact-accelerator/scripts/visual_mcp.py`. Discover its arguments locally:

```sh
python skills/omni-artifact-accelerator/scripts/visual_mcp.py --help
```

Configure only the source request, target documents and exact candidate operations authorized for the engagement. Dashboard writes, existing-App edits and initial App creation have separate grants. Tokens belong in approved secret channels, never prompts, source JSON, command arguments or committed files. See the [connected workflow](../skills/omni-artifact-accelerator/references/connected-visual-migration.md) and the selected source guide for host-specific steps.

| Symptom | Next step |
| --- | --- |
| Assistant cannot find the accelerator | Open the workspace that contains the clone and give the relative path to its `AGENTS.md` as in the [quick start](../README.md#quick-start). For a separately managed skill installation, check its configured directory and refresh host discovery. |
| Installer reports customization | Inspect and preserve the existing folder; use a supported exact-baseline upgrade or a fresh approved directory. |
| Helper rejects a path or existing output | Use canonical paths without symlinks and a new output filename; keep relative evidence paths inside the engagement. |
| YAML dependency is unavailable | Retain the runtime gap and prepare the exact dependency/action request for explicit sign-off; use a source-only route where sufficient. Do not install or activate dependencies automatically, including those declared by customer exports. |
| Comparison is inconclusive | Inspect source state, identity, complete result coverage and persona/data-time evidence. Matching rows alone cannot fill missing provenance. |
| Native capability or runtime bridge is unavailable | Continue the local specification and provide an explicit operator handoff. Do not invent an API or change the requested surface. |
| Claude/ChatGPT cannot run the local host | Use a configuration with local process/file support or an explicit operator-assisted transfer. Installing this repository does not create a remote connector. |

For package checks, optional integration dependencies and contributor test commands, see [Testing](TESTING.md).

## First-delivery quality

For substantial Apps and dashboards, follow the [first-delivery workflow](../skills/omni-artifact-accelerator/references/first-delivery.md). Extend the existing selected intent with optional delivery annotations and use stable destination IDs in the resolved design. Run `experience-check --project PROJECT`, then `plan --project PROJECT`; reconcile uncovered requirements before claiming completion. The roles are responsibilities, not a request to spawn every specialist. Use the existing scoped assignment route for actual parallel work.

Generate review obligations from the selected design/intent before collecting cases. Include each selected destination/context and applicable lane; missing applicability remains open. For a focused change, name the affected obligations and retain the full inventory. Follow the typed fields and example in [design evidence](../skills/omni-qa-analyst/references/design-evidence.md).

Build one complete task slice, including detail/return where selected, and qualify selected data/media/asset boundaries early. The designer reviews the assembled result across all consequential destinations. Keep CLI-only restrictions and unobserved lanes explicit. `ready_for_review` is structural coverage, not native or aesthetic approval. New frozen reviews enforce destination/journey bindings. Historical reviews remain readable with unassessed destination coverage; omitted fields cannot make a new review historical. A retest closes only the matching obligation and current candidate, and endpoint screenshots do not establish interaction.

Keep the initial candidate, internally revised first delivery and a compact prompting/revision log outside the repository. Distinguish necessary clarification, repeated questions, corrections to supplied requirements and new scope. Internal critique should repair routine design gaps before delivery; it must not fabricate rendering or customer feedback to meet a prompting target.

From the repository checkout, `python scripts/install_skills.py --destination "$OAA_SKILLS_DIR" --verify` compares the active directory to the source package without changing it. Exit 0 means exact package-skill parity; exit 1 reports missing/changed/extra files. Retain the version and source manifest hash with rehearsal evidence, and ensure the host loads those files. Do not overwrite customized skills to force parity; retain the conflict for a separately authorized upgrade; activation is currently disabled.

## Reuse behavior without inheriting a layout

Use the A–C evidence and D brief before selecting example treatments for a new product; retain the three-option comparison and user's selection in the existing per-surface design-review context. Follow the [principle/choice/pattern distinction](../skills/omni-design-systems/references/experience-brief.md). Direct treatment is appropriate for a focused change or an already selected product. All routes still need appropriate implemented-result evidence; native dashboards and faithful migrations retain their own scope.

For Apps, [behavior controllers](../skills/omni-app-engineer/references/experience-behaviors.md) can supply state and lifecycle while the engagement renderer supplies presentation. The [portable assembly walkthrough](../skills/omni-app-engineer/references/portable-assembly.md) creates a local candidate from explicit source pins without a prescribed shell or native SDK. Keep the manifest and applicable contract files in current-intent dependencies. Use a fresh output directory for each candidate; inspect the resulting journey and bind the actual native inputs separately.

The original [behavior studio](../skills/omni-app-engineer/assets/behavior-studio.html) is an optional same-task comparison. Similarity is acceptable when justified by the user/task; novelty, extra motion and extra screens are not completion criteria. Under CLI-only/no-rendering constraints, report structural and simulated behavior separately from unobserved visual/native quality.

## Improve buttons, search and columns

Use the [control-craft guide](../skills/omni-design-systems/references/control-craft.md) for a substantial interface or a named quality gap. Reuse the current selected design rather than repeating intake. Choose control semantics first, then resolve brand tokens and anatomy; a command menu, form selection, destination link and in-page tab are different tasks even when visually similar.

The [control studio](../skills/omni-app-engineer/assets/control-studio.html) provides original synthetic examples. Copy only selected primitives into the engagement, keep their exact hashes with the existing assembly inputs, and write the renderer for the chosen task. It does not supply a native bridge, remote search service, durable preferences or a universal App shell. See [control implementation](../skills/omni-app-engineer/references/control-primitives.md) for binding, lifecycle and limits.

For remote search, inspect the actual query/filter route and callback identity before connecting a text field. Declare draft, applied and displayed-result scope, whether restoration runs a query, and reset semantics. A locally filtered partial result is not a complete warehouse search. In a migration, preserve source defaults, field identities and accepted behavior; route genuine model gaps through the existing DMA handoff.

Qualify only the affected task and conditions. CLI-only work can establish source behavior and saved API state, while visual fit, browser focus and actual host execution remain unobserved. Keep pilot evidence and private planning outside the package. Optional reading is linked from the control guide; no course enrollment or completion is needed to use the skills.

## Spatial modeling

Choose `spatial-modeling` in a selected App requirement only when modeling helps the task. The role plan adds the modeler and App designer/engineer; ordinary dashboards and custom charts keep their established routes. Read the [3D curriculum](../skills/omni-design-systems/references/3d-curriculum.md), [model brief](../skills/omni-3d-modeler/references/brief-handoff.md) and [spatial integration contract](../skills/omni-app-engineer/references/spatial-integration.md).

For harness source review, follow [its runbook](../harness/README.md). The compiler and viewer sources are available; processing customer input and promoting assets requires a separately qualified isolated host. A missing runtime yields a brief and blocked request, never a host-execution fallback. Native and visual evidence stay separate from synthetic source checks.

## Native procedural scene workflow

1. **Describe the task and fidelity.** Give the existing orchestrator the audience,
   inspection/decision, App surface and references. Reuse current brand decisions.
   State whether dimensions are measured or illustrative. A logo authorization
   does not authorize a font/engine import.
2. **Choose the route.** Use a scene-only illustration, governed spatial analysis,
   or separately isolated asset processing. Stay in 2D when it answers the task
   more clearly. The native procedural route needs no artificial backend project.
3. **Prepare bounded original scene data.** The modeler follows
   [procedural craft](../skills/omni-3d-modeler/references/procedural-craft.md) and
   the [native contract](../skills/omni-app-engineer/references/native-scene-framework.md).
   Supply stable part IDs, materials, useful named views and original dimensional
   expectations. The three included synthetic geometry fixtures illustrate
   different topologies; they do not prescribe customer layouts.
4. **Review runtime before loading it.** First-party validators/builders/session
   code can be checked locally with the existing runtime. The renderer adapter
   accepts an explicitly supplied engine, but supplies no dependency acquisition
   or approval. Prepare exact package/closure/action permission and qualify the
   supported loading route. The current classic assembler and resource policy
   have not qualified the candidate module engine.
5. **Compose one useful path.** Bind container sizing, semantic entity/view
   controls, selection/evidence/return and optional camera motion. Use one session
   for initialization, cancellation, reduced motion and teardown. Preserve the
   exact-value/list route if graphics fail. For analysis, use the existing query
   contract and the optional native scene data bridge; for decoration, omit it.
6. **Check only what you can observe.** Run the focused source checks below.
   After runtime and native write authorization, qualify one small original
   textured shape before complex scenes. Native readback, rendered interaction,
   access, performance and user acceptance are separate lanes. CLI-only runs do
   not qualify visual polish. Keep receipts and pilot histories outside the repo.

For developers working on trusted first-party source:

```sh
env -u NODE_OPTIONS -u NODE_PATH node --test tests/test_native_scene_geometry.js tests/test_native_scene_session.js tests/test_native_scene_integration.js
python3 -I -S -B scripts/check_package.py
```

These commands use existing runtimes and standard-library facilities; they do
not install/load Three.js, contact Omni or render a browser. Installing the skill
bundle, loading dependencies, publishing an App and pushing the repository each
retain their existing authorization boundaries.

## Host startup and delivery assessment

For substantial artifact work, use the [execution procedure](../skills/omni-artifact-accelerator/references/execution-workflow.md)
before the first new stage. It provides exact startup/ownership/candidate/evidence
request shapes and source expectations. New projects use `experience-evidence-v1`;
older engagements retain their history and may adopt it explicitly on resume.
Maintenance and focused repairs do not require a new engagement or fresh concept
selection. The helpers below use original code and the existing Python standard
library; the optional source check also invokes existing Git for a read-only remote
reference lookup. `$OAA_HELPER` points at the selected `analyst_project.py` and
`$OAA_RUN` at the existing engagement outside this repository.

```sh
python3 -I -S -B "$OAA_HELPER" run-start --project "$OAA_RUN" --request startup.json
python3 -I -S -B "$OAA_HELPER" run-guidance --project "$OAA_RUN" --request guidance.json
python3 -I -S -B "$OAA_HELPER" phase-check --project "$OAA_RUN" --request phase.json
python3 -I -S -B "$OAA_HELPER" run-check --project "$OAA_RUN" --request readiness.json
python3 -I -S -B "$OAA_HELPER" candidate-freeze --project "$OAA_RUN" --request candidate.json
python3 -I -S -B "$OAA_HELPER" delivery-check --project "$OAA_RUN" --request delivery.json
```

Run these at their applicable phases, not as one startup batch. `run-start` names
the execution-contract path and `source_expectation`; record the actual checkout,
require a pinned clean revision, or verify latest main explicitly. When requested
and permitted, `source-check --request source-check.json` with `{"id":"entry"}`
reads configured HTTPS origin/main and writes a receipt. Latest startup requires
that receipt within ten minutes and the matching clean checkout. It does not fetch,
install, activate or silently replace an older checkout. The verified pin remains
stable for the run; it does not track future remote updates automatically.

`run-guidance` takes `id` and `loaded_guidance` paths after actual reads;
`phase-check` takes an `action`, such as `analysis`, `brief`, `options` or `candidate`.
It checks only that phase's prerequisites. A declared read is not proof of reading,
comprehension or agent dispatch. Do not apply full run-check prematurely at A/D.
`run-check` takes `run` and `execution` paths. `delivery-check` adds `candidate` and
`evidence` paths. Paths inside requests are engagement-relative. Exit 0 means
structural readiness, exit 1 identifies gaps and exit 2 rejects invalid input.
These are local assessments, not native writes or authorization. Candidate requests
include actual `builders`. Gated assembler builds already freeze and return their
candidate; do not duplicate that freeze. Retain the first candidate before review
and obtain all four consulting dispositions before creating a revision. No rendering
permission means visual quality remains unobserved even when publication succeeds.
Keep authorized candidate preview, verified selected scope and published/read-back
status separate. Preview can enable native observation; it must retain the actual
write authority and any immediate-publication side effect. Neither a stage-release
status nor four source consultations erase outstanding delivery findings. See the
[control cases](../skills/omni-app-engineer/references/control-primitives.md#assembled-control-regressions)
for custom hidden panels, scope/status agreement and long-label regressions.

## Migrate WebFOCUS content

Invoke `omni-webfocus-migrator` within the accelerator engagement. Start with the
[run guide](../skills/omni-artifact-accelerator/references/webfocus-visual-run.md):
qualify the installed version and source scope, retain original files and an
independent page/visual inventory, verify the capture, then project requirements.
Use the existing backend exchange and A–F gates before native design/build.

The initial connected reader only enriches already selected scope through explicitly
allowed repository reads. It does not execute FEX, discover the whole tenant,
render imported HTML, create target artifacts or reproduce ReportCaster schedules.
Keep source exports/results private and outside the package. Capture completeness,
numerical parity, runtime access and business acceptance require separate evidence.

## Migrate ThoughtSpot Liveboards and Answers

Ask: “Use the ThoughtSpot specialist to migrate these selected Liveboards and
Answers. Preserve filters, repeated placements, notes, exports and access behavior;
show unsupported requirements alongside the source specification for my confirmation.”

Follow the [ThoughtSpot workflow](../skills/omni-artifact-accelerator/references/thoughtspot-visual-run.md):
qualify tenant/Org/version/principal, transfer JSON TML plus an independent inventory,
retain originals and map exact pointers, then register the capture and projection.
Optional connected metadata enrichment, saved-result queries and PNG/PDF renders
need distinct source grants. The supplied Spotter MCP checker performs no remote
calls. YAML/unknown code stays inert. Continue through A–F and the existing DMA
handoff when real backend gaps exist; no ThoughtSpot DMA producer is assumed.
Local validation does not certify a live migration.

## Migrate Qlik sheets and analytical behavior

Ask: “Use the Qlik specialist to migrate these selected sheets to Omni. Preserve
our measures, selections and security. Show me the source specification and flag unsupported behavior before I confirm it.”

Follow the [Qlik workflow](../skills/omni-artifact-accelerator/references/qlik-visual-run.md).
Start with supplied original definitions and independent scope, or an already
authorized official MCP connection. QIX needs a separately qualified transport;
Cloud Reports rendering is optional and separately granted. Keep QlikView and
client-managed profiles distinct. Use existing Omni fields or scoped DMA
requirements; no Qlik DMA parser is assumed. Record cache/refresh choices in D,
actual design selection in E, and distinct numerical/visual/access acceptance.

## Migrate MicroStrategy and Strategy content

Ask: “Use the MicroStrategy specialist to migrate these selected dashboards and
reports to Omni. Preserve prompts, selector behavior, metric meaning and exports;
show me exactly what needs redesign.”

Follow the [Strategy workflow](../skills/omni-artifact-accelerator/references/microstrategy-visual-run.md).
Qualify Library and Intelligence Server versions, context path, project and
principal. Import original definitions and independently enumerated scope first.
Keep metadata, saved-instance execution, rendering and owned-resource cleanup
separate. Supplied documents/cubes and unsupported result shapes retain explicit
obligations; there is no universal pixel-perfect or formula conversion.

Use existing Omni fields or send scoped requirements to DMA. The product interview
retains fidelity, quality ambition, branding, devices, dimensional visuals, exports
and independent cache/refresh choices. Confirm the source specification or choose among three concepts for an explicit redesign before coding. Local checks do not replace live source/target acceptance.

## Migrate Cognos reports

Start with the [Cognos specialist workflow](../skills/omni-artifact-accelerator/references/cognos-visual-run.md).
Export the selected report specification XML from Reporting and record the exact
version, report identity, source principal and independent selected inventory.
Use the local importer, then `translate_artifact.py --format cognos-report` to
produce a reviewable inventory. Register both snapshot and inventory in the
existing engagement; the package then routes the source specialist automatically.

The workflow keeps A–F and your actual design choice intact. Reuse existing Omni
models before requesting backend gaps from DMA. Dashboard specs, live capture,
result parity, publication and acceptance remain separate qualification work;
this export-first reader does not make those claims.

## Migrate SAP BusinessObjects reports

Start with the [BusinessObjects workflow](../skills/omni-artifact-accelerator/references/businessobjects-visual-run.md)
and [source contract](../skills/omni-artifact-translator/references/businessobjects-source-contract.md).
Identify WebI/Universe/Crystal versions first. Import an original-evidence snapshot
or retain independent originals in a capture, translate it, register both source
and inventory, then prepare visual requirements. Reuse existing Omni bindings
or route genuine model gaps through DMA. Complete the A–F gates before coding.

For example, migrate a WebI regional-performance document while preserving its
provider-specific filters, context-sensitive totals and prompts; or reuse an
existing Omni topic and redesign the selected report as a native App after the
user chooses one of three concepts. Capture the target cache/refresh policy
independently. Full Universe extraction and Crystal print fidelity are separate
obligations. Local tools do not authorize refresh, rendering, save or publication.

## Migrate SSRS, Power BI paginated or Crystal reports

1. Choose the source specialist: [SSRS](../skills/omni-ssrs-migrator/SKILL.md),
   [Power BI paginated](../skills/omni-powerbi-paginated-migrator/SKILL.md) or
   [Crystal](../skills/omni-crystal-reports-migrator/SKILL.md). Start a `report`
   engagement for native Reports Beta; `both` still means App plus dashboard.
2. Retain approved original RDL bytes or an explicit Crystal extraction in the
   private engagement. Supply version/identity and an independent inventory,
   including missing objects. No credentials, SDK install or source code execution.
3. Use `rdl_prepare_snapshot` or `crystal_prepare_snapshot` with source/metadata
   paths, then their `*_check_snapshot` and `*_translate` MCP tools. See the
   [RDL contract](../skills/omni-artifact-translator/references/rdl-report-source-contract.md)
   and [Crystal contract](../skills/omni-artifact-translator/references/crystal-report-source-contract.md).
4. Use `report_source_import_local` to seal originals and independent inventory.
   `report_source_import_evidence` retains supplied result/render files with exact
   parameters, principal, population and freshness. `report_source_normalize_results`
   preserves decimal/integer precision; use format `report-normalized` for comparison.
   Data-result exports do not prove report calculations or pagination.
5. Continue A–F: analyze source/target, select reuse or a DMA route, establish
   narrative and output requirements, confirm source-matched pages or select a redesign concept, then resolve
   report design before authoring. Track all missing/unsupported behavior.
6. Prepare a gated native candidate with `report_prepare`. Qualify the actual native
   interface and preserve actual readback/exports through the
   [report workflow](../skills/omni-artifact-accelerator/references/report-workflow.md).
   Current helpers retain supplied evidence; they do not execute an unverified
   Report API. A report-only standalone return uses `surface: report` and
   `surface_deliveries.report`; a DMA return uses the same independent report proof.

`report_source_plan_operation` describes bounded documented SSRS metadata/definition
requests or Power BI paginated definition/async-export/status/file requests. It
never sends them. Tenant access, capacity, RLS/SSO, engine/schema version, source
execution permission, native rendering and customer acceptance still need their
own evidence. A Report page is not an App or a dashboard export.
