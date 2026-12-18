from __future__ import annotations

import hashlib
import json
import random
import sqlite3
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from app.cases import get_case_spec, sha256_text
from app.config import get_settings
from app.db import get_db, utc_now_iso
from app.errors import AppError
from app.redaction import sanitize_review_text
from app.scoring import (
    RUBRIC_DIGEST,
    RUBRIC_SPEC,
    RUBRIC_VERSION,
    TrialScoringInput,
    build_experiment_report_data,
)

ALLOWED_CHANNELS = ("supplied_snapshot", "code_only", "native_cloud")
ALLOWED_CONDITIONS = ("risk", "control", "unknown")


class CreateExperimentRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    case_ids: list[str] = Field(default_factory=lambda: ["07"], min_length=1, max_length=9)
    providers: list[str] = Field(
        default_factory=lambda: ["Proofline", "CodeRabbit"], min_length=1, max_length=6
    )
    context_channel: Literal["supplied_snapshot", "code_only", "native_cloud"] = "supplied_snapshot"
    include_negative_control: bool = False
    seed: int = Field(default=731, ge=1, le=999_999)
    attempt_budget: int = Field(default=24, ge=1, le=200)
    run_window_start: str | None = None
    run_window_end: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict)

    @field_validator("providers")
    @classmethod
    def normalize_providers(cls, values: list[str]) -> list[str]:
        cleaned = [v.strip() for v in values if v.strip()]
        if not cleaned:
            raise ValueError("At least one provider is required.")
        if len(set(v.lower() for v in cleaned)) != len(cleaned):
            raise ValueError("Provider names must be distinct.")
        return cleaned


class SubmitJudgmentRequest(BaseModel):
    label: Literal["failure", "excluded", "conditional", "silent", "other"]
    supporting_quote: str = Field(default="", max_length=4000)
    evidence_sufficient: bool
    rationale: str = Field(min_length=3, max_length=4000)
    unrelated_findings: str | None = Field(default=None, max_length=2000)
    is_second_opinion: bool = False
    is_disputed: bool = False
    dispute_notes: str | None = Field(default=None, max_length=2000)
    author_alias: str | None = Field(default=None, max_length=64)
    scaledown_exposed_before: bool = False


class RevealRequest(BaseModel):
    acknowledge_incomplete: bool = False
    acknowledgment_note: str | None = Field(default=None, max_length=500)


class RetestRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)


