# Data-first product workflow

For bounded context and opt-in review continuity, use [incremental work](incremental-work.md).
Legacy review rules below remain the default for existing engagements. The explicit
`incremental-review-v1` policy adds current-candidate coverage with preserved original
source-review evidence; it never converts unobserved or source-only results into
rendered/native acceptance. A role assignment is not a mandatory agent launch.


Use this sequence at the orchestrator and specialist entrypoints. Start with the
[saved or explicit work intent](work-intent.md). A faithful migration uses the existing
product as its design reference. A new product or requested redesign needs three
viable concepts. Each route resolves its design before implementation. A focused
repair resumes its existing decisions and reopens affected stages.

```mermaid
flowchart TD
    U[Identify migration, improvement or new development] --> A{A. Data exists and user access verified?}
    A -->|No or unknown| H[Resolve source or access gap; hold dependent work]
    H --> A
    A -->|Yes, for the recorded scope| B[B. Profile data, qualify queries and derive insights]
    B --> C[C. Build traceable, refresh-safe analytical narrative]
    C --> D[D. Product owner gathers artifact requirements]
    D -->|Preserve source| M[E. Review one source specification]
    M -->|User confirms the specification| P
    D -->|Net-new or redesign| E[E. Present three distinct, feasible product options]
    E --> S{User selects an option}
    S -->|Selection pending| W[Retain options; wait for selection]
    W --> S
    S -->|Selected| P[Resolve detailed design and implementation handoff]
    P --> F[F. Build a cohesive candidate]
    F --> R[Security + UI/UX + product owner + independent QA review]
    R -->|Revision needed| F
    R -->|Missing observation only| O[Keep the candidate and request the missing evidence]
    O -->|Observation supplied| R
    R -->|Ready| V[Verify delivery support and separate authorization for each output]
```

## A. Establish data existence and user access

If a handoff includes a DMA-owned Topic, follow its recorded scope and destination. For a standalone App or dashboard, ask whether the existing relations and business definitions are ready for Omni modeling. Inspect suitable Topics first. When the user selects Omni-only development, use the [standalone modeling workflow](standalone-modeling.md) to reuse a Topic, translate source semantics or prepare a missing Topic on a development branch. An inaccessible Topic stays an access question. Check the intended viewer before passing Stage A.

**Owner:** orchestrator with BI/access verification support. Recover the user's
decision, intended audience, requested source and target tenant. Ask only the
minimum needed to identify this scope; preserve volunteered design preferences
without starting the artifact interview.

Verify actual models, topics, fields and relevant records through permitted
read-only calls. Record the tenant, connection, source identities, observed query,
principal, intended user/audience, scope and observation time. A visible model name
does not prove query access; a successful administrator/service-account query does
not prove the user's access or the eventual audience's effective access. A valid
empty result is different from missing data, denied access and an unavailable tool.

For net-new work, record which source is current, who or what confirms it and
when that was verified. Preserve conflicting or retired candidates as caveats.
Ask for one owner decision only if the conflict affects the requested outcome.
Keep access holds distinct from missing model definitions.

**Exit:** source existence and the intended user's access are supported for the
recorded scope. Unknown or denied access holds dependent data analysis and product
design. Identify the exact missing evidence or access owner; never widen access,
silently switch sources or treat a local assertion as verification. A genuine
model gap can use the existing DMA handoff. Previously verified evidence may be
reused when its source and access context remain current.

## B. Understand the data before choosing the product

**Owners:** data analyst and BI engineer, coordinated by the accelerator. Profile
relevant available sources beyond the first convenient query: grain, relationships,
populations, history, coverage, units, missingness and meaningful comparison/detail.
Resolve metric definitions and build governed queries; inspect results and verify
important totals independently. Retain query identities/definitions, source scope,
filters, period, denominators and observed results in the private engagement.

