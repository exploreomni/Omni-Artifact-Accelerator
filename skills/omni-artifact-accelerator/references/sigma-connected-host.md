# Connected Sigma source host

Keep setup and decisions in chat. The agent handles tools, private project files
and host configuration. Only the user fills any required private `.env` values.
The specialist and local tools prepare work without installing or importing the
Sigma runtime. Actual source operations require a separately reviewed runtime and
a host that keeps secrets out of agent context and generated artifacts. The source
extension is versioned separately from SigmaMigrationAgent's base version. See
[compatibility registry](sigma-compatibility.json); a recognized contract is not a
released binary or an activation approval.

## 1. Recover intake and generate requests

Use one existing private analyst engagement. Save an `oaa-sigma-intake.v1` JSON:

```json
{
  "schema_version": "oaa-sigma-intake.v1",
  "source": {},
  "scope": {"workbook_ids": [], "data_model_ids": []},
  "route": null,
  "route_reference": null,
  "target": {},
  "include_contents_beta": false,
  "evidence_mode": "live_tenant",
  "max_requests": 100
}
```

Run `sigma_plan_source` with `spec` and a new `output` path. It returns a pinned plan
whose questions identify only missing fields. Source requires `api_base_url`,
`approved_api_host`, `expected_organization_id`, `expected_user_id`, `principal_ref`
and `authorization_ref`. References start with `principal-ref://` and
`human-authorization-ref://`; they cite real retained evidence, not self-approval.
Never include a credential. Target records `origin`, `surface` and
`destination_reference`. `existing_run` preserves the earlier source run reference.

With source identity supplied, the plan contains check/inventory requests. Selected
workbook IDs enable snapshot. Optional `capture_requests` are exact inspected
v1/v2 visual requests; no tag, page, element, model or persona is guessed. Use
`sigma_materialize_requests` with `plan` and a new `directory` to write pinned
requests and return operation entries. Changing intake needs a new plan and a
fresh request directory.

## 2. Review the exact source runtime

Prepare the dependency review before loading an unapproved runtime. The separately
reviewed Sigma source extension exposes `sigma-migrate capabilities` and
`sigma-migrate source-operation`. Its capability manifest names supported request
and result schemas, version, limits, original implementation file hashes and
unqualified lanes. The source CLI capability path is dependency-free, but this
does not waive approval for a newly acquired runtime or its other operations.

Use `sigma_check_capabilities` on the saved manifest. Unknown extension versions
require review, not a guessed producer SHA or automatic update. Maintain the
exact executable SHA, native Python interpreter SHA when a script is used,
source-package root and complete reviewed source/dependency file closure. A script
cannot resolve an interpreter through PATH or a shebang. Symlinked, changed or
group/world-writable files reject. No import smoke test runs during a static check.

Save `oaa-sigma-host.v1` with these fields in the engagement:

| Field | Contract |
| --- | --- |
| `runtime.executable` | Absolute canonical `path`, actual `sha256` |
| `runtime.interpreter` | Same pin shape for the native interpreter, if needed |
| `runtime.interpreter_kind` | `python` when the interpreter is supplied; launched with `-I` |
| `runtime.source_root` | Absolute reviewed `omni_migrator` package directory |
| `runtime.closure` | Nonempty list of absolute file pins, including every capability `implementation_files` entry and reviewed dependency closure |
| `capabilities` | Engagement-relative file pin for the reviewed capability manifest |
| `operations` | Entries returned by `sigma_materialize_requests`: `id`, request pin, unique private `directory` |
| `max_invocations` | Integer 1–200 |
| `max_total_requests` | Integer 1–10,000; conservative reservations survive failures/restarts |
| `timeout_seconds` | Integer 1–300 for each bounded child process |

Hashes detect drift; they do not authenticate approval, prove closure completeness
against malicious same-account code or isolate an untrusted child process. The trusted
host owns those boundaries. Local stdio is not a remote multi-tenant service.

## 3. Activate only the selected source operations

After runtime approval, reuse existing credentials or offer [guided API setup](api-setup.md).
For a new local profile, open the private `.env` for the user to fill
`SIGMA_CLIENT_ID` and `SIGMA_CLIENT_SECRET`. The host selects the matching
profile nickname, project and pinned operations manifest at startup. Check once
after a correction and preserve the existing operation journal and grants.

The host must enable source reads separately from render/result capture, which
can execute warehouse queries. Neither grants Omni writes or dependency approval.
Use the pinned operation contract for all captures.