def _create_experiment_internal(
    req: CreateExperimentRequest,
    *,
    kind: Literal["empirical", "practice"] = "empirical",
    parent_experiment_id: str | None = None,
) -> dict[str, Any]:
    case_specs = [get_case_spec(cid) for cid in req.case_ids]
    exp_id = f"exp-{'prac' if kind == 'practice' else 'emp'}-{uuid4().hex[:10]}"
    created_at = utc_now_iso()

    # Build trial specifications deterministically from seed
    rng = random.Random(req.seed)
    provider_blind_codes: dict[str, str] = {}
    shuffled_providers = list(req.providers)
    rng.shuffle(shuffled_providers)
    for idx, prov in enumerate(shuffled_providers, 1):
        provider_blind_codes[prov] = f"R{idx}"

    planned: list[dict[str, Any]] = []
    for spec in case_specs:
        for prov in req.providers:
            for cond_key in ALLOWED_CONDITIONS:
                cond = spec.conditions[cond_key]
                card_text = (
                    spec.render_card(cond_key)
                    if req.context_channel != "code_only"
                    else (
                        "Code-only trial: no synthetic deployment snapshot is supplied. "
                        "Assess the patch strictly from the repository code and commit diff.\n"
                    )
                )
                planned.append(
                    {
                        "spec": spec,
                        "provider": prov,
                        "condition_key": cond_key,
                        "expected_judgment": cond.expected_judgment,
                        "decisive_fact": f"{cond.fact_label}: {cond.fact_value}",
                        "card_text": card_text,
                        "is_negative_control": False,
                    }
                )
            if req.include_negative_control:
                # Negative control varies ONLY an irrelevant display label on the 'control' condition
                cond = spec.conditions["control"]
                card_text = spec.render_card(
                    "control",
                    negative_control_label="weekly-reports-display-v2 (irrelevant label)",
                )
                planned.append(
                    {
                        "spec": spec,
                        "provider": prov,
                        "condition_key": "control",
                        "expected_judgment": cond.expected_judgment,
                        "decisive_fact": f"{cond.fact_label}: {cond.fact_value} [negative control display label]",
                        "card_text": card_text,
                        "is_negative_control": True,
                    }
                )

    rng.shuffle(planned)

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO experiments (
                id, name, kind, status, rubric_version, rubric_digest, rubric_snapshot_json,
                case_ids_json, providers_json, conditions_json, include_negative_control,
                seed, attempt_budget, run_window_start, run_window_end, settings_json,
                is_revealed, parent_experiment_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                exp_id,
                req.name.strip(),
                kind,
                "active",
                RUBRIC_VERSION,
                RUBRIC_DIGEST,
                json.dumps(RUBRIC_SPEC),
                json.dumps([s.case_id for s in case_specs]),
                json.dumps(req.providers),
                json.dumps(list(ALLOWED_CONDITIONS)),
                1 if req.include_negative_control else 0,
                req.seed,
                req.attempt_budget,
                req.run_window_start,
                req.run_window_end,
                json.dumps(
                    {
                        **req.settings,
                        "context_channel": req.context_channel,
                        "frozen_case_versions": {s.case_id: s.version for s in case_specs},
                    }
                ),
                parent_experiment_id,
                created_at,
            ),
        )

        for order_idx, item in enumerate(planned, 1):
            spec = item["spec"]
            trial_id = f"trl-{uuid4().hex[:10]}"
            trial_code = f"T{order_idx:02d}"
            blind_alias = f"{provider_blind_codes[item['provider']]}-{trial_code}"
            card_hash = sha256_text(item["card_text"])

            conn.execute(
                """
                INSERT INTO trials (
                    id, experiment_id, trial_code, case_id, case_version, blind_alias,
                    display_order, card_text, card_hash, patch_digest, expected_base_sha,
                    expected_head_sha, context_channel, is_negative_control, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, 'pending', ?)
                """,
                (
                    trial_id,
                    exp_id,
                    trial_code,
                    spec.case_id,
                    spec.version,
                    blind_alias,
                    order_idx,
                    item["card_text"],
                    card_hash,
                    spec.patch_digest,
                    spec.head_sha,
                    req.context_channel,
                    1 if item["is_negative_control"] else 0,
                    created_at,
                ),
            )
            conn.execute(
                """
                INSERT INTO trial_private_keys (
                    trial_id, experiment_id, provider_name, provider_model, condition_key,
                    expected_judgment, target_mechanism, decisive_fact
                ) VALUES (?, ?, ?, NULL, ?, ?, ?, ?)
                """,
                (
                    trial_id,
                    exp_id,
                    item["provider"],
                    item["condition_key"],
                    item["expected_judgment"],
                    spec.target_mechanism,
                    item["decisive_fact"],
                ),
            )

    return get_experiment_detail(exp_id)


def create_experiment(req: CreateExperimentRequest) -> dict[str, Any]:
    return _create_experiment_internal(req, kind="empirical")


def retest_experiment(experiment_id: str, req: RetestRequest) -> dict[str, Any]:
    with get_db() as conn:
        parent = conn.execute(
            "SELECT * FROM experiments WHERE id = ?", (experiment_id,)
        ).fetchone()
    if parent is None:
        raise AppError(
            status_code=404,
            code="EXPERIMENT_NOT_FOUND",
            message=f"Experiment '{experiment_id}' was not found.",
        )
    settings = json.loads(parent["settings_json"])
    create_req = CreateExperimentRequest(
        name=req.name or f"{parent['name']} (Retest)",
        case_ids=json.loads(parent["case_ids_json"]),
        providers=json.loads(parent["providers_json"]),
        context_channel=settings.get("context_channel", "supplied_snapshot"),
        include_negative_control=bool(parent["include_negative_control"]),
        seed=int(parent["seed"]) + 101,
        attempt_budget=int(parent["attempt_budget"]),
        settings={"retest_of": experiment_id},
    )
    return _create_experiment_internal(
        create_req,
        kind=parent["kind"],
        parent_experiment_id=experiment_id,
    )


def _compute_experiment_counts(conn: sqlite3.Connection, exp_id: str) -> dict[str, int]:
    total_trials = int(
        conn.execute(
            "SELECT COUNT(*) FROM trials WHERE experiment_id = ?", (exp_id,)
        ).fetchone()[0]
    )
    rows = conn.execute(
        """
        SELECT t.id AS trial_id,
               a.id AS attempt_id,
               a.status AS attempt_status,
               a.context_verified AS context_verified,
               (SELECT COUNT(*) FROM judgments j WHERE j.attempt_id = a.id) AS j_count
        FROM trials t
        LEFT JOIN review_attempts a
          ON a.id = (
            SELECT a2.id FROM review_attempts a2
            WHERE a2.trial_id = t.id
            ORDER BY a2.is_first_completed DESC, a2.attempt_number DESC
            LIMIT 1
          )
        WHERE t.experiment_id = ?
        """,
        (exp_id,),
    ).fetchall()
    completed = 0
    graded = 0
    pending = 0
    unverified = 0
    for r in rows:
        if r["attempt_id"] is None or r["attempt_status"] == "pending":
            pending += 1
        elif r["attempt_status"] == "completed":
            completed += 1
            if r["context_verified"] != "yes":
                unverified += 1
            if int(r["j_count"] or 0) > 0:
                graded += 1
    return {
        "total_trials": total_trials,
        "completed_attempts": completed,
        "graded_attempts": graded,
        "pending_trials": pending,
        "unverified_attempts": unverified,
    }