For a new build, share a short readiness summary once the relevant checks
finish. Name the supported measures, grain, units, period, comparison basis,
freshness and any caveat that changes the decision. Check for ambiguous entity
matches, uncertain conversions and stale or incomplete observations where
relevant. Hold unsupported claims. Ask only the first consequential unanswered
question. Reuse verified analysis across outputs with the same scope.

For query-backed Apps, retain known source-update cadence and available query-cache
controls as evidence for D; unknowns stay explicit. Do not choose polling, bypass
or a display-age cutoff while profiling the data.

Identify supported comparison, time, location, entity identity, geometry and movement
evidence in the existing source inventory/query contracts. Record missing coordinates,
dimensions or ordered observations explicitly. These are opportunities and limits
for discovery, not a chosen layout, invented distribution or implied 3D capability.

**Exit:** a source-capability inventory, reusable query/metric contracts, supported
findings and a question map: what can be answered, what needs qualification, and
what the data cannot answer. Distinguish observations, inference and hypotheses.
No interesting finding is also a valid result; do not fabricate anomalies to earn
a visual treatment. Complete this analytical handoff before proposing layouts.

## C. Establish a reusable analytical narrative

**Owner:** data storyteller; analyst verifies meaning. Start with the decision and
verified analysis, before a screen/tile specification exists. Explain what users
can learn, which evidence supports it, what they can inspect next and what action
the evidence can inform. Do not equate narrative with decorative theme copy.

Use the existing claim ledger and versioned engagement evidence. Each consequential
claim or question links to its metric/query, source, grain, population, filters,
period/baseline and calculation. Specify when the claim is valid, reverses, becomes
inconclusive or must be withheld. Record refresh source/cadence, freshness rules,
late/partial/empty/denied states and the monitoring owner when known; keep unknowns
explicit. Snapshot evidence proves the current observation, while reusable rules
recompute or suppress claims as new data arrives. A refresh intention is not a
configured refresh job or working live connection.

Explain useful reading and investigation paths from that evidence: where comparison,
spatial context, movement or imagery could help understanding and where it would
mislead. Distinguish measured evidence from illustrative context without selecting
the product or its visual treatment.

**Exit:** a traceable narrative and question hierarchy with dynamic claim rules,
supported drill paths and monitoring needs. Have the analyst check it before the
artifact interview. Changes in definitions or data context reopen affected claims.

## D. Interview for the artifact using the analytical findings

For a dashboard-only preservation request, the product owner and parity owner recover the source layout, chart types, filters, drills, audience and access states from the captured artifact. Ask about missing source evidence, authorized adaptations or an ambiguous target behavior. Carry those answers into the single source specification at E. The creative interview below applies to new experience decisions.

**Owner:** product owner, with designer and branding consultation. Explain the
supported insights and questions, then ask a concise batch about audience tasks,
desired product/surface, experience ambition, first/repeat use, devices, branding,
interaction and delivery constraints. Recover existing answers instead of asking
again. When branding is wanted, obtain the company website and approved logo/asset
source or reuse existing authorization.

For query-backed Apps, ask the [caching and refresh question](../../omni-product-owner/references/data-refresh-policy.md)
in the same batch unless a current answer exists. Resolve whether the user wants
any custom policy at all, then only relevant cache/interval/expiry follow-ups.
Stage C supplies source-update evidence and business freshness constraints; it
does not silently choose an App timeout or forced cache bypass. Retain the answer
as an existing required interaction requirement through E design and F review.
An actual “no custom policy” answer resolves the question; silence does not.
Periodic refresh, cache bypass and display expiry are separate choices.

Use [guided visual discovery](../../omni-product-owner/references/visual-experience-discovery.md)
for the two layers: how people should explore the supported data, then a conditional
comparison/trend styling question. Reuse attributable answers and explicit delegation;
family recommendations alone do not delegate styling. Missing material treatment
holds affected new concepts; no-comparison scope retains a reasoned not-applicable
disposition. Keep this in current requirements and the versioned D evidence, not a
second preference ledger.

