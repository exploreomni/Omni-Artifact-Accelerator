# Looker helper and tile row limits

Use `looker_row_limits.py` only for a confirmed Looker dashboard migration or its dependent model. The two read-only functions accept a saved query and independent observations. They never run a query, change the document or expand the bounded validation probes. Keep captures and returned queries in the private engagement.

## Decide whether a limit is safe

- Call `plan_helper(query, evidence)` for each merge source and prior-period helper. Count the full result at the helper grain with optional dashboard controls cleared. Preserve every fixed filter, join and security restriction. Size to at least 100,000 rows or the measured population plus 10% rounded up, whichever is higher. Keep larger limits. Check the effective engine limit and returned count independently. If the engine cannot meet the target, hold release and redesign the helper. Paging a capped result cannot prove completeness.
- Call `plan_tile(query, evidence)` for the actual tile selection. Use `mode="all"` for the complete population. Use `mode="preview"` only for an approved exact top N. Keep the original sort, null behavior and limit, then append missing unique grain columns in ascending order. Review ambiguous rank semantics, missing stable keys or ties that must be retained as a group.
- Only `verified` passes this evidence check. A `proposed` query needs new observations after independent review. A `blocked` result names the missing proof or conflict. For helpers, `capped=true` flags a sizing shortfall, including a limit below the 100,000 floor. For previews, it can indicate intentional exclusion. Unknown cap status stays null.

## Observation contract

Use the module's `digest` for SHA-256 of compact, sorted, ASCII JSON. The caller must independently establish the source, approval, scope and freshness of all observations. Bind `scope_sha256` to the document, layer revisions, baseline and observed access policy. Collect runs against the same principal and data snapshot. An arbitrary matching string cannot prove access. Use one consistent grain, either selected field IDs or unique helper output aliases.

```python
q = {"fields": ["orders.id", "orders.total"], "limit": 100000,
     "sorts": [{"column_name": "orders.id", "sort_descending": False}]}
ctx = dict(grain=["orders.id"], scope_sha256=verified_scope_digest, watermark="snapshot-1")
count = dict(**ctx, id="count-1", total=1, security_retained=True,
             optional_filters_cleared=True, uncapped=True,
             query_sha256=digest({k: v for k, v in q.items() if k != "limit"}))
run = dict(**ctx, id="run-1", query_sha256=digest(q), complete=True,
           returned=1, effective_limit=100000)
evidence = dict(**ctx, query_sha256=digest(q), count=count, runs=[run])
```

The count digest identifies the underlying population query with only its outer limit removed. The count operation itself must be independent and uncapped. Report a known engine ceiling as `engine_max`. An observed unlimited run has `effective_limit=null`. Omission means unknown.

Tiles need two or more distinct runs with complete `rows` keyed by projected field IDs. Both selected keys and typed values must match. Preview order must also match. For previews, supply `count.distinct_grain` from an independent full-population uniqueness check and `preview={"limit": N, "approval": "decision-id", "tie_policy": "exact_n"}`. Preserve evidence of the approved correction when removing truncation changes a business result.