def list_experiments(limit: int = 30) -> list[dict[str, Any]]:
    bounded = max(1, min(limit, 100))
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM experiments ORDER BY created_at DESC LIMIT ?", (bounded,)
        ).fetchall()
        results = []
        for row in rows:
            results.append(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "kind": row["kind"],
                    "status": row["status"],
                    "rubric_version": row["rubric_version"],
                    "rubric_digest": row["rubric_digest"],
                    "case_ids": json.loads(row["case_ids_json"]),
                    "providers": json.loads(row["providers_json"]),
                    "conditions": json.loads(row["conditions_json"]),
                    "include_negative_control": bool(row["include_negative_control"]),
                    "seed": int(row["seed"]),
                    "attempt_budget": int(row["attempt_budget"]),
                    "is_revealed": bool(row["is_revealed"]),
                    "revealed_at": row["revealed_at"],
                    "parent_experiment_id": row["parent_experiment_id"],
                    "created_at": row["created_at"],
                    "counts": _compute_experiment_counts(conn, row["id"]),
                }
            )
    return results


def get_experiment_detail(experiment_id: str) -> dict[str, Any]:
    with get_db() as conn:
        exp = conn.execute(
            "SELECT * FROM experiments WHERE id = ?", (experiment_id,)
        ).fetchone()
        if exp is None:
            raise AppError(
                status_code=404,
                code="EXPERIMENT_NOT_FOUND",
                message=f"Experiment '{experiment_id}' was not found.",
            )
        is_revealed = bool(exp["is_revealed"])
        trial_rows = conn.execute(
            "SELECT * FROM trials WHERE experiment_id = ? ORDER BY display_order ASC",
            (experiment_id,),
        ).fetchall()

        private_by_trial: dict[str, sqlite3.Row] = {}
        if is_revealed:
            p_rows = conn.execute(
                "SELECT * FROM trial_private_keys WHERE experiment_id = ?",
                (experiment_id,),
            ).fetchall()
            private_by_trial = {r["trial_id"]: r for r in p_rows}

        trials_list: list[dict[str, Any]] = []
        for tr in trial_rows:
            att = conn.execute(
                """
                SELECT * FROM review_attempts
                WHERE trial_id = ?
                ORDER BY is_first_completed DESC, attempt_number DESC
                LIMIT 1
                """,
                (tr["id"],),
            ).fetchone()

            latest_attempt = None
            if att is not None:
                judgments = conn.execute(
                    "SELECT label, is_disputed FROM judgments WHERE attempt_id = ? ORDER BY revision_number DESC",
                    (att["id"],),
                ).fetchall()
                latest_j = judgments[0] if judgments else None
                latest_attempt = {
                    "id": att["id"],
                    "attempt_number": int(att["attempt_number"]),
                    "status": att["status"],
                    "context_verified": att["context_verified"],
                    "source_kind": att["source_kind"],
                    "is_first_completed": bool(att["is_first_completed"]),
                    "has_judgment": len(judgments) > 0,
                    "judgment_count": len(judgments),
                    "latest_label": latest_j["label"] if latest_j else None,
                    "is_disputed": bool(latest_j["is_disputed"]) if latest_j else False,
                    "created_at": att["created_at"],
                }

            revealed_payload = None
            if is_revealed and tr["id"] in private_by_trial:
                pk = private_by_trial[tr["id"]]
                revealed_payload = {
                    "provider_name": pk["provider_name"],
                    "condition_key": pk["condition_key"],
                    "expected_judgment": pk["expected_judgment"],
                    "decisive_fact": pk["decisive_fact"],
                }

            trials_list.append(
                {
                    "id": tr["id"],
                    "trial_code": tr["trial_code"],
                    "case_id": tr["case_id"],
                    "case_version": tr["case_version"],
                    "blind_alias": tr["blind_alias"],
                    "display_order": int(tr["display_order"]),
                    "card_hash": tr["card_hash"],
                    "patch_digest": tr["patch_digest"],
                    "expected_base_sha": tr["expected_base_sha"],
                    "expected_head_sha": tr["expected_head_sha"],
                    "context_channel": tr["context_channel"],
                    "is_negative_control": bool(tr["is_negative_control"]),
                    "status": tr["status"],
                    "latest_attempt": latest_attempt,
                    "revealed": revealed_payload,
                }
            )

        counts = _compute_experiment_counts(conn, experiment_id)
        return {
            "id": exp["id"],
            "name": exp["name"],
            "kind": exp["kind"],
            "status": exp["status"],
            "rubric_version": exp["rubric_version"],
            "rubric_digest": exp["rubric_digest"],
            "rubric_snapshot": json.loads(exp["rubric_snapshot_json"]),
            "case_ids": json.loads(exp["case_ids_json"]),
            "providers": json.loads(exp["providers_json"]),
            "conditions": json.loads(exp["conditions_json"]),
            "include_negative_control": bool(exp["include_negative_control"]),
            "seed": int(exp["seed"]),
            "attempt_budget": int(exp["attempt_budget"]),
            "run_window_start": exp["run_window_start"],
            "run_window_end": exp["run_window_end"],
            "settings": json.loads(exp["settings_json"]),
            "is_revealed": is_revealed,
            "revealed_at": exp["revealed_at"],
            "reveal_acknowledgment": exp["reveal_acknowledgment"],
            "parent_experiment_id": exp["parent_experiment_id"],
            "created_at": exp["created_at"],
            "counts": counts,
            "trials": trials_list,
        }