`sigma_source_doctor` checks pins without executing the source runtime.
`sigma_source_operation` accepts only a configured operation ID and `resume`.
Before a credentialed child runs, the adapter checks credential-free capabilities
against the pinned manifest. Children receive a private HOME/config/temp directory,
bounded streaming output/deadline and Sigma credentials only. Omni tokens, ambient
Python paths and general shell commands are not forwarded. Requests and runtime
closure are rechecked before execution. Source transport enforces exact origin/TLS,
bounded requests/downloads and redirect rejection.

Every operation writes a `sigma-source-operation.v1` envelope. Capture receipts pin
the original visual envelope under its existing immutable journal. Unknown export
POST outcomes are reconciled/resumed; never retry by changing the output directory
or generating a new capture ID. A new scope or source version requires an explicit
new reviewed run. Save old artifacts and reservations.

## 4. Import, qualify and build

Use `sigma_translate` with the source envelope and producer profile
`sigma-source-operations@0.1.0`. This denotes contract compatibility, not a release
commit. Import the referenced visual envelope with its retained directory;
`sigma_check_capture` verifies actual images/results. `sigma_normalize_results`
requires explicit parser profile and original-byte/state binding. A passive
`sigma-source-evidence-bundle.v1` uses profile `oaa-sigma-evidence@1` for separately
retained REST, Beta contents, page/element renders, results and official MCP inputs.
Do not combine differing published/tagged/saved-view states as one capture.

Proceed through [A–F](stage-gates.md). An independent full source inventory controls
scope, including unsupported and non-query objects. Source discovery must not
prematurely choose a product, library, layout or cache policy.

### Proposal review in chat

If available, use `sigma_review_status` without arguments to check readiness
without showing a form. The review action also checks readiness automatically.

For a managed MCP session, the embedding can use
`omni_migrator.prepush.mcp_review.bind_mcp_review_host` with its signed-in
session, approved private form channel and assigned converter. Keep the
converter behind the qualified host. Only a client verified to show the full
proposal as inert text in a private user control is eligible. Never infer
eligibility from the presence of a connector.

| Status | What to do in chat |
| --- | --- |
| `ready_to_review` | Show the private form once when the user is ready. |
| `review_recorded` | Recover the original decision through the review action. Do not display a second form. |
| `sign_in_required` | Explain that the current session is signed out. Resume after sign-in with the same assigned account. |
| `assignment_required` | Keep the proposal pending for the assigned reviewer. |
| `private_form_unavailable`, `proposal_too_large` | Explain that the full proposal needs a supported private review session. Do not paste or abbreviate it. |
| `review_in_progress` | Return to the open form. After an interruption, check status again before another attempt. |
| `review_verification_required` | Keep the run and ask the host operator to reconcile its review record. |

**Accept proposal** records the decision only. **Reject proposal** and
**Request changes** keep package preparation blocked. Closing the control
defers the decision. Do not open it again until the user asks. Troubleshoot
review access in chat. Never ask for another API key, an approval file or a
terminal command to resolve it.

Use `sigma_review_proposal` with **no arguments** for a current converter proposal.
The host shows the proposal and the source, target, route and revision in an
authenticated chat control. The user can accept, reject, request changes or defer.
Only the host receives that decision. Never interpret ordinary chat, an uploaded
receipt or an agent-generated file as authenticated review.

If the tool is missing or returns `review_pending`, preserve the exact proposal
and run. Explain the gap in chat and continue independent work. Reconcile an
uncertain receipt with the host before another prompt. If the control is
unavailable, say “I saved your proposal. This session can’t verify the reviewer.
We can return to it in a supported session.” Only claim a save when verified.
Never invoke internal Session methods or ask the user to run commands. Source
access alone cannot enable proposal review.

On resume, the converter’s optional `resume_sigma_review(policy)` checks the
authenticated ledger first. For `review_already_recorded`, summarize
`review_status` once and honor rejection or requested changes. Never request a
second decision on the same revision or interpret a saved choice as a build
approval. If lookup is uncertain, leave the proposal pending.

A qualified host binds `omni_migrator.prepush.review_authority.bind_review_host`
to the existing signed-in session, approved converter pin, dedicated private
ledger and assigned run. Only the host supplies the identity and permissions. Windows hosts
can use a qualified broker to that service. The converter currently uses POSIX
session storage. Neither discovery of a converter checkout nor the existence of a
local Python interpreter qualifies the host. Do not import it into the accelerator.

**Host contract.** A qualified embedding injects `sigma_review_host` at startup
into `visual_mcp.main` or `Bridge`, with project-relative `requirements` and
`target_context` paths. Use the selected tool profile with `sigma_review_proposal`
allowed or the legacy tool profile. No command flag grants review authority.
The [shared adapter](../scripts/sigma_chat_review.py) performs three checks.

