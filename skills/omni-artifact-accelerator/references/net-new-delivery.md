# Resume a net-new artifact

Use this guide for a gated net-new App, dashboard or report after [Start Omni](start-omni.md). Keep existing projects on their original coordinator, policy and trusted package. Open only the section needed for the current action.

## Resume once

1. Verify the project and approved host capabilities. Use the same private project after a chat or host change. Recheck access and any pending attempt before dispatch. The managed section of `START_HERE.md` is a hint. Recompute current status from the project and its records.
2. Call `execution_status` with `{"view":"delivery"}`. For a later check, pass the last `state_digest` as `since`. To plan one action, add `action` and, for a specific output, `surface` (`app`, `dashboard` or `report`). The equivalent host command is `analyst_project.py delivery --project DIR [--since DIGEST] [--action ACTION [--surface SURFACE]]`. Keep the user in chat.
3. Use `next_action`, `owner` and the relevant verified references. State the one remaining decision or gap. On an unchanged hold, wait for new evidence or input instead of repeating a prompt. If the planned action reports `refresh_state`, read a fresh checkpoint before planning again. A changed input reopens its dependent checks. A denied action stays paused. No tool access means a scoped handoff.

These actions **plan only**. Use `execution_contract` for the next supported operation and follow the [host workflow](host-execution.md). Keep raw inputs, prompts, credentials, records and private evidence out of logs and shared context. Supply workers only their scoped request, restrictions and approved evidence references.

## Build and review

| Action | What to do |
| --- | --- |
| `build` | Reuse the [qualified data and selected design](data-first-product-workflow.md). Keep production bindings stable. Do not replay unchanged decisions. |
| `freeze` | For guided net-new `execution_lifecycle/freeze` omit `id` for automatic iteration handling. Keep separate immutable history. For active App content the trusted host supplies an approved static `check_app_source` check on the bound files. Missing, invalid or unreviewed checks hold freeze. Never switch to a manual ID to evade a hold. Follow [dependency and diagnostic controls](dependency-policy.md#diagnostic-execution). |
| `review-brief` | Use `execution_review/requests` for the remaining scopes. Confirm dependent views and controls. Distinguish the candidate hash from the iteration and individual file hashes. |
| `record` | Check the proposed return with `execution_review/preflight`. Record valid evidence through `execution_lifecycle/stage` under the [stage rules](stage-gates.md). Keep separate security, UI/UX, product owner and independent QA findings. Use `resolved`, `changes_requested` or `unobserved`. A missing observation alone needs evidence on this candidate. Actual changes require a revised candidate. |

For [incremental review](incremental-work.md), presentation-only analysis in observe mode never waives a check. A single file can affect queries, navigation, settings or access. Run independent checks concurrently only on the same frozen inputs. Keep approvals and writes separate.

## Deliver each output separately

- `stage` — Check draft identity, owner and current target. Stop on conflict. Only use a supported [native operation](native-authoring.md) with exact authorization. Verify the result and unchanged live state for a draft.
- `publish` — Recheck the complete current draft, audience, candidate and separate publication approval. Preserve an intent before sending once.
- `verify` — Reconcile an interrupted attempt first. Never replay an uncertain write. Verify App interactions, dashboard controls and requested exports against the destination. Follow [Reports Beta preparation](report-workflow.md) for report pages, totals, parameters and export checks. Flag unsupported delivery. Never substitute a dashboard write or schedule distribution implicitly.
- `rollback` — Compare prior frozen files and settings to the actual prior live version. Restore only through a new reviewed and separately authorized change.

## Omni behavior reference

Contract review dated December 30, 2026. Revalidate against the current endpoint and host before acting.

| Trigger | Documented behavior and safe response |
| --- | --- |
| Private test copy | [Creating a document](https://docs.omni.co/api/documents-v2/create-document) publishes it. Require explicit approval even for a private destination. [Deletion](https://docs.omni.co/api/documents/delete-document) requires its own authorization. Never assume identifiers can be reused or deletion reversed. |
| Existing draft | [Creating a main draft](https://docs.omni.co/api/documents/create-draft-and-patch-document) can return `409`. [Patch the verified draft](https://docs.omni.co/api/documents/patch-draft) only when authorized. Preserve unchanged keys and provide complete changed presentations. [Publishing](https://docs.omni.co/api/documents/publish-draft) consumes the current main draft. Branch work is separate. |
| Branch discrepancy | [Model YAML](https://docs.omni.co/api/models/get-model-yaml) supports `branchId`. Check a known change and a branch-bound query before relying on the result. |
| Navigation | [App settings](https://docs.omni.co/visualize-present/apps/settings) distinguish internal navigation from external links. Confirm target access and test actual tab behavior. |

**Verify locally.** Check the signed-in identity and actual draft versus live state before native observation. Editor interactions may differ from viewer behavior. Use an approved observation path. Check REST labels, field names, aliases and App bindings against real response contracts. Never hardcode a URL pattern or infer field identity solely from display text.

## Handoff details for the host

- For a wait, call `execution_record/delivery_wait` with the current `state_digest` and a `reason` such as `declined`, `approval_pending`, `observer_needed` or `app_checker_pending`. Record `resume_requested` against the paused digest only when asked to continue. Refresh the checkpoint and check permission separately.
- On a guided net-new project, `execution_lifecycle/intent_select` with only the private `spec` path versions the selection in `contracts/`. Reuse requires an unchanged, consistent selection. The user's design choice remains separate.
- If a selected output moved, supply `surface`, `source` and `candidate_sha256` to `execution_lifecycle/delivery_rebind`. This restores an identical copy at the missing bound path. Keep both copies. Changed bytes require a new review.
- For optional local timing, use `execution_record/timing` with `phase`, `wait` and integer `elapsed_ms`. Use the enumerated categories in the operation contract. Keep content and identifying details out of metrics.
- A complete checkpoint covers local reviews only. Reconcile pending attempts and verify actual delivery with the approved host before announcing success.
