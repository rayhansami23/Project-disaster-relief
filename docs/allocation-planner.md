# Relief allocation planner

The dispatcher enters additional demand and an optional minimum for one supply type across up to three existing deliveries to different relief partners. The planner uses the existing receipt, delivery, and allocation records.

## Implementation plan

1. **Validate a request.** Require an existing supply type and at least one delivery. Each requested weight must be a positive whole number. Each minimum must be between zero and the requested weight. Reject duplicate deliveries and multiple deliveries to the same partner.
2. **Build a common stock pool.** Calculate each lot’s balance after existing allocations. Use lots received by the earliest selected delivery date and exclude lots already linked to any selected delivery. Every included lot is eligible for every selected delivery, which can leave some individually eligible stock outside the proposal.
3. **Calculate and explain the split.** Cover minimums first. When minimums exceed stock, split in proportion to those minimums. Otherwise, split leftover pounds in proportion to unmet demand. Round using the largest fractional remainders, with ties resolved by delivery ID. Assign source lots in receipt-date order. Show requested, minimum, proposed, unmet, and below-minimum weights next to the source lines.
4. **Save what was reviewed.** Preview without a write. When saving, rebuild the plan under SQLite’s write lock and compare it to the signed preview. If anything affecting the plan has changed, show the revised proposal for approval. Otherwise save the source lines together in one transaction and link to the delivery manifests.
5. **Verify the workflow.** Check sufficient, scarce, and empty stock, invalid inputs, rounding, stale previews, simultaneous saves, balances, both manifests, and persistence after restart.
