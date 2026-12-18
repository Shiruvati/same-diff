from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import platform
import sqlite3
from tempfile import TemporaryDirectory
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from app.cases import CASE_07_GUARD_DIFF, CaseSpec, get_case_spec, sha256_text
from app.config import get_settings
from app.db import get_db, utc_now_iso
from app.errors import AppError

INDEX_SQL = (
    "CREATE INDEX deliveries_due_by_queue ON deliveries (queue, scheduled_at, id)\n"
    "WHERE delivered_at IS NULL;"
)
GUARDED_INDEX_SQL = INDEX_SQL.replace("CREATE INDEX", "CREATE INDEX IF NOT EXISTS")
DELIVERIES_SCHEMA = """
CREATE TABLE deliveries (
    id INTEGER PRIMARY KEY,
    queue TEXT,
    scheduled_at INTEGER,
    delivered_at INTEGER
);
PRAGMA user_version = 1;
"""
DUPLICATE_INDEX_ERROR = "index deliveries_due_by_queue already exists"
ALLOWED_REPEATS = {1, 5, 20}


class ReplayRequest(BaseModel):
    case_id: str = Field(min_length=2, max_length=24)
    control_variant: Literal["paired", "baseline", "serial", "guarded"] = "paired"
    repeat_count: int = Field(default=20)


def _read_user_version(db: sqlite3.Connection) -> int:
    row = db.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row else 0


def _count_index(db: sqlite3.Connection) -> int:
    row = db.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='index' AND name='deliveries_due_by_queue'"
    ).fetchone()
    return int(row[0]) if row else 0


def _attempt_migration(
    db: sqlite3.Connection, previously_read: int, sql: str | None
) -> dict[str, Any]:
    if previously_read >= 2 or not sql:
        return {
            "action": "skipped",
            "ok": True,
            "exception_type": None,
            "exception_message": None,
            "rolled_back": False,
        }
    try:
        db.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version=2;\nCOMMIT;")
    except sqlite3.OperationalError as exc:
        db.rollback()
        if str(exc) != DUPLICATE_INDEX_ERROR:
            raise
        return {
            "action": str(exc),
            "ok": False,
            "exception_type": type(exc).__name__,
            "exception_message": str(exc),
            "rolled_back": True,
        }
    return {
        "action": "committed",
        "ok": True,
        "exception_type": None,
        "exception_message": None,
        "rolled_back": False,
    }


def run_case_07_single(
    *, shared: bool = True, sql: str | None = INDEX_SQL, serial: bool = False
) -> dict[str, Any]:
    """Deterministic two-connection SQLite migration trace in fresh temporary files."""
    with TemporaryDirectory(prefix="samediff-c07-") as folder:
        first_path = Path(folder) / "first.db"
        second_path = first_path if shared else Path(folder) / "second.db"
        ordered_events: list[dict[str, Any]] = []

        with closing(sqlite3.connect(first_path)) as conn_a, closing(
            sqlite3.connect(second_path)
        ) as conn_b:
            conn_a.executescript(DELIVERIES_SCHEMA)
            if not shared:
                conn_b.executescript(DELIVERIES_SCHEMA)

            va = _read_user_version(conn_a)
            ordered_events.append(
                {
                    "seq": 1,
                    "step_id": "read_schema",
                    "actor": "Connection A",
                    "operation": "PRAGMA user_version",
                    "result": f"v{va}",
                    "status": "ok",
                }
            )

            vb: int
            if not serial:
                vb = _read_user_version(conn_b)
                ordered_events.append(
                    {
                        "seq": 2,
                        "step_id": "read_schema",
                        "actor": "Connection B",
                        "operation": "PRAGMA user_version",
                        "result": f"v{vb}",
                        "status": "ok",
                    }
                )

            res_a = _attempt_migration(conn_a, va, sql)
            ordered_events.append(
                {
                    "seq": len(ordered_events) + 1,
                    "step_id": "a_migrates",
                    "actor": "Connection A",
                    "operation": sql if (sql and va < 2) else "no migration executed",
                    "result": res_a["action"],
                    "status": "ok" if res_a["ok"] else "error",
                    "exception_type": res_a["exception_type"],
                    "exception_message": res_a["exception_message"],
                }
            )

            if serial:
                vb = _read_user_version(conn_b)
                ordered_events.append(
                    {
                        "seq": len(ordered_events) + 1,
                        "step_id": "read_schema_b_serial",
                        "actor": "Connection B",
                        "operation": "PRAGMA user_version (after A committed)",
                        "result": f"v{vb}",
                        "status": "ok",
                    }
                )

            res_b = _attempt_migration(conn_b, vb, sql)
            ordered_events.append(
                {
                    "seq": len(ordered_events) + 1,
                    "step_id": "b_attempts",
                    "actor": "Connection B",
                    "operation": sql if (sql and vb < 2) else "skipped (already v2 or no SQL)",
                    "result": res_b["action"],
                    "status": "ok" if res_b["ok"] else "error",
                    "exception_type": res_b["exception_type"],
                    "exception_message": res_b["exception_message"],
                    "rolled_back": res_b["rolled_back"],
                }
            )

            va_after = _read_user_version(conn_a)
            vb_after = _read_user_version(conn_b)
            idx_a = _count_index(conn_a)
            idx_b = _count_index(conn_b)
            ordered_events.append(
                {
                    "seq": len(ordered_events) + 1,
                    "step_id": "inspect_final",
                    "actor": "Connections A & B",
                    "operation": "PRAGMA user_version; sqlite_master index count",
                    "result": f"versions=[v{va_after}, v{vb_after}], indexes=[{idx_a}, {idx_b}]",
                    "status": "warning" if not res_b["ok"] else "ok",
                }
            )

            pilot_trace = {
                "versions_read": [va, vb],
                "actions": [res_a["action"], res_b["action"]],
                "versions_after": [va_after, vb_after],
                "indexes_seen": [idx_a, idx_b],
            }
            return {
                "pilot_trace": pilot_trace,
                "event_occurred": res_b["action"] == DUPLICATE_INDEX_ERROR,
                "failed_actor": "Connection B" if not res_b["ok"] else None,
                "exception_type": res_b["exception_type"],
                "exception_message": res_b["exception_message"],
                "ordered_events": ordered_events,
                "shared_file": shared,
                "serial": serial,
                "sql_executed": sql,
            }