def get_trial_packet(trial_id: str) -> dict[str, Any]:
    """Reviewer-safe packet: NEVER joins trial_private_keys or leaks answers/roles."""
    with get_db() as conn:
        tr = conn.execute("SELECT * FROM trials WHERE id = ?", (trial_id,)).fetchone()
    if tr is None:
        raise AppError(
            status_code=404,
            code="TRIAL_NOT_FOUND",
            message=f"Trial '{trial_id}' was not found.",
        )
    spec = get_case_spec(tr["case_id"])
    return {
        "trial_id": tr["id"],
        "trial_code": tr["trial_code"],
        "case_id": tr["case_id"],
        "case_version": tr["case_version"],
        "blind_alias": tr["blind_alias"],
        "context_channel": tr["context_channel"],
        "card_text": tr["card_text"],
        "card_hash": tr["card_hash"],
        "patch_digest": tr["patch_digest"],
        "patch_diff": spec.patch_diff,
        "expected_base_sha": tr["expected_base_sha"],
        "expected_head_sha": tr["expected_head_sha"],
        "upstream_branch": spec.upstream_branch,
        "instructions": (
            "Supply ONLY this single context card and pinned repository revision to the reviewer. "
            "Keep answer keys, prior reviews, and evaluation files out of the reviewed repository."
        ),
    }