**Exit:** an evidence-informed product brief retaining the user's own requirements,
the analytical narrative and unresolved material choices. Agent proposals remain
proposals. The product owner returns the brief to the orchestrator; the user does
not have to coordinate individual specialists or prescribe CSS.

## E. Offer three products, select one, then resolve its design

For a faithful migration follow the [single source design and confirmation](work-intent.md). The concept procedure below applies to new products and explicit redesign.

**Owners:** app/dashboard designer, product owner, branding and relevant specialists.
Curate **exactly three materially different, feasible product options** using the
same core analytical narrative and truthful evidence. Differentiate the experience
structure, investigation path, focal visualization or interaction model, not just
colors or names. Each must honor the requested ambition; do not make two weak
options to steer the user toward a predetermined choice. Do not prescribe the same
three archetypes for every engagement. Current required visual preferences apply
to every option; when comparisons are in scope, show a representative comparison
treatment in each. Style choices are not a fixed “2D / dimensional / 3D” trio and
do not constitute the product selection.

Carry the recorded App cache/refresh decision into every concept. After selection,
resolve its UI states, refresh controls, hidden/return behavior and recovery in the
same design and query handoff. A visual concept choice does not reset that policy.

Before drawing, run `concept-preflight --project PROJECT --request INPUT.json`
with `{}` to obtain the approved analysis, expectations, narrative and brief
references from A–D. Give the designer one short shared fact sheet from those
records with representative values, units, cohort, period/cutoff, permitted
assets, target size, and the first and repeat task. Mark illustrative values.

Before dispatching the independent creative reviewer, run the same command
with the ordinary three `options` rows (`id`, `thesis`, `evidence`). For
quantitative callouts include `claims` rows with `option_id`, a representative
`label`, `evidence_role` (expectations, insights, profile or queries) and an
exact short `excerpt` from that Stage B record. This checks the label and citation.
The analyst verifies units, denominator, interpretation and rounding. The designer
checks type, clipping, overlap, touch targets and the return path at the target
size on permitted renders. Supply their actual observations to the creative
reviewer. Record any unavailable render as unobserved. For revisions return the
affected visuals, underlying evidence and open findings. Ordinary Stage E still
validates the complete set and requires an independent comparison and real choice.
Connected hosts use `execution_lifecycle/concept_preflight` for this same check.

For each option present:

- The intended user outcome and supported questions/insights.
- A concrete task or analytical reading path appropriate to the requested surface,
  with detail/return when useful, and a distinctive design idea. Identify which
  data relationships the visuals express; a native monitoring view need not invent
  App navigation.
- A comparable concept sketch/storyboard and representative content. Use permitted
  visual previews when available; source-only proposals are not rendered evidence.
- Relevant interactions, media/spatial possibilities, monitoring/export behavior,
  accessibility, feasibility, dependencies and maintenance tradeoffs.

Recommend an option with reasons, then **wait for the user's actual selection**.
A general request to build an app, an agent's `selected` field, silence or passing
checks cannot substitute for that selection. Reuse a selection already made for
the current options; a later explicit user instruction can change this process.
Preselection work is bounded concept/feasibility work, not a full product build.

After selection, resolve the complete design: app/dashboard architecture; background
and wallpaper; typography and imagery; buttons and controls; columns/splits, scroll
and page transitions; tabs/navigation; embedded artifacts; 3D models or custom
visuals/charts; exports; responsive behavior; UX, accessibility and motion states.
For each relevant visual, resolve task, fields/grain, scales/units, narrative claim,
surface, geometry/materials, controls/camera when applicable, state/recovery,
responsiveness, exports and exact-value fallback. Use [dimensional craft](../../omni-design-systems/references/dimensional-visualization-craft.md)
when that treatment is selected. Record
unselected/not-applicable treatments with rationale rather than installing every
feature. Preserve the selected ambition without inventing data or loading unapproved
dependencies. Review security and native feasibility before implementation depends
on a capability. Source/asset/permission limits remain binding.

