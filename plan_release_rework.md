# Plan: Rework Aid Release to Support Direct Fund Payout (Urgent Advance)

## Goal
Allow an aid claim to be released directly from the fund's cash on hand (urgent case) even when collected set-asides don't yet cover it, while still reconciling with later monthly collections.

## Current behavior
- Release consumes collected `AidSetAside` rows linked to the claim.
- If no collected set-aside exists, release is blocked.
- No concept of "advance" or "loan" against future collections.

## Proposed rework (simplest)
1. **Add an "Advance from fund" toggle on the release page.**
   - When checked, the shortfall (claim amount minus available set-asides) is paid from the pooled reserve / cash on hand.
   - Create an `AidSetAside` (or a new `AidAdvance` row) with a negative/advance marker linked to the claim and status `advance_pending`.
2. **Reconciliation on later collection.**
   - When the Treasurer records the month whose set-asides would have covered it, match by aid type + member/recipient and convert the advance into a consumed set-aside (or mark advance `settled`).
   - Surplus set-asides from that month auto-settle any open advances of the same aid type (oldest first).
3. **Reserve accounting.**
   - Advance reduces the pooled reserve headline immediately (so available funds stay accurate).
   - Settling an advance restores nothing (already paid); just clears the pending marker.
4. **UI / status.**
   - Show advance badge on the claim row until settled.
   - Auditor dashboard lists open advances alongside unfiled aids.
5. **Audit trail.**
   - Log who released as advance, amount, and settlement month.

## Out of scope (keep simple)
- No interest/fees.
- No multi-claim splitting beyond existing set-aside consumption.
- Keep single claim → release flow; advance is just an alternate funding source.

## Implementation steps
1. Backend: add `advance_pending` status + `AidAdvance` (or reuse AidSetAside with `is_advance`).
2. Release view: allow funding from reserve when toggle checked; deduct reserve.
3. Reconciliation job/view: on monthly record, settle advances.
4. Frontend: toggle + badge + auditor list.
5. Tests: advance + settle scenarios.