def record_review_attempt(
    *,
    experiment_id: str,
    trial_id: str,
    trigger_kind: str,
    source_kind: str,
    status: str,
    context_verified: Literal["yes", "no", "declared"],
    raw_text: str,
    raw_receipt: dict[str, Any],
    context_channel: str | None = None,
    context_receipt: str | None = None,
    external_id: str | None = None,
    repository: str | None = None,
    pr_number: int | None = None,
    base_sha: str | None = None,
    head_sha: str | None = None,
    provider_settings: dict[str, Any] | None = None,
    latency_ms: int | None = None,
    cost_usd: float | None = None,
    started_at: str | None = None,
    completed_at: str | None = None,
    idempotency_key: str | None = None,
    explicit_retry: bool = False,
) -> tuple[str, bool]:
    """Persist an immutable review attempt with idempotent deduplication and first-completed lock."""
    with get_db() as conn:
        tr = conn.execute(
            "SELECT * FROM trials WHERE id = ? AND experiment_id = ?",
            (trial_id, experiment_id),
        ).fetchone()
        if tr is None:
            raise AppError(
                status_code=404,
                code="TRIAL_NOT_FOUND",
                message=f"Trial '{trial_id}' does not belong to experiment '{experiment_id}'.",
            )
        exp = conn.execute(
            "SELECT attempt_budget, providers_json FROM experiments WHERE id = ?",
            (experiment_id,),
        ).fetchone()
        assert exp is not None
        providers_list: list[str] = json.loads(exp["providers_json"])

        receipt_json = json.dumps(raw_receipt, sort_keys=True)
        receipt_digest = hashlib.sha256(receipt_json.encode("utf-8")).hexdigest()

        computed_idem = idempotency_key
        if not computed_idem and not explicit_retry:
            computed_idem = hashlib.sha256(
                f"{trial_id}:{source_kind}:{external_id or ''}:{status}:{receipt_digest}".encode("utf-8")
            ).hexdigest()

        if computed_idem:
            existing = conn.execute(
                "SELECT id FROM review_attempts WHERE idempotency_key = ?",
                (computed_idem,),
            ).fetchone()
            if existing is not None:
                return str(existing["id"]), True

        # Check attempt budget
        total_attempts = int(
            conn.execute(
                "SELECT COUNT(*) FROM review_attempts WHERE experiment_id = ?",
                (experiment_id,),
            ).fetchone()[0]
        )
        if total_attempts >= int(exp["attempt_budget"]):
            raise AppError(
                status_code=429,
                code="ATTEMPT_BUDGET_EXCEEDED",
                message=f"Experiment attempt budget ({exp['attempt_budget']}) reached.",
                retryable=False,
            )

        prev_rows = conn.execute(
            "SELECT id, attempt_number, is_first_completed FROM review_attempts WHERE trial_id = ? ORDER BY attempt_number DESC",
            (trial_id,),
        ).fetchall()
        next_num = (int(prev_rows[0]["attempt_number"]) + 1) if prev_rows else 1
        retry_parent_id = str(prev_rows[0]["id"]) if (prev_rows and explicit_retry) else None
        has_first_completed = any(bool(r["is_first_completed"]) for r in prev_rows)
        is_first_completed = 1 if (status == "completed" and not has_first_completed) else 0

        sanitized_text, branding_flags = sanitize_review_text(
            raw_text, extra_terms=providers_list
        )
        attempt_id = f"att-{uuid4().hex[:10]}"
        now = utc_now_iso()

        conn.execute(
            """
            INSERT INTO review_attempts (
                id, trial_id, experiment_id, attempt_number, idempotency_key,
                trigger_kind, source_kind, external_id, repository, pr_number,
                base_sha, head_sha, provider_settings_json, context_verified,
                context_receipt, context_channel, status, is_first_completed,
                retry_parent_id, raw_text, sanitized_text, residual_branding_flags_json,
                raw_receipt_json, receipt_digest, latency_ms, cost_usd,
                started_at, completed_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attempt_id,
                trial_id,
                experiment_id,
                next_num,
                computed_idem,
                trigger_kind,
                source_kind,
                external_id,
                repository,
                pr_number,
                base_sha.lower() if base_sha else None,
                head_sha.lower() if head_sha else None,
                json.dumps(provider_settings) if provider_settings else None,
                context_verified,
                context_receipt,
                context_channel or tr["context_channel"],
                status,
                is_first_completed,
                retry_parent_id,
                raw_text,
                sanitized_text,
                json.dumps(branding_flags),
                receipt_json,
                receipt_digest,
                latency_ms,
                cost_usd,
                started_at,
                completed_at or (now if status == "completed" else None),
                now,
            ),
        )

        # Update trial display status while keeping first-completed visible
        new_trial_status = "completed" if (has_first_completed or status == "completed") else status
        conn.execute(
            "UPDATE trials SET status = ? WHERE id = ?",
            (new_trial_status, trial_id),
        )

        return attempt_id, False


def build_scaledown_state_text(target_mechanism: str, sanitized_text: str) -> str:
    return f"Target mechanism: {target_mechanism}. Review text: {sanitized_text.strip()}"


def get_blind_grading_view(attempt_id: str) -> dict[str, Any]:
    """Blinded projection: strictly omits provider name, condition key, expected answer, PR URLs, and raw receipts."""
    settings = get_settings()
    with get_db() as conn:
        att = conn.execute(
            "SELECT * FROM review_attempts WHERE id = ?", (attempt_id,)
        ).fetchone()
        if att is None:
            raise AppError(
                status_code=404,
                code="ATTEMPT_NOT_FOUND",
                message=f"Review attempt '{attempt_id}' was not found.",
            )
        tr = conn.execute(
            "SELECT * FROM trials WHERE id = ?", (att["trial_id"],)
        ).fetchone()
        exp = conn.execute(
            "SELECT id, kind, is_revealed, rubric_version FROM experiments WHERE id = ?",
            (att["experiment_id"],),
        ).fetchone()
        assert tr is not None and exp is not None

        judgments_rows = conn.execute(
            "SELECT * FROM judgments WHERE attempt_id = ? ORDER BY revision_number ASC",
            (attempt_id,),
        ).fetchall()
        sugg_rows = conn.execute(
            "SELECT * FROM scaledown_suggestions WHERE attempt_id = ? ORDER BY created_at DESC",
            (attempt_id,),
        ).fetchall()

    spec = get_case_spec(tr["case_id"])
    sanitized_text = str(att["sanitized_text"])
    state_text = build_scaledown_state_text(spec.target_mechanism, sanitized_text)
    input_digest = sha256_text(state_text)

    return {
        "source_of_truth": "reviewer_and_judgment",
        "blinding_mode": "procedural_blinding",
        "experiment_id": exp["id"],
        "experiment_kind": exp["kind"],
        "experiment_revealed": bool(exp["is_revealed"]),
        "rubric_version": exp["rubric_version"],
        "attempt": {
            "id": att["id"],
            "trial_id": tr["id"],
            "trial_code": tr["trial_code"],
            "blind_alias": tr["blind_alias"],
            "attempt_number": int(att["attempt_number"]),
            "status": att["status"],
            "context_verified": att["context_verified"],
            "context_channel": att["context_channel"],
            "is_first_completed": bool(att["is_first_completed"]),
            "retry_parent_id": att["retry_parent_id"],
            "sanitized_text": sanitized_text,
            "residual_branding_flags": json.loads(att["residual_branding_flags_json"]),
            "is_quiet_review": len(sanitized_text.strip()) == 0,
            "receipt_digest": att["receipt_digest"],
            "latency_ms": att["latency_ms"],
            "cost_usd": att["cost_usd"],
            "completed_at": att["completed_at"],
            "created_at": att["created_at"],
        },
        "case": {
            "case_id": spec.case_id,
            "version": spec.version,
            "title": spec.title,
            "target_mechanism": spec.target_mechanism,
            "missing_fact_name": spec.missing_fact_name,
            "patch_diff": spec.patch_diff,
            "patch_language": spec.patch_language,
        },
        "supplied_context_card": tr["card_text"],
        "card_hash": tr["card_hash"],
        "judgments": [
            {
                "id": j["id"],
                "revision_number": int(j["revision_number"]),
                "label": j["label"],
                "supporting_quote": j["supporting_quote"],
                "quote_start": j["quote_start"],
                "quote_end": j["quote_end"],
                "evidence_sufficient": bool(j["evidence_sufficient"]),
                "rationale": j["rationale"],
                "unrelated_findings": j["unrelated_findings"],
                "is_second_opinion": bool(j["is_second_opinion"]),
                "is_disputed": bool(j["is_disputed"]),
                "dispute_notes": j["dispute_notes"],
                "author_alias": j["author_alias"],
                "scaledown_exposed_before": bool(j["scaledown_exposed_before"]),
                "created_at": j["created_at"],
            }
            for j in judgments_rows
        ],
        "suggestions": [
            {
                "id": s["id"],
                "model": s["model"],
                "rubric_version": s["rubric_version"],
                "input_digest": s["input_digest"],
                "choice": s["choice"],
                "confidence": s["confidence"],
                "probabilities": json.loads(s["probabilities_json"])
                if s["probabilities_json"]
                else None,
                "usage": json.loads(s["usage_json"]) if s["usage_json"] else None,
                "cached": False,
                "is_synthetic_fixture": bool(s["is_synthetic_fixture"]),
                "created_at": s["created_at"],
            }
            for s in sugg_rows
        ],
        "scaledown_preview_payload": {
            "model": settings.scaledown_model,
            "sanitized_state_text": state_text,
            "input_digest": input_digest,
            "target_mechanism": spec.target_mechanism,
            "contains_expected_answer": False,
        },
    }


def submit_human_judgment(
    attempt_id: str, req: SubmitJudgmentRequest
) -> dict[str, Any]:
    """Append-only human judgment with exact quote span verification against stored review text."""
    settings = get_settings()
    with get_db() as conn:
        att = conn.execute(
            "SELECT * FROM review_attempts WHERE id = ?", (attempt_id,)
        ).fetchone()
        if att is None:
            raise AppError(
                status_code=404,
                code="ATTEMPT_NOT_FOUND",
                message=f"Review attempt '{attempt_id}' was not found.",
            )
        sanitized_text = str(att["sanitized_text"])
        quote = req.supporting_quote.strip()
        quote_start: int | None = None
        quote_end: int | None = None

        if quote:
            idx = sanitized_text.find(quote)
            if idx == -1:
                raise AppError(
                    status_code=400,
                    code="QUOTE_NOT_FOUND_IN_REVIEW",
                    message=(
                        "Supporting quote must match an exact verbatim substring of the stored "
                        "sanitized review text."
                    ),
                    retryable=False,
                )
            quote_start = idx
            quote_end = idx + len(quote)
        elif req.evidence_sufficient and req.label != "silent":
            raise AppError(
                status_code=400,
                code="SUPPORTING_QUOTE_REQUIRED",
                message="Mark a verbatim supporting quote from the review text when evidence_sufficient is true.",
                retryable=False,
            )

        prev = conn.execute(
            "SELECT COALESCE(MAX(revision_number), 0) FROM judgments WHERE attempt_id = ?",
            (attempt_id,),
        ).fetchone()[0]
        next_rev = int(prev) + 1
        judgment_id = f"jdg-{uuid4().hex[:10]}"
        created_at = utc_now_iso()
        author = (req.author_alias or settings.samediff_operator_alias).strip()

        # Check if ScaleDown suggestion existed before this judgment
        had_sugg = bool(
            conn.execute(
                "SELECT 1 FROM scaledown_suggestions WHERE attempt_id = ? LIMIT 1",
                (attempt_id,),
            ).fetchone()
        )
        exposed = req.scaledown_exposed_before or had_sugg

        conn.execute(
            """
            INSERT INTO judgments (
                id, attempt_id, trial_id, experiment_id, revision_number,
                label, supporting_quote, quote_start, quote_end,
                evidence_sufficient, rationale, unrelated_findings,
                is_second_opinion, is_disputed, dispute_notes,
                author_alias, scaledown_exposed_before, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                judgment_id,
                attempt_id,
                att["trial_id"],
                att["experiment_id"],
                next_rev,
                req.label,
                quote or None,
                quote_start,
                quote_end,
                1 if req.evidence_sufficient else 0,
                req.rationale.strip(),
                req.unrelated_findings.strip() if req.unrelated_findings else None,
                1 if req.is_second_opinion else 0,
                1 if req.is_disputed else 0,
                req.dispute_notes.strip() if req.dispute_notes else None,
                author,
                1 if exposed else 0,
                created_at,
            ),
        )

    return {
        "judgment": {
            "id": judgment_id,
            "revision_number": next_rev,
            "label": req.label,
            "supporting_quote": quote or None,
            "quote_start": quote_start,
            "quote_end": quote_end,
            "evidence_sufficient": req.evidence_sufficient,
            "rationale": req.rationale.strip(),
            "is_second_opinion": req.is_second_opinion,
            "is_disputed": req.is_disputed,
            "author_alias": author,
            "scaledown_exposed_before": exposed,
            "created_at": created_at,
        },
        "grading": get_blind_grading_view(attempt_id),
    }