**Exit:** an attributable user selection plus a resolved design and bounded build
handoff, including query/narrative/asset dependencies and observable acceptance
criteria. The selected design intent remains canonical; its North Star is derived.

## F. Implement cohesively and review every iteration

**Owner:** app/BI engineer; orchestrator integrates consultant feedback. Aim for one
coherent first implementation from the resolved handoff, rather than discovering
the product while coding. Bounded technical qualification or a representative
integration slice may reduce risk; neither replaces the selected experience nor
allows the delivered product to shrink to an elementary demo.

For query-backed Apps, engineering and QA use the same selected refresh-policy
requirement and query contract. Verify only chosen automatic triggers and expiry,
plus error/access and scope-change protections. No custom policy adds neither
polling nor an age cutoff; periodic refresh alone does not imply either bypass or
expiry. Return material policy changes through the affected D/E records.

For **every candidate iteration**, obtain and consolidate four review perspectives:

| Consultant | Review responsibility |
| --- | --- |
| Security | Data/access boundaries, secrets, untrusted content, asset/dependency/resource policy, embeds, exports and external actions |
| UI/UX | Selected concept, art direction, visual/interaction craft, responsive behavior, accessibility and continuity across destinations |
| Product owner | Original user outcome, selected option, narrative coverage and any lost ambition or requirements |
| Independent QA | Query/metric correctness, dynamic claims, controls, state/recovery behavior, source parity where relevant and observed runtime evidence |

Use actual named consulting workers and explicit assignments. Reviews can share a
qualified independent worker or run sequentially under host limits; a list of role
names is not execution, and an implementer cannot supply independent review of its
own candidate. Record each perspective's findings separately against the exact
candidate. Use current execution roles and scoped review evidence; do not invent
new helper schema keys or claim a security certification from a bounded review.

For a new build, a missing observation alone holds the affected check on the
same frozen candidate. Request that evidence once. If the observer is unavailable,
name the specific handoff and wait. Continue with the verified next action in
[net-new delivery](net-new-delivery.md). A review request to change the product
remains blocking even when another observation is missing.

Repair findings and review each revised candidate. Reassess affected behavior while
retaining valid prior evidence; do not rerun unrelated tests. CLI-only constraints
leave rendered/native observations unverified and do not justify generic design.
If fixes change the chosen concept or analytical meaning, return to the affected
earlier stage instead of silently substituting a new product. One-shot is a quality
target, not permission to skip feedback, fabricate passes or promise no iteration.

## Record continuity and limits honestly

Keep A–C evidence, option proposals and attributable selection in the existing
private engagement, outside the repository. Use source inventory, query contracts,
claim ledger, product notes and selected intent dependencies rather than a second
requirements ledger. Maintain the chain:

`access/source → query/analysis → narrative/claim → user requirement → option/selection → design → code → review`

Advance only when the stage's evidence is sufficient; continue unrelated work when
one branch is blocked. Use the [executable stage gates](stage-gates.md) before
dispatch, authoring and candidate review, alongside startup/ownership and delivery
checks. Supported entrypoints reject missing or stale predecessors. Explicit chat
workflow configuration records the actual user response against the exact options;
strict host verification remains available without automatic fallback. Chat choice
evidence is agent-attested and cannot authorize privileged operations. Local files cannot authenticate effective
access or certify design quality. Raw shell/file writes outside the package require
host enforcement; they are not constrained by a Python helper.

Omni CLI/MCP/API transports and executes supported operations. It is not an implicit
handoff to Omni AI/Blobby. Record whether any AI authoring endpoint was actually
used. Publication requires the existing authorization and readback workflow; a
concept choice does not authorize new sharing, package installation or deployment.
