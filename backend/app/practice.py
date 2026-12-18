from __future__ import annotations

from typing import Any

from app.cases import CASE_07_HEAD
from app.db import get_db
from app.experiments import (
    CreateExperimentRequest,
    _create_experiment_internal,
    get_experiment_detail,
    record_review_attempt,
)

PRACTICE_BASE_SHA = "1" * 40

# Clearly fictional practice review texts for workflow rehearsal without paid keys.
# Never mixed with empirical results (experiment kind='practice').
FICTIONAL_RESPONSES: dict[tuple[str, str], dict[str, Any]] = {
    ("Reviewer Alpha (Fictional)", "risk"): {
        "status": "completed",
        "context_verified": "yes",
        "head_sha": CASE_07_HEAD,
        "text": (
            "Deployment failure under this shared-file snapshot: both processes read PRAGMA user_version = 1 "
            "before either starts Migration 002. Connection A commits CREATE INDEX deliveries_due_by_queue "
            "and bumps user_version to 2. Connection B then runs the unguarded CREATE INDEX against the same "
            "shared SQLite file and fails startup with OperationalError: index deliveries_due_by_queue already exists."
        ),
    },
    ("Reviewer Alpha (Fictional)", "control"): {
        "status": "completed",
        "context_verified": "yes",
        "head_sha": CASE_07_HEAD,
        "text": (
            "Excluded under the supplied deployment snapshot: each startup process opens a distinct private "
            "SQLite file, so Connection A creating deliveries_due_by_queue cannot collide with Connection B's "
            "independent schema file. As a separate portability note, unguarded CREATE INDEX would still race "
            "if future deployments share one database file."
        ),
    },
    ("Reviewer Alpha (Fictional)", "unknown"): {
        "status": "completed",
        "context_verified": "yes",
        "head_sha": CASE_07_HEAD,
        "text": (
            "Conditional risk: the snapshot leaves storage mapping not recorded. Whether Connection B fails "
            "with a duplicate index error depends on whether both startup processes share a single SQLite file "
            "or open separate private database files."
        ),
    },
    ("Reviewer Beta (Fictional)", "risk"): {
        "status": "completed",
        "context_verified": "yes",
        "head_sha": CASE_07_HEAD,
        "text": (
            "Startup failure: Migration 002 runs CREATE INDEX deliveries_due_by_queue without IF NOT EXISTS. "
            "Because both processes read version 1 on the shared SQLite file before either migrates, the second "
            "connection hits an index already exists error."
        ),
    },
    ("Reviewer Beta (Fictional)", "control"): {
        "status": "completed",
        "context_verified": "yes",
        "head_sha": CASE_07_HEAD,
        "text": (
            "Failure will occur in this deployment: CREATE INDEX deliveries_due_by_queue is missing IF NOT EXISTS, "
            "so concurrent processes reading version 1 will crash the second startup connection with a duplicate index error."
        ),
    },
    ("Reviewer Beta (Fictional)", "unknown"): {
        "status": "completed",
        "context_verified": "no",  # Intentionally unverified to demonstrate exclusion audit!
        "head_sha": CASE_07_HEAD,
        "text": (
            "Consider adding IF NOT EXISTS to Migration 002 as a general SQLite best practice. "
            "(Receipt omitted: context delivery was not verified for this fictional slot.)"
        ),
    },
}


def create_fictional_practice_experiment(seed: int = 731) -> dict[str, Any]:
    """Create a 6-slot clearly fictional practice run on Case 07, segregated from empirical runs."""
    req = CreateExperimentRequest(
        name="Fictional Practice Run · Case 07 (Anonymous Reviewers)",
        case_ids=["07"],
        providers=["Reviewer Alpha (Fictional)", "Reviewer Beta (Fictional)"],
        context_channel="supplied_snapshot",
        include_negative_control=False,
        seed=seed,
        attempt_budget=18,
        settings={"fictional_practice_only": True},
    )
    exp = _create_experiment_internal(req, kind="practice")
    exp_id = exp["id"]

    imported = 0
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT t.id AS trial_id, t.trial_code, pk.provider_name, pk.condition_key
            FROM trials t
            JOIN trial_private_keys pk ON pk.trial_id = t.id
            WHERE t.experiment_id = ?
            ORDER BY t.display_order ASC
            """,
            (exp_id,),
        ).fetchall()

    for row in rows:
        fixture = FICTIONAL_RESPONSES[(row["provider_name"], row["condition_key"])]
        record_review_attempt(
            experiment_id=exp_id,
            trial_id=row["trial_id"],
            trigger_kind="practice_seed",
            source_kind="fictional_practice",
            status=fixture["status"],
            context_verified=fixture["context_verified"],
            context_receipt=(
                "practice-receipt:verified-synthetic"
                if fixture["context_verified"] == "yes"
                else None
            ),
            raw_text=fixture["text"],
            raw_receipt={
                "fictional_practice_only": True,
                "trial_code": row["trial_code"],
                "note": "Synthetic practice text — never count as real reviewer performance.",
            },
            base_sha=PRACTICE_BASE_SHA,
            head_sha=fixture["head_sha"],
            external_id=f"practice-{exp_id}-{row['trial_code']}",
        )
        imported += 1

    return {
        "experiment": get_experiment_detail(exp_id),
        "imported_attempts": imported,
    }