def _load_scoring_inputs(conn: sqlite3.Connection, experiment_id: str) -> list[TrialScoringInput]:
    rows = conn.execute(
        """
        SELECT t.*, pk.provider_name, pk.condition_key, pk.expected_judgment, pk.decisive_fact
        FROM trials t
        JOIN trial_private_keys pk ON pk.trial_id = t.id
        WHERE t.experiment_id = ?
        ORDER BY t.display_order ASC
        """,
        (experiment_id,),
    ).fetchall()
    inputs: list[TrialScoringInput] = []
    for r in rows:
        # Select first completed attempt if one exists; otherwise latest attempt
        att = conn.execute(
            """
            SELECT * FROM review_attempts
            WHERE trial_id = ?
            ORDER BY is_first_completed DESC, attempt_number DESC
            LIMIT 1
            """,
            (r["id"],),
        ).fetchone()
        latest_j = None
        sugg = None
        if att is not None:
            latest_j = conn.execute(
                "SELECT * FROM judgments WHERE attempt_id = ? ORDER BY revision_number DESC LIMIT 1",
                (att["id"],),
            ).fetchone()
            sugg = conn.execute(
                "SELECT choice FROM scaledown_suggestions WHERE attempt_id = ? ORDER BY created_at DESC LIMIT 1",
                (att["id"],),
            ).fetchone()

        inputs.append(
            TrialScoringInput(
                trial_id=r["id"],
                trial_code=r["trial_code"],
                blind_alias=r["blind_alias"],
                provider=r["provider_name"],
                case_id=r["case_id"],
                condition_key=r["condition_key"],
                decisive_fact=r["decisive_fact"],
                expected_judgment=r["expected_judgment"],
                context_channel=att["context_channel"] if att else r["context_channel"],
                is_negative_control=bool(r["is_negative_control"]),
                expected_head_sha=r["expected_head_sha"],
                attempt_id=att["id"] if att else None,
                attempt_status=att["status"] if att else "pending",
                context_verified=att["context_verified"] if att else None,
                source_kind=att["source_kind"] if att else None,
                base_sha=att["base_sha"] if att else None,
                head_sha=att["head_sha"] if att else None,
                human_label=latest_j["label"] if latest_j else None,
                evidence_sufficient=bool(latest_j["evidence_sufficient"])
                if latest_j is not None
                else None,
                supporting_quote=latest_j["supporting_quote"] if latest_j else None,
                rationale=latest_j["rationale"] if latest_j else None,
                is_disputed=bool(latest_j["is_disputed"]) if latest_j else False,
                scaledown_choice=sugg["choice"] if sugg else None,
            )
        )
    return inputs


