# Start Omni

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

For a new artifact engagement, clarify migration, improvement or new work only if still unresolved after the shared guide. For migration, confirm **preserve** or **redesign**. A 1:1 request selects preserve. Carry the route through the [migration and net-new workflow](skills/omni-artifact-accelerator/references/work-intent.md). For migrations, keep the selected coordinator and destination on resume. Follow [migration routing](skills/omni-artifact-accelerator/references/migration-routing.md) before initialization. An available connector never selects the BI Importer. Use it only on explicit request with separate operation approval. Use the selected source guide after identifying the source and scope. For migrations and new builds, base any format recommendation on how people will use the result. Wait for the user to choose. Resume saved work and focused repairs from their existing decisions.

When a one-for-one migration targets Omni dashboards, replace stale checklist items with those dashboard IDs, their source states and one target apiece. Use [source mapping and draft destinations](skills/omni-artifact-accelerator/references/work-intent.md#one-for-one-dashboards).

For native Windows Python, follow the [Windows preview setup](docs/windows-setup.md) before creating or resuming a project. Report the specific blocked operation and preserve the project if setup cannot proceed.

Before the first native artifact operation, follow [Omni connection setup](skills/omni-artifact-accelerator/references/omni-cli-setup.md). Verify the chosen method supports the exact operation before requesting access.

For a request to create, redesign or migrate an Omni App, dashboard or report, first read
[the orchestrator](skills/omni-artifact-accelerator/SKILL.md) and follow its
[execution entry procedure](skills/omni-artifact-accelerator/references/execution-workflow.md).
Repository maintenance, a focused repair and review-only requests retain their own scope.

For an artifact build, validate the artifact in its existing engagement. The complete
repository regression suite (`scripts/validate_source.py`) belongs to package
maintenance and release. Keep it off the build task list, including background
tasks and clean-checkout retries. Use `analyst_project.py stage-status --project PROJECT`
to update the checklist after a handoff or background task. If E is current, present the source specification for a preservation run or the reviewed three concepts for a new or redesigned artifact. If the journal confirms the decision,
resume the indicated design or candidate work. At F keep the four candidate reviews
and the actual query, interaction, access, and rendering checks for the artifact.

Build the host task list from the current journal's `host_checkpoint`. On resume or
worker completion, replace stale entries using its tail, selected option, iteration,
pending review scopes and human decision. When `resume_request` is present, submit
that exact request to `stage-record`, then continue from the returned checkpoint.
Keep a running preview separate from validation jobs. A healthy preview may remain
open while the user chooses a direction. For explicitly requested package tests,
use a separate checkout at the requested revision and write results outside both
checkouts. Keep the engagement bound to its original helper path and package bytes.

For repository-only work, use [explicit engagement entry](skills/omni-artifact-accelerator/references/engagement-entry.md)
and read the generated reference to the exact checkout and existing sibling
engagement. An entry is not installation, host configuration or qualified authority.

Record actual source identity and ownership before the first new artifact stage.
Use the current trusted package's host-entry preflight to compare the loaded path
with the requested release and inventory raw CLI/API/MCP/shell write routes. An
older installed entry cannot certify itself as latest. Reuse the receipt and
report advisory limits; never activate an update automatically.
Use the execution procedure's `run-start`, incremental `run-guidance` and
stage-aware `phase-check` requests. Honor `current_checkout`, `pinned_revision` or
`latest_main` explicitly; an existing directory is not evidence of latest main.
The bounded `source-check` reads the configured HTTPS origin without fetching,
installing or activating code. A mismatch is a source gap, not an automatic update.

Use the [executable A–F gates](skills/omni-artifact-accelerator/references/stage-gates.md).
For a faithful dashboard migration, confirm the source specification and resolve its tile, query and control mappings. For net-new or redesign, obtain the actual choice among three concepts and resolve that design. Check the stage before specialist dispatch and use guarded
build/freeze plus candidate-bound consulting reviews. Do not route around a blocked
gate through raw writes, changed project mode or local approval flags. For ordinary
chat, use the explicit conversation-evidence policy and record the actual reply
against the reviewed source specification or exact concept set. Strict host verification remains available without
automatic fallback. Conversation evidence never grants native write authority.

For net-new and redesign, present three concrete visual concepts at equal accepted ambition, retaining the
same analytical scope. Label source-only specimens as unrendered; do not substitute
three prose pitches. Preserve quality intent through the selected design and four
candidate reviews. Responsibilities may share workers when independence permits;
no library, dimensional treatment or extra team is mandatory.

New non-report `init` engagements require a sourced or scoped-delegation D promise
under [experience continuity](skills/omni-artifact-accelerator/references/experience-continuity.md).
Creative mode proposals resolve through the existing concept choice, without a
second interview. Dashboard/monitoring work remains valid by task. The first
journey is an early checkpoint; final PO/UI/UX fit coverage retains all promised
outcomes and consequential destinations, including gaps outside a bounded slice.

Report authorized candidate preview, verified selected scope and publication
separately. Preview may enable later native observation; a successful write or
readback cannot close unrun visual, access or human cases. Retain open findings.

For new Apps, follow [candidate release](skills/omni-artifact-accelerator/references/app-release.md).
Carry first-view/action/result concepts and actual hybrid amendments into the
selected design. Annotate each visible live/snapshot/scenario consumer and retain
its independently checked expectation. Host HTML guidance must use this selected
target and journey while preserving its sandbox/security rules; a local report
example does not prescribe the native App's composition or data source.
Use guarded native preparation and exact whole-draft publication. A raw upload is
outside the managed path and cannot be reported as accelerator-qualified release.

Preserve [project boundaries](AGENTS.md). A repository URL or this file does not
configure MCP, launch specialists, authorize dependencies or enforce other tools.
Identify the actual host and consumed files. Use existing approved tools; do not
install or activate the package to make a test pass. When this file is unavailable
in a connected chat, use the explicit entry instructions in the README.
