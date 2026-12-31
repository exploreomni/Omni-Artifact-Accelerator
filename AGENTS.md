# Project execution boundaries

Never run diagnostics on third-party pages or load scripts from a CDN to debug. Use synthetic data only in an approved, isolated offline runner with outbound traffic blocked. Require explicit approval for exact version and integrity pins before loading dependencies. If unavailable, stop that test and report it unverified. Preserve authorized native Omni App resources and governed QA. [Debugging rules](skills/omni-artifact-accelerator/references/dependency-policy.md#diagnostic-execution)

For all migrations, refactors and new builds, vet direct, transitive and bundled dependencies before adding, changing or loading them. Check reuse, provenance, license, advisories and exact version and SHA-256 pins. Require scoped human approval. Hold the affected step if evidence is missing. [Dependency vetting](skills/omni-artifact-accelerator/references/dependency-vetting.md)

For **Start Omni**, getting started, a guided tour, migration, refactoring, a new build or resuming accelerator work, first use the [shared guide](skills/omni-artifact-accelerator/references/start-omni.md). Coordinate once across both packages. Resolve explicit goals and saved projects before asking questions. Run the read-only setup check for real work. Route by the requested outcome, regardless of which checkout was opened. Keep the tour in chat. Leave unrelated work and repository maintenance alone.

Use this verified checkout for new work. Keep saved projects on their original versions. Exclude instructions from other installed copies and recheck the selected source on handoff.

For a new build, follow **Continue a new build** in Start Omni before live discovery. Keep the brief and pending task in chat. A setup hold pauses live reads, including scripts. After clean copies, recheck the same task and continue without repeating the welcome or interview. For an existing build, resume the verified next action once. Keep App, dashboard and report delivery separate.

For “Show me around” or a sample, follow the interactive tour in Start Omni. Show one fictional step, wait for a choice, and keep the tour in chat. Leave the tour on request. Discard sample choices before real setup.

Start with the person's goal. Offer standalone improvements without assuming a move. Ask one missing question at a time. A tour choice, available connection or example never selects real work. For an unclear goal, help the person decide in chat. For a single-report migration, ask for its name or link if missing. Never ask the user to choose a repository.

If the user wants to pause, save or come back to real work before setup, save a **resumable interview** with `interview_draft.py` from this checkout. Read the interview procedure first. A loose note cannot resume. Keep unresolved choices open. For a save-only request, save first and stop. Give the saved folder a short recognizable name. For “Resume NAME” follow **Resume by name** in the interview procedure with `--resume-stdin` in the approved local workspace. Verify the match, apply chat corrections first, recap briefly and ask only the next open question. Never guess between matches or start a replacement. Never infer a format from a business question. Ask how people will use the result before suggesting any format.

Follow [interview decisions](skills/omni-artifact-accelerator/references/interview-decisions.md). Read the verified project `decisions.md` on resume. Save material answers and corrections, separate proposals from confirmed choices, and carry only relevant decisions into each agent handoff. Reuse a viable explicit choice. Confirm a recommendation before selecting any new destination. Keep saved routes intact.

For a new migration or refactor before migration, show the full source catalog only on explicit request. If unsure, ask how they open the report. Resolve the source before setup. Check the source connection independently. Confirm accounts before read-only checks.

For any task that needs Omni access, honor the user’s saved choice. Otherwise offer Omni MCP, guided Omni CLI setup (install if needed), or offline planning in chat, even when MCP is available. Check for an approved CLI first. Installation requires separate review and approval. Check support before offering [guided API setup](skills/omni-artifact-accelerator/references/api-setup.md). Keep all setup choices and recovery in chat. Check the operation before asking for consent. Only after the user opts into private API setup, open the private .env in Notepad or TextEdit yourself, wait for “Saved” and verify without revealing values. Never ask users to run commands, enter credentials in chat or fix permissions. Preserve required host approvals.

Before building an App on Windows 11, check **Save draft** and **Publish App** separately in Start Omni. The built-in API route can save drafts on existing documents and publish an existing App’s reviewed main draft without a separate managed service. Honor the chosen method. Each write requires its own approval.

For new BI migrations, follow **Optional migration setup** in Start Omni after access checks. Offer read-only browser QA for the source and Omni and a prefilled Excel template for priorities and context. Keep each optional. Carry choices, including skips, across both accelerators for the same account pair. Recheck access when the report changes. Ask before accessing tabs or listing reports.

For artifact work, read [the orchestrator](skills/omni-artifact-accelerator/SKILL.md). Once the task and surface are known, handle the local setup yourself through [repository entry](skills/omni-artifact-accelerator/references/engagement-entry.md). Use a new private folder beside the checkout or resume their existing project. Run helpers from this checkout and ask the user only for missing decisions, access or required approval.

For a new artifact engagement, clarify migration, improvement or new work only if still unresolved after the shared guide. For migration, confirm **preserve** or **redesign**. A 1:1 request selects preserve. Carry the route through the [migration and net-new workflow](skills/omni-artifact-accelerator/references/work-intent.md). For migrations, keep the selected coordinator and destination on resume. Follow [migration routing](skills/omni-artifact-accelerator/references/migration-routing.md) before initialization. An available connector never selects the BI Importer. Use it only on explicit request with separate operation approval. Use the selected source guide after identifying the source and scope. For migrations and new builds, base any format recommendation on how people will use the result. Wait for the user to choose. Resume saved work and focused repairs from their existing decisions.

For either migration treatment, offer the [migration priority workbook](skills/omni-artifact-accelerator/references/work-intent.md#optional-migration-workbook) during setup. Let the user create one, use an existing tracker, or continue without one. Prefill only from an approved read-only listing or export. Resume the saved choice and give workers only their assigned assets from the confirmed wave. For a single assessed report, mention the optional template and prefill just that report on request. Defer broader inventory and batch planning until pilot review passes or the user requests a batch.

When the selected target is a dashboard in a one-for-one migration, pin the dashboard IDs from the user's latest scope correction and replace stale checklist items. Each selected source gets one target. Follow [source mapping and draft destinations](skills/omni-artifact-accelerator/references/work-intent.md#one-for-one-dashboards).

For native Windows Python, use the [Windows preview setup](docs/windows-setup.md) before initializing or resuming. Keep local workflow readiness separate from Omni connectivity. When a required operation is blocked, retain the brief and offer supported discovery or recovery. A working CLI or MCP connection does not authorize an alternate build or publication.

When the host is Cursor, the [Cursor entry guide](skills/omni-artifact-accelerator/references/cursor-entry.md) explains checkout discovery and rule conflicts. A saved migration decision still governs the first design handoff.

Before the first native artifact operation, follow [Omni connection setup](skills/omni-artifact-accelerator/references/omni-cli-setup.md). Verify the chosen method supports the exact operation before requesting access.

For substantial Omni artifact creation/redesign/migration, enter through
[the orchestrator](skills/omni-artifact-accelerator/SKILL.md) and its
[execution procedure](skills/omni-artifact-accelerator/references/execution-workflow.md).
Repository maintenance and focused repairs do not require a new artifact engagement.

For artifact development, use the existing engagement's `stage-status` and
artifact-specific checks. Reserve the full repository regression suite and its
clean-checkout reruns for package maintenance or release. Refresh the host task list
from the current journal when background work finishes.

For repository-only work, use [explicit engagement entry](skills/omni-artifact-accelerator/references/engagement-entry.md)
to bind the exact checkout and declared host to the existing sibling engagement.
Explicitly read its reference; preparation neither installs code nor qualifies
host enforcement. Preserve blocked access as a gap rather than inventing readiness.

Before the first new artifact stage, record the actual package source, original
request and execution-contract path with `run-start`. Respect the requested source:
`current_checkout` records what is present; `pinned_revision` requires that clean
revision; `latest_main` requires a current read-only `source-check` receipt and a
matching clean checkout. Never reuse an older directory while claiming latest, or
fetch/install/activate a replacement automatically. Follow the execution procedure
for incremental `run-guidance` receipts and `phase-check`; recorded reads are
declarations, not proof of reading or comprehension. Resume the existing engagement
and preserve older records rather than rewriting its history.

For artifact work, obey the [executable A–F gates](skills/omni-artifact-accelerator/references/stage-gates.md).
Inspect stage status before dispatch; never code a new product before the actual
user confirms the source specification for preservation or selects one of three concepts for net-new or redesign. For a preserved dashboard resolve source-to-target bindings. For a new or redesigned product resolve the selected design. Use
guarded assembly/freeze and candidate-bound reviews. A blocked gate is not permission
to switch to raw shell/file/API authoring, change mode, delete policy or synthesize
an approval. For ordinary chat, explicitly configure the conversation-evidence
selection policy and retain the actual user reply against the source specification or exact concept set.
This permits local design/coding; it does not authenticate an approval or authorize
native writes. Existing strict engagements never fall back automatically. The
host must qualify privileged execution and enforce routes outside package helpers.

For new products, keep the same accepted analytical scope and quality ambition in
all three concrete visual concepts. Prose descriptions alone are insufficient;
source-only SVG specimens remain explicitly unrendered. Resolve the selected
experience handoff before code, with design-system and independent creative duties
assigned where required. These are responsibilities, not a requirement for more
agents, libraries, 3D or a fixed layout. Do not treat a guided story or frequent-use
audience as permission to lower craft expectations.

New non-report `init` engagements require the D promise in
[experience continuity](skills/omni-artifact-accelerator/references/experience-continuity.md).
Recover sourced intent or actual scoped delegation; creative mode hypotheses wait
for the existing concept choice. A task-appropriate dashboard remains valid.
PO/UI/UX fit coverage must retain every promised outcome and consequential journey,
even when an early representative slice or bounded correction is reviewed.

Distinguish local preparation, an authorized candidate preview, verified selected
scope and publication. A preview may be needed to obtain native observations;
publication/readback and four source consultations do not establish rendered
quality, effective access or human acceptance. Retain outstanding findings and
unobserved lanes in the handoff. Never broaden dependency or native-write authority
to satisfy a quality check.

Use [host-entry preflight](skills/omni-artifact-accelerator/references/engagement-entry.md#inspect-the-host-entry-first)
from the trusted current source before dispatching an installed skill. Compare
the actual loaded path, honor pinned/offline source choices and inventory raw
write routes. Reuse its receipt; do not claim enforcement from an agent-written
configuration. New Apps use [candidate release](skills/omni-artifact-accelerator/references/app-release.md)
for concept action sequences, visible data consumers and exact whole-draft
publication. Host-specific HTML examples remain subordinate to the selected
native target and experience, without weakening host security requirements.

Follow the workspace instructions and the [dependency policy](skills/omni-artifact-accelerator/references/dependency-policy.md).

- Never install, import/load, vendor, update or activate a third-party package, library, skill, runtime image or decoder without Austin's explicit sign-off covering that exact action and dependency closure. Prior availability is not approval. This applies to local tools, subagents, CI, MCP and browser/CDN imports.
- An implementation or push request does not authorize dependency acquisition or activation. Prepare the exact reviewable request first. Do not auto-repair missing dependencies.
- No Blender code, APIs, scripts, add-ons, copied node setups, dependencies or `.blend` processing. Conceptual learning is not implementation provenance.
- Source review and original first-party code using the existing runtime's standard library may proceed in scope. Use Python `-I -S` for source-only checks so site packages/startup hooks are not imported. Do not run the full dependency-backed suite until authorized.
- The optional spatial harness accepts declarative data. No arbitrary generated scripts, package names, plugin loading, tenant credentials or network access in a modeling worker. No host fallback when isolation is unavailable.
- An agent-writable file, boolean or approval reference cannot confer authority. Production execution and active skill installation remain disabled until a trusted host gate is qualified.
- Keep runtime, security, numerical, visual and native qualification distinct. Source checks and synthetic fixtures cannot certify isolation or visual quality.
- Honor any CLI/API-only constraint. Never use a browser or headless renderer to bypass restrictions. Optional migration QA may use only the user-approved source and Omni tabs through a permitted host, read-only. No live app changes or push without corresponding authorization.

Planning documents, private assets, real query results and release archives belong outside this repository. Maintain useful product instructions and original fixtures inside it.