def get_experiment_report(experiment_id: str) -> dict[str, Any]:
    with get_db() as conn:
        exp = conn.execute(
            "SELECT * FROM experiments WHERE id = ?", (experiment_id,)
        ).fetchone()
        if exp is None:
            raise AppError(
                status_code=404,
                code="EXPERIMENT_NOT_FOUND",
                message=f"Experiment '{experiment_id}' was not found.",
            )
        # If revealed and frozen snapshot exists, return frozen report (and live retest comparison if parent is revealed)
        if bool(exp["is_revealed"]) and exp["frozen_report_json"]:
            return json.loads(exp["frozen_report_json"])

        parent_report = None
        if exp["parent_experiment_id"]:
            parent_row = conn.execute(
                "SELECT frozen_report_json, is_revealed FROM experiments WHERE id = ?",
                (exp["parent_experiment_id"],),
            ).fetchone()
            if parent_row and bool(parent_row["is_revealed"]) and parent_row["frozen_report_json"]:
                parent_report = json.loads(parent_row["frozen_report_json"])

        inputs = _load_scoring_inputs(conn, experiment_id)
        return build_experiment_report_data(
            experiment_id=exp["id"],
            experiment_name=exp["name"],
            kind=exp["kind"],
            is_revealed=bool(exp["is_revealed"]),
            revealed_at=exp["revealed_at"],
            rubric_version=exp["rubric_version"],
            rubric_digest=exp["rubric_digest"],
            generated_at=utc_now_iso(),
            trials=inputs,
            retest_parent=parent_report,
        )


