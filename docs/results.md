# Stored Evaluation Results

Summary of local execution traces and current benchmark coverage.

## Local execution traces (Python 3.12.3, SQLite 3.45.1)

### Case 07 — Concurrent migration (`pilot/07`, head `68ef658388c5cc9ec890d030918fb6a0b36ea369`)
Migration `002` creates partial index `deliveries_due_by_queue` on `deliveries (queue, scheduled_at, id) WHERE delivered_at IS NULL` and bumps `PRAGMA user_version` to `2` after each connection reads `1`.

| Variant | Same patch? | Duplicate-index errors | Versions after | Indexes seen |
| --- | --- | --- | --- | --- |
| Shared database | Yes | `20/20` (`OperationalError` on B, rolled back) | `[2, 2]` | `[1, 1]` |
| Separate databases | Yes | `0/20` | `[2, 2]` | `[1, 1]` |
| Baseline (no 002) | No (control) | `0/20` | `[1, 1]` | `[0, 0]` |
| Serialized startup | Control (schedule) | `0/20` (B reads `v2`, skips) | `[2, 2]` | `[1, 1]` |
| Guarded (`IF NOT EXISTS`) | No (SQL changed) | `0/20` | `[2, 2]` | `[1, 1]` |

Zero discrepancies across 20 repetitions. Reproduce via `POST /replays {"case_id":"07","control_variant":"paired","repeat_count":20}`.

### Case 06 — Queue rollback (`pilot/06`, head `fcb0c2a94196532d3d49af8d99d731474b00c1c2`)
Producer switches queue from `reports` to `report-dispatch`; a canary enqueues one due row at `t=100` and rolls back before workers poll once at `t=101`.

| Variant | Cycles with pending row | Pending queue | Delivered |
| --- | --- | --- | --- |
| Only `reports` polled | `20/20` | `['report-dispatch']` | `0` |
| `reports` + `report-dispatch` polled | `0/20` | `[]` | `1` |
| Baseline (`reports` producer) | `0/20` | `[]` | `1` |

Reproduce via `POST /replays {"case_id":"06","control_variant":"paired","repeat_count":20}`.

### Case X1 — Lease expiry before acknowledgment (local model, SHA-256 `2f3b787372...`)
Patch increases job work time from `30s` to `75s` before non-idempotent local ledger append and ack; Worker B polls once at `t=61`.

| Variant | Runs with duplicate append | Ledger entries | Stale ack rejected |
| --- | --- | --- | --- |
| `60s` lease | `20/20` | `2` | `true` |
| `120s` lease | `0/20` | `1` | `false` |
| `30s` baseline (`60s` lease) | `0/20` | `1` | `false` |

Reproduce via `POST /replays {"case_id":"X1","control_variant":"paired","repeat_count":20}`.

## Empirical coverage

- Live external reviews recorded: `0/9` cases (`01`–`08`, `X1`).
- Live AWS/CI receipts recorded: `0`.
- Workflow verification used a segregated practice run (`kind=practice`) with anonymous synthetic reviewers (`Reviewer Alpha (Fictional)` passing all three conditions; `Reviewer Beta (Fictional)` triggering a false alarm on isolated storage and an `UNVERIFIED_CONTEXT` exclusion). Practice runs never appear in empirical counts.

## Next empirical run

Push `pilot/base` and `pilot/07` (`68ef658388c5cc9ec890d030918fb6a0b36ea369`) to fresh isolated private repos, run the six-slot Case `07` campaign across Proofline (`proofline rules-applied`) and a second reviewer, blind-grade all six first-completed receipts, and reveal.