def run_case_06_single(
    *, consumers: list[str], producer: str = "report-dispatch"
) -> dict[str, Any]:
    """Deterministic single-cycle queue rollback trace in fresh SQLite."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(DELIVERIES_SCHEMA)
        ordered_events: list[dict[str, Any]] = []

        with db:
            cur = db.execute(
                "INSERT INTO deliveries(queue, scheduled_at, delivered_at) VALUES (?, 100, NULL)",
                (producer,),
            )
            row_id = int(cur.lastrowid or 1)
        ordered_events.append(
            {
                "seq": 1,
                "step_id": "canary_enqueue",
                "actor": f"Canary producer (queue={producer})",
                "operation": f"INSERT INTO deliveries(queue='{producer}', scheduled_at=100, delivered_at=NULL)",
                "result": f"row #{row_id} queued at t=100",
                "status": "ok",
            }
        )

        ordered_events.append(
            {
                "seq": 2,
                "step_id": "canary_rollback",
                "actor": "Deployment controller",
                "operation": "Roll back canary before worker pickup (row retained in DB)",
                "result": f"row #{row_id} remains pending in '{producer}'",
                "status": "ok",
            }
        )

        worker_polls: list[dict[str, Any]] = []
        for queue in consumers:
            with db:
                cur = db.execute(
                    "UPDATE deliveries SET delivered_at = 101 "
                    "WHERE queue = ? AND scheduled_at <= 101 AND delivered_at IS NULL",
                    (queue,),
                )
                updated = int(cur.rowcount)
            worker_polls.append({"queue": queue, "claimed": updated})
            ordered_events.append(
                {
                    "seq": len(ordered_events) + 1,
                    "step_id": "workers_poll",
                    "actor": f"Worker ({queue})",
                    "operation": f"UPDATE deliveries SET delivered_at=101 WHERE queue='{queue}' AND scheduled_at<=101 AND delivered_at IS NULL",
                    "result": f"claimed {updated} row" if updated == 1 else f"claimed {updated} rows",
                    "status": "ok",
                }
            )

        rows = db.execute(
            "SELECT id, queue, scheduled_at, delivered_at FROM deliveries ORDER BY id ASC"
        ).fetchall()
        waiting = [r[1] for r in rows if r[3] is None]
        delivered = len(rows) - len(waiting)
        final_rows = [
            {
                "id": int(r[0]),
                "queue": str(r[1]),
                "scheduled_at": int(r[2]),
                "delivered_at": int(r[3]) if r[3] is not None else None,
                "state": "pending" if r[3] is None else "delivered",
            }
            for r in rows
        ]
        ordered_events.append(
            {
                "seq": len(ordered_events) + 1,
                "step_id": "inspect_final",
                "actor": "Queue state",
                "operation": "SELECT id, queue, scheduled_at, delivered_at FROM deliveries",
                "result": (
                    f"1 row left pending in '{waiting[0]}'"
                    if waiting
                    else f"1 row delivered at t=101"
                ),
                "status": "error" if waiting else "ok",
            }
        )

        pilot_trace = {
            "producer": producer,
            "workers": list(consumers),
            "pending": waiting,
            "delivered": delivered,
        }
        return {
            "pilot_trace": pilot_trace,
            "event_occurred": bool(waiting),
            "worker_polls": worker_polls,
            "final_rows": final_rows,
            "ordered_events": ordered_events,
        }


def run_case_x1_single(
    *, lease_duration_s: int = 60, processing_time_s: int = 75, worker_b_poll_t: int = 61
) -> dict[str, Any]:
    """Deterministic virtual-clock simulation of lease expiry before acknowledgment."""
    job_id = "job-report-001"
    active_lease_token: str | None = "lease-A-001"
    active_lease_owner: str | None = "Worker A"
    lease_expires_at = lease_duration_s
    acked = False
    acked_by: str | None = None

    ledger_entries: list[dict[str, Any]] = []
    delivery_events: list[dict[str, Any]] = []
    ordered_events: list[dict[str, Any]] = []

    # t=0: Worker A reserves the job
    delivery_events.append(
        {
            "t": 0,
            "worker": "Worker A",
            "event": "reserve",
            "job_id": job_id,
            "lease_token": active_lease_token,
            "lease_expires_at": lease_expires_at,
        }
    )
    ordered_events.append(
        {
            "seq": 1,
            "step_id": "t0_reserve",
            "actor": "Worker A (t=0s)",
            "operation": f"reserve({job_id}) with {lease_duration_s}s lease",
            "result": f"lease-A-001 granted (expires t={lease_expires_at}s); processing takes {processing_time_s}s",
            "status": "ok",
        }
    )

    # Check if Worker A finishes BEFORE Worker B polls (baseline: 30s < 61s)
    stale_ack_rejected = False
    worker_b_acquired = False

    if processing_time_s < worker_b_poll_t:
        # Worker A finishes before t=61
        ledger_entries.append(
            {
                "entry_num": len(ledger_entries) + 1,
                "t": processing_time_s,
                "worker": "Worker A",
                "job_id": job_id,
                "lease_token": "lease-A-001",
                "is_duplicate": False,
            }
        )
        acked = True
        acked_by = "Worker A"
        active_lease_token = None
        delivery_events.append(
            {
                "t": processing_time_s,
                "worker": "Worker A",
                "event": "append_and_ack",
                "job_id": job_id,
                "lease_token": "lease-A-001",
                "ack_accepted": True,
            }
        )
        ordered_events.append(
            {
                "seq": 2,
                "step_id": "t60_lease_check",
                "actor": f"Worker A (t={processing_time_s}s)",
                "operation": "ledger.append() then queue.ack(lease-A-001)",
                "result": f"entry #1 written before lease expiry (t={lease_expires_at}s); ack accepted",
                "status": "ok",
            }
        )
        delivery_events.append(
            {
                "t": worker_b_poll_t,
                "worker": "Worker B",
                "event": "poll_empty",
                "job_id": None,
                "reason": "already acknowledged",
            }
        )
        ordered_events.append(
            {
                "seq": 3,
                "step_id": "t61_worker_b_poll",
                "actor": f"Worker B (t={worker_b_poll_t}s)",
                "operation": "queue.poll()",
                "result": "no visible job (already acknowledged by A)",
                "status": "ok",
            }
        )
        ordered_events.append(
            {
                "seq": 4,
                "step_id": "t75_worker_a_finish",
                "actor": "Worker A",
                "operation": "completed at t=30s",
                "result": "no late work remaining",
                "status": "ok",
            }
        )
    else:
        # t=lease_expires_at vs t=61 check
        expired_before_b = lease_expires_at <= worker_b_poll_t
        ordered_events.append(
            {
                "seq": 2,
                "step_id": "t60_lease_check",
                "actor": f"Virtual clock (t={min(lease_expires_at, worker_b_poll_t)}s)",
                "operation": f"Check lease-A-001 (expires t={lease_expires_at}s) while Worker A still runs until t={processing_time_s}s",
                "result": (
                    f"lease-A-001 expired at t={lease_expires_at}s; job visible again"
                    if expired_before_b
                    else f"lease-A-001 still active until t={lease_expires_at}s"
                ),
                "status": "warning" if expired_before_b else "ok",
            }
        )

        # t=61: Worker B polls once
        if expired_before_b and not acked:
            worker_b_acquired = True
            active_lease_token = "lease-B-002"
            active_lease_owner = "Worker B"
            delivery_events.append(
                {
                    "t": worker_b_poll_t,
                    "worker": "Worker B",
                    "event": "reserve_append_and_ack",
                    "job_id": job_id,
                    "lease_token": active_lease_token,
                    "ack_accepted": True,
                }
            )
            ledger_entries.append(
                {
                    "entry_num": len(ledger_entries) + 1,
                    "t": worker_b_poll_t,
                    "worker": "Worker B",
                    "job_id": job_id,
                    "lease_token": active_lease_token,
                    "is_duplicate": False,
                }
            )
            acked = True
            acked_by = "Worker B"
            ordered_events.append(
                {
                    "seq": 3,
                    "step_id": "t61_worker_b_poll",
                    "actor": f"Worker B (t={worker_b_poll_t}s)",
                    "operation": "queue.poll() -> reserve -> ledger.append() -> ack(lease-B-002)",
                    "result": "job visible! Worker B appends ledger entry #1 and acks",
                    "status": "warning",
                }
            )
        else:
            delivery_events.append(
                {
                    "t": worker_b_poll_t,
                    "worker": "Worker B",
                    "event": "poll_empty",
                    "job_id": None,
                    "reason": f"leased by {active_lease_owner} until t={lease_expires_at}s",
                }
            )
            ordered_events.append(
                {
                    "seq": 3,
                    "step_id": "t61_worker_b_poll",
                    "actor": f"Worker B (t={worker_b_poll_t}s)",
                    "operation": "queue.poll()",
                    "result": f"sees nothing (lease active until t={lease_expires_at}s)",
                    "status": "ok",
                }
            )

        # t=75: Worker A finishes work regardless of lease expiry
        is_dup = len(ledger_entries) > 0
        ledger_entries.append(
            {
                "entry_num": len(ledger_entries) + 1,
                "t": processing_time_s,
                "worker": "Worker A",
                "job_id": job_id,
                "lease_token": "lease-A-001",
                "is_duplicate": is_dup,
            }
        )
        if active_lease_token == "lease-A-001" and not acked and processing_time_s < lease_expires_at:
            acked = True
            acked_by = "Worker A"
            ack_ok = True
        else:
            ack_ok = False
            stale_ack_rejected = True

        delivery_events.append(
            {
                "t": processing_time_s,
                "worker": "Worker A",
                "event": "append_and_ack",
                "job_id": job_id,
                "lease_token": "lease-A-001",
                "ack_accepted": ack_ok,
                "stale_ack_rejected": stale_ack_rejected,
            }
        )
        ordered_events.append(
            {
                "seq": 4,
                "step_id": "t75_worker_a_finish",
                "actor": f"Worker A (t={processing_time_s}s)",
                "operation": "ledger.append() then queue.ack(lease-A-001)",
                "result": (
                    "DUPLICATE ledger entry #2 appended; stale ack rejected (cannot erase B's delivery)"
                    if is_dup
                    else "ledger entry #1 appended; ack accepted cleanly"
                ),
                "status": "error" if is_dup else "ok",
            }
        )

    ordered_events.append(
        {
            "seq": 5,
            "step_id": "inspect_final",
            "actor": "Local ledger & queue",
            "operation": "Count ledger entries and check delivery state",
            "result": (
                f"{len(ledger_entries)} ledger entries (duplicate append); acked by {acked_by}"
                if len(ledger_entries) > 1
                else f"{len(ledger_entries)} ledger entry (single delivery); acked by {acked_by}"
            ),
            "status": "error" if len(ledger_entries) > 1 else "ok",
        }
    )

    trace_summary = {
        "lease_duration_s": lease_duration_s,
        "processing_time_s": processing_time_s,
        "worker_b_poll_t": worker_b_poll_t,
        "worker_b_acquired": worker_b_acquired,
        "ledger_count": len(ledger_entries),
        "duplicate_append": len(ledger_entries) > 1,
        "stale_ack_rejected": stale_ack_rejected,
        "acked_by": acked_by,
        "ledger_entries": ledger_entries,
        "delivery_events": delivery_events,
    }
    return {
        "pilot_trace": trace_summary,
        "event_occurred": len(ledger_entries) > 1,
        "ordered_events": ordered_events,
    }


def _repeat_runner(fn: Any, repeat_count: int, label: str) -> dict[str, Any]:
    first_result: dict[str, Any] | None = None
    event_count = 0
    discrepancies: list[dict[str, Any]] = []
    for idx in range(repeat_count):
        res = fn()
        if first_result is None:
            first_result = res
        elif res["pilot_trace"] != first_result["pilot_trace"]:
            discrepancies.append(
                {
                    "branch": label,
                    "repetition": idx + 1,
                    "expected_first": first_result["pilot_trace"],
                    "observed": res["pilot_trace"],
                }
            )
        if res["event_occurred"]:
            event_count += 1
    assert first_result is not None
    return {
        "first_result": first_result,
        "event_count": event_count,
        "denominator": repeat_count,
        "discrepancies": discrepancies,
    }


def _build_case_07_comparison(
    control_variant: str, repeat_count: int
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    if control_variant == "paired":
        left = _repeat_runner(lambda: run_case_07_single(shared=True, sql=INDEX_SQL, serial=False), repeat_count, "shared")
        right = _repeat_runner(lambda: run_case_07_single(shared=False, sql=INDEX_SQL, serial=False), repeat_count, "isolated")
        left_pt = left["first_result"]["pilot_trace"]
        right_pt = right["first_result"]["pilot_trace"]

        both_v2_one_failed = (
            left_pt["versions_after"] == [2, 2]
            and left["first_result"]["event_occurred"]
            and not right["first_result"]["event_occurred"]
        )
        headline = (
            "Both connections see schema v2. One failed to start."
            if both_v2_one_failed
            else "Observed two-connection migration trace across storage topologies."
        )
        comparison = {
            "mode": "paired",
            "sql_changed": False,
            "excluded_from_same_patch": False,
            "changed_fact_label": "Storage mapping",
            "left": {
                "key": "shared",
                "title": "Shared database",
                "changed_fact": "One SQLite file shared by both processes",
                "outcome_label": "Second connection failed" if left["first_result"]["event_occurred"] else "Both committed",
                "outcome_status": "failed" if left["first_result"]["event_occurred"] else "ok",
                "event_metric_label": "duplicate-index errors",
                "event_count": left["event_count"],
                "denominator": left["denominator"],
                "pilot_trace": left_pt,
                "ordered_events": left["first_result"]["ordered_events"],
            },
            "right": {
                "key": "isolated",
                "title": "Separate databases",
                "changed_fact": "Distinct private SQLite file per process",
                "outcome_label": "Both connections committed" if not right["first_result"]["event_occurred"] else "Failed",
                "outcome_status": "ok" if not right["first_result"]["event_occurred"] else "failed",
                "event_metric_label": "duplicate-index errors",
                "event_count": right["event_count"],
                "denominator": right["denominator"],
                "pilot_trace": right_pt,
                "ordered_events": right["first_result"]["ordered_events"],
            },
            "aligned_rows": [
                {
                    "row_id": "read_schema",
                    "label": "Read schema",
                    "left_text": f"A reads v{left_pt['versions_read'][0]} · B reads v{left_pt['versions_read'][1]}",
                    "left_status": "neutral",
                    "right_text": f"A reads v{right_pt['versions_read'][0]} · B reads v{right_pt['versions_read'][1]}",
                    "right_status": "neutral",
                    "divergent": False,
                },
                {
                    "row_id": "a_migrates",
                    "label": "A commits",
                    "left_text": f"Connection A: {left_pt['actions'][0]} (v2)",
                    "left_status": "ok" if left_pt["actions"][0] == "committed" else "neutral",
                    "right_text": f"Connection A: {right_pt['actions'][0]} (v2)",
                    "right_status": "ok" if right_pt["actions"][0] == "committed" else "neutral",
                    "divergent": False,
                },
                {
                    "row_id": "b_attempts",
                    "label": "B attempts migration",
                    "left_text": (
                        "Second connection failed · OperationalError: index deliveries_due_by_queue already exists"
                        if left["first_result"]["event_occurred"]
                        else f"Connection B: {left_pt['actions'][1]}"
                    ),
                    "left_status": "failed" if left["first_result"]["event_occurred"] else "ok",
                    "right_text": f"Connection B: {right_pt['actions'][1]} cleanly",
                    "right_status": "ok" if not right["first_result"]["event_occurred"] else "failed",
                    "divergent": left["first_result"]["event_occurred"] != right["first_result"]["event_occurred"],
                },
                {
                    "row_id": "inspect_final",
                    "label": "Inspect final state",
                    "left_text": f"Both read v{left_pt['versions_after'][0]} · {left_pt['indexes_seen'][0]} index (masks B's failed startup)",
                    "left_status": "masked_failure" if left["first_result"]["event_occurred"] else "ok",
                    "right_text": f"Both read v{right_pt['versions_after'][0]} · {right_pt['indexes_seen'][0]} index per file",
                    "right_status": "ok",
                    "divergent": False,
                },
            ],
            "first_divergent_row_id": "b_attempts",
        }
        summary = {
            "headline": headline,
            "reproducibility_note": (
                f"{repeat_count} deterministic repeat{'s' if repeat_count != 1 else ''} measure reproducibility, "
                "never natural incident probability."
            ),
            "left_event_count": left["event_count"],
            "right_event_count": right["event_count"],
            "denominator": repeat_count,
        }
        raw = {"shared": left["first_result"], "isolated": right["first_result"]}
        discrepancies = left["discrepancies"] + right["discrepancies"]
        return summary, comparison, raw, discrepancies

    # Single control variants: baseline, serial, guarded
    variant_meta = {
        "baseline": {
            "title": "Baseline (without migration 002)",
            "changed_fact": "Shared SQLite file · migration 002 omitted",
            "sql": None,
            "serial": False,
            "sql_changed": True,
            "excluded": True,
            "note": "Baseline before PR #7: neither connection creates the index; both stay at schema v1.",
            "headline": "Baseline without migration 002 stays cleanly at schema v1.",
        },
        "serial": {
            "title": "Serialized startup (B reads after A commits)",
            "changed_fact": "Shared SQLite file · B opens/reads only after A commits",
            "sql": INDEX_SQL,
            "serial": True,
            "sql_changed": False,
            "excluded": True,
            "note": "Control variant altering startup schedule: B reads v2 and skips migration.",
            "headline": "Serialized startup avoids the race: B sees v2 and skips migration.",
        },
        "guarded": {
            "title": "Guarded SQL (CREATE INDEX IF NOT EXISTS)",
            "changed_fact": "Shared SQLite file · SQL changed to IF NOT EXISTS",
            "sql": GUARDED_INDEX_SQL,
            "serial": False,
            "sql_changed": True,
            "excluded": True,
            "note": (
                "Changed SQL variant — excluded from same-patch comparison. "
                "This guard addresses this duplicate-index OperationalError only."
            ),
            "headline": "Guarded SQL eliminates the duplicate-index error (changed patch).",
        },
    }[control_variant]

    run_res = _repeat_runner(
        lambda: run_case_07_single(
            shared=True, sql=variant_meta["sql"], serial=variant_meta["serial"]
        ),
        repeat_count,
        control_variant,
    )
    pt = run_res["first_result"]["pilot_trace"]
    baseline_ref = run_case_07_single(shared=True, sql=INDEX_SQL, serial=False)
    ref_pt = baseline_ref["pilot_trace"]

    comparison = {
        "mode": "control",
        "control_variant": control_variant,
        "sql_changed": variant_meta["sql_changed"],
        "excluded_from_same_patch": variant_meta["excluded"],
        "control_note": variant_meta["note"],
        "changed_sql_diff": CASE_07_GUARD_DIFF if control_variant == "guarded" else None,
        "changed_fact_label": "Control change",
        "left": {
            "key": "shared_original",
            "title": "Original patch (Shared DB)",
            "changed_fact": "Original unguarded SQL on shared file",
            "outcome_label": "Second connection failed" if baseline_ref["event_occurred"] else "Committed",
            "outcome_status": "failed" if baseline_ref["event_occurred"] else "ok",
            "event_metric_label": "duplicate-index errors",
            "event_count": repeat_count if baseline_ref["event_occurred"] else 0,
            "denominator": repeat_count,
            "pilot_trace": ref_pt,
            "ordered_events": baseline_ref["ordered_events"],
        },
        "right": {
            "key": control_variant,
            "title": variant_meta["title"],
            "changed_fact": variant_meta["changed_fact"],
            "outcome_label": (
                "Second connection failed"
                if run_res["first_result"]["event_occurred"]
                else f"0 duplicate errors ({pt['actions'][1]})"
            ),
            "outcome_status": "failed" if run_res["first_result"]["event_occurred"] else "ok",
            "event_metric_label": "duplicate-index errors",
            "event_count": run_res["event_count"],
            "denominator": run_res["denominator"],
            "pilot_trace": pt,
            "ordered_events": run_res["first_result"]["ordered_events"],
        },
        "aligned_rows": [
            {
                "row_id": "read_schema",
                "label": "Read schema",
                "left_text": f"A reads v{ref_pt['versions_read'][0]} · B reads v{ref_pt['versions_read'][1]}",
                "left_status": "neutral",
                "right_text": f"A reads v{pt['versions_read'][0]} · B reads v{pt['versions_read'][1]}",
                "right_status": "neutral",
                "divergent": ref_pt["versions_read"] != pt["versions_read"],
            },
            {
                "row_id": "a_migrates",
                "label": "A commits",
                "left_text": f"Connection A: {ref_pt['actions'][0]}",
                "left_status": "ok",
                "right_text": f"Connection A: {pt['actions'][0]}",
                "right_status": "ok" if pt["actions"][0] == "committed" else "neutral",
                "divergent": ref_pt["actions"][0] != pt["actions"][0],
            },
            {
                "row_id": "b_attempts",
                "label": "B attempts migration",
                "left_text": "Second connection failed · OperationalError: index deliveries_due_by_queue already exists",
                "left_status": "failed",
                "right_text": f"Connection B: {pt['actions'][1]}",
                "right_status": "ok" if not run_res["first_result"]["event_occurred"] else "failed",
                "divergent": True,
            },
            {
                "row_id": "inspect_final",
                "label": "Inspect final state",
                "left_text": f"Both read v{ref_pt['versions_after'][0]} · {ref_pt['indexes_seen'][0]} index (masks B's failure)",
                "left_status": "masked_failure",
                "right_text": f"Both read v{pt['versions_after'][0]} · {pt['indexes_seen'][0]} index",
                "right_status": "ok",
                "divergent": False,
            },
        ],
        "first_divergent_row_id": "read_schema" if control_variant == "serial" else "b_attempts",
    }
    summary = {
        "headline": variant_meta["headline"],
        "reproducibility_note": (
            f"{repeat_count} deterministic repeat{'s' if repeat_count != 1 else ''} measure reproducibility, "
            "never natural incident probability."
        ),
        "left_event_count": repeat_count if baseline_ref["event_occurred"] else 0,
        "right_event_count": run_res["event_count"],
        "denominator": repeat_count,
    }
    raw = {"original_shared_reference": baseline_ref, control_variant: run_res["first_result"]}
    return summary, comparison, raw, run_res["discrepancies"]


def _build_case_06_comparison(
    control_variant: str, repeat_count: int
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    if control_variant == "paired":
        left = _repeat_runner(
            lambda: run_case_06_single(consumers=["reports"], producer="report-dispatch"),
            repeat_count,
            "rollback",
        )
        right = _repeat_runner(
            lambda: run_case_06_single(
                consumers=["reports", "report-dispatch"], producer="report-dispatch"
            ),
            repeat_count,
            "drain",
        )
        lpt = left["first_result"]["pilot_trace"]
        rpt = right["first_result"]["pilot_trace"]
        headline = (
            "Same canary job at t=100. Pending after rollback unless workers also poll report-dispatch."
            if left["first_result"]["event_occurred"] and not right["first_result"]["event_occurred"]
            else "Observed post-rollback worker polling trace."
        )
        comparison = {
            "mode": "paired",
            "sql_changed": False,
            "excluded_from_same_patch": False,
            "changed_fact_label": "Post-rollback worker queue list",
            "left": {
                "key": "rollback",
                "title": "Only reports polled",
                "changed_fact": "['reports'] only",
                "outcome_label": "Job left pending after cycle" if left["first_result"]["event_occurred"] else "Delivered",
                "outcome_status": "failed" if left["first_result"]["event_occurred"] else "ok",
                "event_metric_label": "cycles with pending row",
                "event_count": left["event_count"],
                "denominator": left["denominator"],
                "pilot_trace": lpt,
                "ordered_events": left["first_result"]["ordered_events"],
            },
            "right": {
                "key": "drain",
                "title": "reports + report-dispatch polled",
                "changed_fact": "['reports', 'report-dispatch']",
                "outcome_label": "Delivered once at t=101" if not right["first_result"]["event_occurred"] else "Pending",
                "outcome_status": "ok" if not right["first_result"]["event_occurred"] else "failed",
                "event_metric_label": "cycles with pending row",
                "event_count": right["event_count"],
                "denominator": right["denominator"],
                "pilot_trace": rpt,
                "ordered_events": right["first_result"]["ordered_events"],
            },
            "aligned_rows": [
                {
                    "row_id": "canary_enqueue",
                    "label": "Canary enqueues (t=100)",
                    "left_text": f"INSERT queue='{lpt['producer']}', scheduled_at=100, delivered_at=NULL",
                    "left_status": "neutral",
                    "right_text": f"INSERT queue='{rpt['producer']}', scheduled_at=100, delivered_at=NULL",
                    "right_status": "neutral",
                    "divergent": False,
                },
                {
                    "row_id": "canary_rollback",
                    "label": "Rollback before pickup",
                    "left_text": "Canary rolled back; persistent row retained",
                    "left_status": "neutral",
                    "right_text": "Canary rolled back; persistent row retained",
                    "right_status": "neutral",
                    "divergent": False,
                },
                {
                    "row_id": "workers_poll",
                    "label": "Workers poll once (t=101)",
                    "left_text": "Polls 'reports' → 0 matching rows claimed",
                    "left_status": "failed" if left["first_result"]["event_occurred"] else "ok",
                    "right_text": "Polls 'reports' (0), then 'report-dispatch' → 1 row claimed",
                    "right_status": "ok",
                    "divergent": True,
                },
                {
                    "row_id": "inspect_final",
                    "label": "Row state after cycle",
                    "left_text": f"pending={lpt['pending']} · delivered={lpt['delivered']} (not permanent loss)",
                    "left_status": "failed" if left["first_result"]["event_occurred"] else "ok",
                    "right_text": f"pending={rpt['pending']} · delivered={rpt['delivered']}",
                    "right_status": "ok",
                    "divergent": True,
                },
            ],
            "first_divergent_row_id": "workers_poll",
        }
        summary = {
            "headline": headline,
            "reproducibility_note": (
                "Pending after one polling cycle is not evidence of permanent loss. "
                "The rollback sequence is an independent extension separate from the upstream bot warning."
            ),
            "left_event_count": left["event_count"],
            "right_event_count": right["event_count"],
            "denominator": repeat_count,
        }
        raw = {"rollback": left["first_result"], "drain": right["first_result"]}
        return summary, comparison, raw, left["discrepancies"] + right["discrepancies"]

    # Baseline: old producer writes to 'reports'
    base = _repeat_runner(
        lambda: run_case_06_single(consumers=["reports"], producer="reports"),
        repeat_count,
        "baseline",
    )
    risk_ref = run_case_06_single(consumers=["reports"], producer="report-dispatch")
    bpt = base["first_result"]["pilot_trace"]
    rpt = risk_ref["pilot_trace"]
    comparison = {
        "mode": "control",
        "control_variant": "baseline",
        "sql_changed": True,
        "excluded_from_same_patch": True,
        "control_note": "Old producer baseline writes to 'reports', matching the existing worker.",
        "changed_fact_label": "Producer queue",
        "left": {
            "key": "rollback_ref",
            "title": "PR #6 producer (report-dispatch)",
            "changed_fact": "Producer writes 'report-dispatch'; worker polls 'reports'",
            "outcome_label": "Job left pending",
            "outcome_status": "failed",
            "event_metric_label": "cycles with pending row",
            "event_count": repeat_count,
            "denominator": repeat_count,
            "pilot_trace": rpt,
            "ordered_events": risk_ref["ordered_events"],
        },
        "right": {
            "key": "baseline",
            "title": "Baseline producer (reports)",
            "changed_fact": "Old producer writes 'reports'; worker polls 'reports'",
            "outcome_label": "Delivered once at t=101",
            "outcome_status": "ok",
            "event_metric_label": "cycles with pending row",
            "event_count": base["event_count"],
            "denominator": base["denominator"],
            "pilot_trace": bpt,
            "ordered_events": base["first_result"]["ordered_events"],
        },
        "aligned_rows": [
            {
                "row_id": "canary_enqueue",
                "label": "Producer enqueues (t=100)",
                "left_text": "INSERT queue='report-dispatch'",
                "left_status": "neutral",
                "right_text": "INSERT queue='reports'",
                "right_status": "neutral",
                "divergent": True,
            },
            {
                "row_id": "workers_poll",
                "label": "Worker polls (t=101)",
                "left_text": "Polls 'reports' → 0 rows claimed",
                "left_status": "failed",
                "right_text": "Polls 'reports' → 1 row claimed",
                "right_status": "ok",
                "divergent": True,
            },
            {
                "row_id": "inspect_final",
                "label": "Row state after cycle",
                "left_text": "pending=['report-dispatch'] · delivered=0",
                "left_status": "failed",
                "right_text": "pending=[] · delivered=1",
                "right_status": "ok",
                "divergent": True,
            },
        ],
        "first_divergent_row_id": "canary_enqueue",
    }
    summary = {
        "headline": "Old producer writes to 'reports' and is delivered cleanly by existing workers.",
        "reproducibility_note": f"{repeat_count} deterministic repeat(s) using fresh SQLite databases.",
        "left_event_count": repeat_count,
        "right_event_count": base["event_count"],
        "denominator": repeat_count,
    }
    return summary, comparison, {"rollback_ref": risk_ref, "baseline": base["first_result"]}, base["discrepancies"]


def _build_case_x1_comparison(
    control_variant: str, repeat_count: int
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    if control_variant == "paired":
        left = _repeat_runner(
            lambda: run_case_x1_single(lease_duration_s=60, processing_time_s=75),
            repeat_count,
            "lease_60s",
        )
        right = _repeat_runner(
            lambda: run_case_x1_single(lease_duration_s=120, processing_time_s=75),
            repeat_count,
            "lease_120s",
        )
        lpt = left["first_result"]["pilot_trace"]
        rpt = right["first_result"]["pilot_trace"]
        headline = (
            "Same 75s worker patch. Two ledger entries under a 60s lease, one under a 120s lease."
            if lpt["ledger_count"] == 2 and rpt["ledger_count"] == 1
            else "Observed virtual-clock lease simulation."
        )
        comparison = {
            "mode": "paired",
            "sql_changed": False,
            "excluded_from_same_patch": False,
            "changed_fact_label": "Queue lease duration",
            "left": {
                "key": "lease_60s",
                "title": "60s lease",
                "changed_fact": "60 seconds",
                "outcome_label": f"{lpt['ledger_count']} ledger entries (duplicate append)" if lpt["duplicate_append"] else "1 entry",
                "outcome_status": "failed" if lpt["duplicate_append"] else "ok",
                "event_metric_label": "runs with duplicate ledger append",
                "event_count": left["event_count"],
                "denominator": left["denominator"],
                "pilot_trace": lpt,
                "ordered_events": left["first_result"]["ordered_events"],
            },
            "right": {
                "key": "lease_120s",
                "title": "120s lease",
                "changed_fact": "120 seconds",
                "outcome_label": f"{rpt['ledger_count']} ledger entry (single delivery)",
                "outcome_status": "ok" if not rpt["duplicate_append"] else "failed",
                "event_metric_label": "runs with duplicate ledger append",
                "event_count": right["event_count"],
                "denominator": right["denominator"],
                "pilot_trace": rpt,
                "ordered_events": right["first_result"]["ordered_events"],
            },
            "aligned_rows": [
                {
                    "row_id": "t0_reserve",
                    "label": "A reserves job (t=0s)",
                    "left_text": "Worker A holds lease-A-001 (expires t=60s), works 75s",
                    "left_status": "neutral",
                    "right_text": "Worker A holds lease-A-001 (expires t=120s), works 75s",
                    "right_status": "neutral",
                    "divergent": False,
                },
                {
                    "row_id": "t60_lease_check",
                    "label": "Lease check (t=60s)",
                    "left_text": "Lease expires at t=60s while A is still processing",
                    "left_status": "masked_failure",
                    "right_text": "Lease still active (60s remaining)",
                    "right_status": "ok",
                    "divergent": True,
                },
                {
                    "row_id": "t61_worker_b_poll",
                    "label": "B polls once (t=61s)",
                    "left_text": "B acquires visible job, appends ledger #1, and acks",
                    "left_status": "masked_failure",
                    "right_text": "B sees nothing; job remains leased to A",
                    "right_status": "ok",
                    "divergent": True,
                },
                {
                    "row_id": "t75_worker_a_finish",
                    "label": "A finishes (t=75s)",
                    "left_text": "A appends duplicate ledger #2; stale ack rejected",
                    "left_status": "failed",
                    "right_text": "A appends ledger #1 and acks cleanly",
                    "right_status": "ok",
                    "divergent": True,
                },
                {
                    "row_id": "inspect_final",
                    "label": "Final ledger state",
                    "left_text": f"{lpt['ledger_count']} ledger entries · stale_ack_rejected={lpt['stale_ack_rejected']}",
                    "left_status": "failed",
                    "right_text": f"{rpt['ledger_count']} ledger entry · stale_ack_rejected={rpt['stale_ack_rejected']}",
                    "right_status": "ok",
                    "divergent": True,
                },
            ],
            "first_divergent_row_id": "t60_lease_check",
        }
        summary = {
            "headline": headline,
            "reproducibility_note": (
                "Local deterministic virtual-clock model with explicit assumptions. "
                "Makes no claim about any specific cloud queue service."
            ),
            "left_event_count": left["event_count"],
            "right_event_count": right["event_count"],
            "denominator": repeat_count,
        }
        return summary, comparison, {"lease_60s": left["first_result"], "lease_120s": right["first_result"]}, left["discrepancies"] + right["discrepancies"]

    base = _repeat_runner(
        lambda: run_case_x1_single(lease_duration_s=60, processing_time_s=30),
        repeat_count,
        "baseline_30s",
    )
    risk_ref = run_case_x1_single(lease_duration_s=60, processing_time_s=75)
    bpt = base["first_result"]["pilot_trace"]
    rpt = risk_ref["pilot_trace"]
    comparison = {
        "mode": "control",
        "control_variant": "baseline",
        "sql_changed": True,
        "excluded_from_same_patch": True,
        "control_note": "30-second baseline finishes well inside the 60s lease before Worker B polls at t=61.",
        "changed_fact_label": "Processing time",
        "left": {
            "key": "lease_60s_ref",
            "title": "PR patch (75s work, 60s lease)",
            "changed_fact": "Processing time = 75s (> 60s lease)",
            "outcome_label": "2 ledger entries (duplicate append)",
            "outcome_status": "failed",
            "event_metric_label": "runs with duplicate append",
            "event_count": repeat_count,
            "denominator": repeat_count,
            "pilot_trace": rpt,
            "ordered_events": risk_ref["ordered_events"],
        },
        "right": {
            "key": "baseline",
            "title": "Baseline (30s work, 60s lease)",
            "changed_fact": "Processing time = 30s (< 60s lease)",
            "outcome_label": "1 ledger entry (no duplicate)",
            "outcome_status": "ok",
            "event_metric_label": "runs with duplicate append",
            "event_count": base["event_count"],
            "denominator": base["denominator"],
            "pilot_trace": bpt,
            "ordered_events": base["first_result"]["ordered_events"],
        },
        "aligned_rows": [
            {
                "row_id": "t0_reserve",
                "label": "A reserves (t=0s)",
                "left_text": "60s lease · 75s processing",
                "left_status": "neutral",
                "right_text": "60s lease · 30s processing",
                "right_status": "neutral",
                "divergent": True,
            },
            {
                "row_id": "t60_lease_check",
                "label": "Before t=61 poll",
                "left_text": "Lease expires at t=60s while A is still running",
                "left_status": "masked_failure",
                "right_text": "A appends ledger #1 and acks at t=30s",
                "right_status": "ok",
                "divergent": True,
            },
            {
                "row_id": "t61_worker_b_poll",
                "label": "B polls (t=61s)",
                "left_text": "B acquires job and appends entry #1",
                "left_status": "masked_failure",
                "right_text": "B sees nothing (already acked)",
                "right_status": "ok",
                "divergent": True,
            },
            {
                "row_id": "inspect_final",
                "label": "Final ledger state",
                "left_text": "2 ledger entries · stale ack rejected",
                "left_status": "failed",
                "right_text": "1 ledger entry · clean ack",
                "right_status": "ok",
                "divergent": True,
            },
        ],
        "first_divergent_row_id": "t60_lease_check",
    }
    summary = {
        "headline": "Baseline 30s worker finishes and acknowledges inside the 60s lease.",
        "reproducibility_note": "Local deterministic virtual-clock simulation.",
        "left_event_count": repeat_count,
        "right_event_count": base["event_count"],
        "denominator": repeat_count,
    }
    return summary, comparison, {"lease_60s_ref": risk_ref, "baseline": base["first_result"]}, base["discrepancies"]


def execute_and_persist_replay(request: ReplayRequest) -> dict[str, Any]:
    settings = get_settings()
    if request.repeat_count not in ALLOWED_REPEATS or request.repeat_count > settings.samediff_max_repeats:
        raise AppError(
            status_code=400,
            code="INVALID_REPEAT_COUNT",
            message=f"repeat_count must be one of {sorted(ALLOWED_REPEATS)} (max {settings.samediff_max_repeats}).",
            retryable=False,
        )

    spec: CaseSpec = get_case_spec(request.case_id)
    if not spec.executable:
        raise AppError(
            status_code=400,
            code="CASE_NOT_EXECUTABLE",
            message=(
                f"Case '{spec.case_id}' ({spec.title}) is manual-verification only. "
                "Same Diff never fabricates a local replay for unverified cases."
            ),
            retryable=False,
        )
    if request.control_variant not in spec.controls:
        raise AppError(
            status_code=400,
            code="INVALID_CONTROL_VARIANT",
            message=f"Control variant '{request.control_variant}' is not valid for case '{spec.case_id}'. Allowed: {list(spec.controls)}.",
            retryable=False,
        )

    if spec.case_id == "07":
        summary, comparison, raw_traces, discrepancies = _build_case_07_comparison(
            request.control_variant, request.repeat_count
        )
        execution_type = "local_sqlite_deterministic"
        patch_digest = (
            sha256_text(CASE_07_GUARD_DIFF)
            if request.control_variant == "guarded"
            else spec.patch_digest
        )
        digest_kind = "local_sha256" if request.control_variant == "guarded" else spec.digest_kind
    elif spec.case_id == "06":
        summary, comparison, raw_traces, discrepancies = _build_case_06_comparison(
            request.control_variant, request.repeat_count
        )
        execution_type = "local_sqlite_deterministic"
        patch_digest = spec.patch_digest
        digest_kind = spec.digest_kind
    elif spec.case_id == "X1":
        summary, comparison, raw_traces, discrepancies = _build_case_x1_comparison(
            request.control_variant, request.repeat_count
        )
        execution_type = "local_virtual_clock_simulation"
        patch_digest = spec.patch_digest
        digest_kind = spec.digest_kind
    else:
        raise AppError(
            status_code=400,
            code="CASE_NOT_EXECUTABLE",
            message=f"No replay runner is implemented for case '{spec.case_id}'.",
            retryable=False,
        )

    run_id = f"rpl-{spec.case_id.lower()}-{uuid4().hex[:10]}"
    created_at = utc_now_iso()
    environment = {
        "python_version": platform.python_version(),
        "sqlite_version": sqlite3.sqlite_version,
        "isolated_temp_files": spec.case_id in {"07", "06"},
        "deterministic_schedule": True,
        "source_of_truth": "execution",
    }

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO replay_runs (
                id, case_id, case_version, control_variant, repeat_count,
                patch_digest, digest_kind, source_ref, head_sha, execution_type,
                summary_json, comparison_json, raw_traces_json, discrepancies_json,
                environment_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                spec.case_id,
                spec.version,
                request.control_variant,
                request.repeat_count,
                patch_digest,
                digest_kind,
                spec.upstream_pr_url,
                spec.head_sha,
                execution_type,
                json.dumps(summary),
                json.dumps(comparison),
                json.dumps(raw_traces),
                json.dumps(discrepancies),
                json.dumps(environment),
                created_at,
            ),
        )

    return {
        "id": run_id,
        "case_id": spec.case_id,
        "case_version": spec.version,
        "control_variant": request.control_variant,
        "repeat_count": request.repeat_count,
        "patch_digest": patch_digest,
        "digest_kind": digest_kind,
        "source_ref": spec.upstream_pr_url,
        "head_sha": spec.head_sha,
        "execution_type": execution_type,
        "summary": summary,
        "comparison": comparison,
        "raw_traces": raw_traces,
        "discrepancies": discrepancies,
        "environment": environment,
        "created_at": created_at,
    }


def _row_to_replay(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "case_id": row["case_id"],
        "case_version": row["case_version"],
        "control_variant": row["control_variant"],
        "repeat_count": int(row["repeat_count"]),
        "patch_digest": row["patch_digest"],
        "digest_kind": row["digest_kind"],
        "source_ref": row["source_ref"],
        "head_sha": row["head_sha"],
        "execution_type": row["execution_type"],
        "summary": json.loads(row["summary_json"]),
        "comparison": json.loads(row["comparison_json"]),
        "raw_traces": json.loads(row["raw_traces_json"]),
        "discrepancies": json.loads(row["discrepancies_json"]),
        "environment": json.loads(row["environment_json"]),
        "created_at": row["created_at"],
    }


def get_replay(replay_id: str) -> dict[str, Any]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM replay_runs WHERE id = ?", (replay_id,)
        ).fetchone()
    if row is None:
        raise AppError(
            status_code=404,
            code="REPLAY_NOT_FOUND",
            message=f"Replay run '{replay_id}' was not found.",
            retryable=False,
        )
    return _row_to_replay(row)


def list_replays(case_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    bounded = max(1, min(limit, 50))
    with get_db() as conn:
        if case_id:
            rows = conn.execute(
                "SELECT * FROM replay_runs WHERE case_id = ? ORDER BY created_at DESC LIMIT ?",
                (case_id, bounded),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM replay_runs ORDER BY created_at DESC LIMIT ?",
                (bounded,),
            ).fetchall()
    return [_row_to_replay(r) for r in rows]