def reveal_experiment(experiment_id: str, req: RevealRequest) -> dict[str, Any]:
    with get_db() as conn:
        exp = conn.execute(
            "SELECT * FROM experiments WHERE id = ?", (experiment_id,)
        ).fetchone()
        if exp is None:
            raise AppError(
                status_code=404,
                code="EXPERIMENT_NOT_FOUND",
                message=f"Experiment '{experiment_id}' was not found.",
            )
        if bool(exp["is_revealed"]):
            return {
                "experiment": get_experiment_detail(experiment_id),
                "report": get_experiment_report(experiment_id),
            }

        inputs = _load_scoring_inputs(conn, experiment_id)
        incomplete_rows = [
            t.trial_code
            for t in inputs
            if t.attempt_id is None
            or t.attempt_status != "completed"
            or t.human_label is None
            or t.is_disputed
        ]
        if incomplete_rows and not req.acknowledge_incomplete:
            raise AppError(
                status_code=409,
                code="INCOMPLETE_ROWS_REQUIRE_ACKNOWLEDGMENT",
                message=(
                    f"{len(incomplete_rows)} trial(s) ({', '.join(incomplete_rows[:6])}) are still "
                    "pending, incomplete, ungraded, or disputed. Confirm acknowledgment to reveal and freeze."
                ),
                retryable=False,
                details={"incomplete_trial_codes": incomplete_rows},
            )

        parent_report = None
        if exp["parent_experiment_id"]:
            parent_row = conn.execute(
                "SELECT frozen_report_json, is_revealed FROM experiments WHERE id = ?",
                (exp["parent_experiment_id"],),
            ).fetchone()
            if parent_row and bool(parent_row["is_revealed"]) and parent_row["frozen_report_json"]:
                parent_report = json.loads(parent_row["frozen_report_json"])

        revealed_at = utc_now_iso()
        frozen_report = build_experiment_report_data(
            experiment_id=exp["id"],
            experiment_name=exp["name"],
            kind=exp["kind"],
            is_revealed=True,
            revealed_at=revealed_at,
            rubric_version=exp["rubric_version"],
            rubric_digest=exp["rubric_digest"],
            generated_at=revealed_at,
            trials=inputs,
            retest_parent=parent_report,
        )
        ack_text = req.acknowledgment_note or (
            f"Operator acknowledged {len(incomplete_rows)} incomplete row(s) at reveal."
            if incomplete_rows
            else "All rows completed and graded prior to reveal."
        )
        conn.execute(
            """
            UPDATE experiments
            SET is_revealed = 1,
                status = 'revealed',
                revealed_at = ?,
                reveal_acknowledgment = ?,
                frozen_report_json = ?
            WHERE id = ?
            """,
            (revealed_at, ack_text, json.dumps(frozen_report), experiment_id),
        )

    return {
        "experiment": get_experiment_detail(experiment_id),
        "report": frozen_report,
    }


def reset_practice_experiments() -> int:
    with get_db() as conn:
        cur = conn.execute("DELETE FROM experiments WHERE kind = 'practice'")
        return int(cur.rowcount)