1. `qualify_sigma_review(policy)` verifies the selected engagement, reviewer,
   converter pin and explicit `sigma-chat-review.v1` support. Return the
   converter's current unrevoked proposal and revision bound to the exact policy,
   source, target and route. Only the two explicit converter routes apply.
2. `present_sigma_review(challenge, proposal)` displays the full proposal as
   inert data in the authorized session. Bind the actual user event to the
   displayed hash, reviewer, ten-minute challenge, one-use nonce and choice.
   Return an opaque host receipt reference with those bindings or defer.
3. After rechecking the converter and local inputs, `verify_and_consume_sigma_review(claim)`
   must independently authenticate the event and atomically enforce the current
   scope, reviewer, expiry, revocation and one-use receipt across restarts.
   The host retains the private audit record and returns proof bound to the
   full claim. See the [synthetic contract tests](../../../tests/test_sigma_chat_review.py)
   for field shapes. Host qualification remains external.

The result reports only review status and correlation hashes. No review builds
a package, changes a target, publishes or establishes migration acceptance.

### Prepare the private package

When the user wants a local package, reuse their saved choice. Say “I can
prepare a private copy for you to inspect. Nothing will be published.” After
a confirmed design and an accepted proposal, use `sigma_prepare_package` with
**no arguments**. The host must enable it at startup and authorize this local
operation. Never ask for a second Sigma decision, a key or a terminal command.

- `package_prepared` means the converter checked the saved files offline. The
  private package stays with the host. Return its identifier and keep the
  synthetic label when present. Repeating this action rechecks the same copy.
- `package_pending` means keep the current run. Explain an outstanding review,
  a host verification issue or validation findings. Resolve the specific issue
  before another attempt. A denial or request for changes is binding.
- A design checkpoint still applies. Resume it in the original engagement.
  Its receipt is separate from the Sigma decision.

### Verify the separate package

For a host-provided `sigma-prepush-package.v2`, use `sigma_check_package` and
the existing guarded handoff. Each checks the supplied directory and rechecks
the same manifest, identity, scope, decision and permission through the host.
A copy without the matching private run stays blocked. Never transfer an
unapproved package or include raw reviewer IDs, file contents or credentials
in a reply. Preparing the package grants no export or publication permission.

`sigma_check_package` reads every manifested file, rejects extra or changed
files, and checks source, target and proposal bindings. The v1 manifest's OS
review declaration remains supplied evidence. Never turn a chat receipt into
a v1 OS identity or waive these checks.

After actual E selection/design, `sigma_package_handoff` accepts a spec with
`schema_version: oaa-sigma-package-handoff.v1`, the exact `manifest` pin,
`requirements` path and `target_context` path. Requirements must retain the exact
package source JSON as their original; retain other captures as supplements.
The helper verifies route/source/target and returns original converter file pins.
It does not copy a native payload across incompatible APIs or generate a second
converter. The BI engineer inspects those outputs and current Omni schema, then
uses [native preparation](../../omni-bi-engineer/references/omni-build-export.md)
with semantic bindings, owned keys, before-state and candidate-bound reviews.
`reuse_existing` uses the verified standalone semantic baseline path rather than
manufacturing a Sigma semantic-build package.

Native named-draft modification, initial creation and App action behavior have
separate qualified routes. Initial creation may publish immediately: it is not a
fallback for an unavailable draft. Unknown write outcomes require readback and
reconciliation; publication and business acceptance remain separate.

## Host qualification and release

Source-only checks qualify local contracts, not live Sigma/Omni or a chat host.
Before a live pilot, verify one selected workbook and its effective principal,
source state, dependency loading authorization and exact Omni development target.
Test reconnect/resume, a changed source version, allowed/denied personas, numerical
completeness, visual behavior and target readback. Retain all unobserved lanes.

Local Codex/Claude Code/Cortex use requires a supported process/stdio integration;
availability is not inferred from a successful Python test. ChatGPT remote access
requires a separately qualified authenticated HTTPS host with tenant isolation,
secret handling and storage policy. This package provisions no service or tunnel.

Release the Sigma extension first, record its reviewed release revision/runtime
manifest, then update the accelerator compatibility registry and qualify that
pair. The compatibility registry records the published extension commit separately
from the earlier base commit. Source publication does not qualify a runtime or host.
Keep plans, live captures, credentials, runtime archives and rehearsal outputs
outside both repositories. A clean source release may retain explicit live gaps.
