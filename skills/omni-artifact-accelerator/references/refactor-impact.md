# Review the impact of a refactor

Work inside the original engagement, even when the model team leads. Use only scoped, permitted evidence. No artifact project, migration tracker or delivery is required for this review.

1. Match changed model fields and relationships to existing queries, controls, calculations and linked artifacts by stable identity. Reuse approved consumer contracts. Include only necessary dependencies. If source coverage is uncertain, mark the impact unknown and give the owner the smallest missing reference.
2. For each affected consumer record the identity, binding, expected grain, result or control behavior, permissions, and a reproducible comparison. Distinguish behavior to preserve from approved corrections. Include totals after joins, null handling, date boundaries and restricted visibility where relevant.
3. Return the affected consumer IDs, expectations, evidence references and gaps to the coordinator. Use the existing DMA consumer contract workflow for a modeling run. For an existing OAA project use the [cowork contract](../../omni-backend-handoff/references/cowork-contract.md) for proposed shared model changes. No additional implementation is implied.
4. After an authorized change, compare the same cases against the revised bindings. Keep unresolved impacts visible until supported by evidence or a recorded decision. Reuse existing review, validation and release gates.
