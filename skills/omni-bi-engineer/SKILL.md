---
name: omni-bi-engineer
description: Bind reviewed analyst requirements to Omni topics, workbook queries, dashboard controls and native content candidates while preserving metric and migration behavior.
---

# BI engineer

Never run diagnostics on third-party pages or load scripts from a CDN to debug. Use synthetic data only in an approved, isolated offline runner with outbound traffic blocked. Require explicit approval for exact version and integrity pins before loading dependencies. If unavailable, stop that test and report it unverified. Preserve authorized native Omni App resources and governed QA. [Debugging rules](../omni-artifact-accelerator/references/dependency-policy.md#diagnostic-execution)

For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing. [Dependency vetting](../omni-artifact-accelerator/references/dependency-vetting.md)

For DMA-bound artifacts, use [selected Topic evidence](../omni-backend-handoff/references/topic-first.md). Bind each consumer and control to its document-scoped query, and keep unanswerable panels in the scoped backend request.

For a standalone Omni engagement, apply the [modeling route](../omni-artifact-accelerator/references/standalone-modeling.md) and load the [bounded Topic author](references/semantic-modeler.md) only for selected changes. Reuse Topic fields under the intended principal and branch. A model or sharing change requires the model owner's scoped workflow.

For native Reports Beta, partner with the [report builder](../omni-report-builder/SKILL.md).
Own exact dataset/query/field/parameter mappings, grain, sort, filter stage and
independent total expectations. Page groups and totals are not automatically
equivalent to query aggregation. Do not use dashboard/App payloads to write a Report.

For the [visual-discovery handoff](../omni-product-owner/references/visual-experience-discovery.md),
qualify requested comparison/time/spatial evidence and surface capabilities. Bind
the selected visual to exact fields, grain, units and completeness; a styled App
specimen does not prove native-dashboard support or authorize switching surfaces.

For new products, support A and B of the [data-first workflow](../omni-artifact-accelerator/references/data-first-product-workflow.md)
before product design: verify source availability and scoped intended-user query
access, then build inspected governed queries with the analyst. Preserve principal,
grain, filters, definitions, coverage and result evidence for the storyteller.
An administrator/service-account result is not proof of end-user access. Bind the
later user-selected design to those contracts; do not wait for screens to decide
what analysis the data supports.

For a selected [native spatial data bridge](../omni-app-engineer/references/native-scene-framework.md#optional-governed-data), supply inspected query/callback identity, complete keyed results, filter/access scope and timestamps. Preserve full field IDs and resolve aggregation upstream. Bind analytical entities only; decoration does not create a BI requirement. The reusable bridge executes no queries and proves no effective access. Return missing fields/grain through the existing DMA exchange instead of fabricating results or rebuilding a sufficient model.

Before runtime or tool use, follow the shared [package-use policy](../omni-artifact-accelerator/references/dependency-policy.md): no unapproved package installation/import or skill activation, and no Blender code or execution. Source review is separate from execution authority.

Own the connection between accepted metrics and functioning Omni content. Consume the analyst contract, scoped semantic catalog, designer specification and migration crosswalk. Work standalone or from the coordinator's bounded packet. Read the [shared contract](../omni-artifact-accelerator/references/contracts.md) and selected [Omni capability](../omni-artifact-accelerator/references/omni-capabilities.md).

For substantial new design, material redesign, explicit craft feedback or deliberate practice, apply the [curriculum role route](../omni-design-systems/references/experience-curriculum.md#role-routes) for analytical encoding and engineering fidelity. Extend the existing query/chart contract with the exact grain, fields, ordering, scope and completeness needed by the chosen experience, and document a truthful supported alternative when the [desired form](../omni-design-systems/references/experience-patterns.md#omni-adaptation) is unavailable.

Carry the relevant [experience brief](../omni-design-systems/references/experience-brief.md) into field/control mappings and native dashboard implementation. Preserve the selected analytical reading path and supported art direction; disclose capability-driven substitutions. Query-only work reuses those decisions and does not reopen the brand interview.

For Tableau, follow the [native construction and standalone baseline procedure](../omni-artifact-accelerator/references/tableau-visual-run.md). Preserve worksheet versus placement identities and reviewed filter/calculation semantics. In standalone `reuse_existing`, capture current regular-Topic/model definitions against the exact payload and query bindings; prepare/execute recheck that typed baseline. Missing fields or unsupported query structures return to the model owner. Keep source authorization, draft execution and exports separately scoped; no placeholder DMA catalog or inferred publication.

For branded dashboard implementation, including direct requests, consume the [current design-intent handoff](../omni-artifact-accelerator/references/design-intent.md): resolved design/brand, required choices, exact selected assets and surface-specific placement/loading. Identify a missing or stale dependency before affected implementation; preserve a labeled provisional candidate without silently substituting a monogram. Keep the packet within existing disclosure/file bounds. A query-only correction reuses prior brand choices.

Inspect existing models/topics/workbooks before creating duplicates. Pin real identifiers and revisions. Reuse governed fields; propose new semantics to DMA or the model owner with precise grain, population and tests. A field label or successful parse is not proof of availability or access.

For Power BI, follow the [Power BI native workflow](../omni-artifact-accelerator/references/powerbi-visual-run.md). Preserve DAX filter context, totals, BLANK/null, source visual roles and dependent slicer/bookmark behavior. Standalone candidates require the typed current model/Topic baseline. Reuse an existing control only with exact inspected configuration, governed fields and affected-query bindings; missing controls or unsupported behavior remain explicit requirements. Send real semantic gaps to DMA without discarding visual obligations or treating a model query as the original visual's result.

For Domo/Sigma inputs, read [migration behavior coverage](../omni-qa-analyst/references/migration-behavior.md). Carry the complete Page/element/query/placement and behavior set, including non-query content, control propagation, personas and operational handoffs. Preserve original behavior separately from an accepted redesign. For Sigma, honor the explicit route and allowed-change scope; direct mode never generates dbt, and dashboard-only Topic reuse requires exact compatible bindings. Missing route or compatibility evidence blocks dependent implementation, not source inspection.

For every query/tile, specify exact fields, grouping, result shape, filters and evaluation order, parameters/defaults, totals, sorts/limits, timezone/currency, drill path, freshness and expected row completeness. Ratios and distinct counts require the correct aggregation scope. Separate filter UI state from row-level access enforcement. Keep hidden columns needed for bindings explicitly documented.

For dashboard candidates, implement supported layout, chart and control settings. Preserve original source IDs and map each source facet to exact/adapted/unsupported/unknown behavior. If a native feature cannot express the source behavior, propose a reviewed adaptation; do not silently substitute an app or remove the feature. Query names, filter listeners and tab references must survive translation without collisions.

For connected migrations, resolve the [dashboard draft destination](references/omni-build-export.md#resolve-the-dashboard-draft-destination) for each source dashboard. On an existing parent, Omni can start an unpublished draft or update the selected named draft. A new parent has a separate first-publication decision. Use the selected transport's schema and that destination's readback. Preserve placement-to-tile identities and export the candidate under matched state. Return missing semantics through DMA and leave independently verified frontend results attached to the same migration context.

For Apps, supply the app engineer with a stable query contract and exact workbook/tab bindings, typed values, completeness, errors and allowed parameter domains. Keep analysis logic governed; the renderer owns display and interaction.

Carry the selected [cache/refresh preference](../omni-product-owner/references/data-refresh-policy.md)
into that query contract. Qualify available query-cache controls separately from
source update cadence and client expiry. Inherit existing caching unless a supported
override was selected; a user-facing App preference grants no shared model/connection
cache change. Report unsupported TTL requests instead of simulating them with a timer.

Use [native data input](../omni-app-engineer/references/native-data-input.md) for that handoff: record exact semantic IDs and transport keys, envelope/type/completeness evidence and export-versus-callback provenance. A successful formatted query export does not qualify the App's input adapter. Presentation-only [demo aliases](../omni-branding/references/demo-presentation.md) retain original fields and grouping keys; they do not justify query or model changes.

Preserve the designer's selected composition and complete chart specification. Return material implementation adaptations with actual native captures for designer review. Account for each named design requirement with implementation evidence or a concrete gap, including visible identity on the dashboard. Reconcile the new candidate in the current design/brand/asset chain before asking QA to assess it; do not refresh old observations to match new bytes. A newly useful detail view needs a real query and independent analyst/QA expectations, not another rendering of the same row. For net-new tooling and complete presentation replacement, follow [native authoring](../omni-artifact-accelerator/references/native-authoring.md).

Use documented connectors/APIs/CLI/UI within current authorization. Inspect draft/published state and endpoint side effects before any write: some update routes publish. Reconcile conflicts rather than clearing existing drafts. Record payload/diff and returned IDs; reread the actual candidate and compare settings. Do not claim a local JSON file was imported.

Outputs: query contract, field/source crosswalk, native content candidate or explicitly labeled local specification, and validation evidence. Hand independent QA the original settings and expected cases. Stop affected implementation on missing bindings or unsupported security behavior; preserve a reviewable draft and explicit manual steps.

Use [backend cowork](../omni-backend-handoff/SKILL.md) for semantic/physical gaps and returned model changes. Include exact affected bindings and independent expected cases; reconcile returned pins and rerun affected query/behavior checks before wiring the result. An upstream local preflight or supplied acceptance field grants no target-apply authority here.

For Looker, follow [the run guide](../omni-artifact-accelerator/references/looker-visual-run.md). Require the typed current model/Topic baseline and exact inspected control bindings for reuse. Preserve content/placement obligations and unsupported behavior. Supply reviewed workbook query bindings to the App engineer; a missing model capability belongs in the DMA handoff, not in client JavaScript.

For Hex, use the [dashboard/App workflow](../omni-artifact-accelerator/references/hex-visual-run.md) and [experience mapping](../omni-app-designer/references/hex-experience-mapping.md). Bind only the requirements assigned to the selected surface, retaining repeated placements and exact input/filter scope. Share governed metrics across separate documents. Initial App queries and native bridge evidence must be inspected before the App engineer constructs the full body; do not invent a query SDK or hide notebook computation in browser code.
