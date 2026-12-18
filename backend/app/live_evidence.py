from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from app.cases import get_case_spec
from app.db import get_db, utc_now_iso
from app.scoring import is_valid_git_sha


class CreateLiveEvidenceRequest(BaseModel):
    case_id: str = Field(min_length=2, max_length=24)
    environment_label: Literal["local_smoke_check", "live_aws_invocation", "ci_workflow"]
    commit_sha: str = Field(min_length=40, max_length=40)
    pr_url: str | None = Field(default=None, max_length=300)
    workflow_url: str | None = Field(default=None, max_length=300)
    request_id: str | None = Field(default=None, max_length=120)
    receipt_notes: str = Field(min_length=5, max_length=2000)

    @field_validator("commit_sha")
    @classmethod
    def validate_commit_sha(cls, value: str) -> str:
        v = value.strip().lower()
        if not is_valid_git_sha(v):
            raise ValueError("commit_sha must be a 40-character lowercase Git SHA.")
        return v

    @field_validator("pr_url", "workflow_url")
    @classmethod
    def validate_https_url(cls, value: str | None) -> str | None:
        if value is None or value.strip() == "":
            return None
        v = value.strip()
        if not v.startswith("https://"):
            raise ValueError("URLs must use https://.")
        return v


def create_live_evidence(req: CreateLiveEvidenceRequest) -> dict[str, Any]:
    get_case_spec(req.case_id)
    rec_id = f"ev-{uuid4().hex[:10]}"
    now = utc_now_iso()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO live_evidence_records (
                id, case_id, environment_label, commit_sha, pr_url, workflow_url,
                request_id, receipt_notes, verified_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec_id,
                req.case_id,
                req.environment_label,
                req.commit_sha,
                req.pr_url,
                req.workflow_url,
                req.request_id,
                req.receipt_notes.strip(),
                now,
                now,
            ),
        )
    return {
        "id": rec_id,
        "case_id": req.case_id,
        "environment_label": req.environment_label,
        "commit_sha": req.commit_sha,
        "pr_url": req.pr_url,
        "workflow_url": req.workflow_url,
        "request_id": req.request_id,
        "receipt_notes": req.receipt_notes.strip(),
        "verified_at": now,
        "created_at": now,
    }


def list_live_evidence(limit: int = 50) -> list[dict[str, Any]]:
    bounded = max(1, min(limit, 100))
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM live_evidence_records ORDER BY created_at DESC LIMIT ?",
            (bounded,),
        ).fetchall()
    return [dict(r) for r in rows]
