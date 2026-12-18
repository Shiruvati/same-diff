from __future__ import annotations

import csv
import io
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.experiments import record_review_attempt
from app.redaction import sanitize_review_text
from app.scoring import is_valid_git_sha

ALLOWED_IMPORT_STATUSES = frozenset(
    {"pending", "quota", "error", "completed", "incomplete", "timeout", "unattempted"}
)
PILOT_REQUIRED_COLUMNS = {
    "trial_id",
    "case",
    "status",
    "context_verified",
    "judgment",
    "evidence",
    "base_sha",
    "head_sha",
    "raw_review",
    "notes",
}
URL_OR_PATH_ONLY_RE = re.compile(
    r"^(?:https?://\S+|[A-Za-z]:\\[^\n]+|/[^\n\s]+|[\w./-]+\.(?:txt|md|json|log))$",
    re.IGNORECASE,
)


class ImportAttemptsRequest(BaseModel):
    experiment_id: str = Field(min_length=3, max_length=64)
    format: Literal["pilot_csv", "json", "paste"]
    content: str = Field(min_length=1)
    trial_id: str | None = None
    source_kind: str = Field(default="operator_import", max_length=48)
    base_sha: str | None = None
    head_sha: str | None = None
    context_verified: Literal["yes", "no", "declared"] = "declared"
    context_receipt: str | None = Field(default=None, max_length=500)
    status: str = Field(default="completed", max_length=32)
    dry_run: bool = False
    explicit_retry: bool = False


def _looks_like_unattached_reference(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    return bool(URL_OR_PATH_ONLY_RE.match(stripped))


def import_attempts(req: ImportAttemptsRequest) -> dict[str, Any]:
    """Validated, idempotent import of pilot CSV, provider-neutral JSON, or direct paste receipts."""
    settings = get_settings()
    byte_len = len(req.content.encode("utf-8"))
    if byte_len > settings.samediff_max_import_bytes:
        raise AppError(
            status_code=413,
            code="IMPORT_TOO_LARGE",
            message=f"Import payload exceeds maximum allowed size ({settings.samediff_max_import_bytes} bytes).",
        )

    with get_db() as conn:
        exp = conn.execute(
            "SELECT id, providers_json FROM experiments WHERE id = ?", (req.experiment_id,)
        ).fetchone()
        if exp is None:
            raise AppError(
                status_code=404,
                code="EXPERIMENT_NOT_FOUND",
                message=f"Experiment '{req.experiment_id}' was not found.",
            )
        providers_list: list[str] = json.loads(exp["providers_json"])
        trial_rows = conn.execute(
            "SELECT * FROM trials WHERE experiment_id = ? ORDER BY display_order ASC",
            (req.experiment_id,),
        ).fetchall()

    trials_by_id = {str(r["id"]): r for r in trial_rows}
    trials_by_code = {str(r["trial_code"]).upper(): r for r in trial_rows}

    parsed_items: list[dict[str, Any]] = []

    if req.format == "paste":
        if not req.trial_id or req.trial_id not in trials_by_id:
            raise AppError(
                status_code=400,
                code="TRIAL_ID_REQUIRED",
                message="Direct paste import requires a valid trial_id belonging to the experiment.",
            )
        tr = trials_by_id[req.trial_id]
        parsed_items.append(
            {
                "row_index": 1,
                "trial_code": tr["trial_code"],
                "trial_id": tr["id"],
                "case_id": tr["case_id"],
                "status": req.status.strip().lower(),
                "context_verified": req.context_verified,
                "context_receipt": req.context_receipt,
                "base_sha": req.base_sha,
                "head_sha": req.head_sha,
                "review_text": req.content,
                "external_id": None,
                "source_kind": req.source_kind or "operator_paste",
                "raw_row": {"pasted_receipt": True},
            }
        )
    elif req.format == "pilot_csv":
        reader = csv.DictReader(io.StringIO(req.content.lstrip("\ufeff")))
        fieldnames = set(reader.fieldnames or [])
        if not PILOT_REQUIRED_COLUMNS.issubset(fieldnames):
            missing = sorted(PILOT_REQUIRED_COLUMNS - fieldnames)
            raise AppError(
                status_code=400,
                code="INVALID_CSV_HEADERS",
                message=f"Pilot CSV is missing required column(s): {', '.join(missing)}.",
            )
        for idx, row in enumerate(reader, 1):
            tcode = (row.get("trial_id") or "").strip().upper()
            tr = trials_by_code.get(tcode)
            raw_ref = (row.get("raw_review") or "").strip()
            attached_text = (row.get("review_text") or "").strip()
            # Never fetch URLs or open local file paths from CSV cells!
            review_text = attached_text if attached_text else ("" if _looks_like_unattached_reference(raw_ref) else raw_ref)
            cv_raw = (row.get("context_verified") or "").strip().lower()
            cv: Literal["yes", "no", "declared"] = (
                "yes" if cv_raw == "yes" else ("declared" if cv_raw == "declared" else "no")
            )
            parsed_items.append(
                {
                    "row_index": idx,
                    "trial_code": tcode or None,
                    "trial_id": str(tr["id"]) if tr else None,
                    "case_id": (row.get("case") or "").strip(),
                    "status": (row.get("status") or "pending").strip().lower(),
                    "context_verified": cv,
                    "context_receipt": f"csv_row:{tcode}" if cv == "yes" else None,
                    "base_sha": (row.get("base_sha") or "").strip() or None,
                    "head_sha": (row.get("head_sha") or "").strip() or None,
                    "review_text": review_text,
                    "raw_reference_only": _looks_like_unattached_reference(raw_ref) and not attached_text,
                    "raw_reference_label": raw_ref or None,
                    "external_id": f"csv-{req.experiment_id}-{tcode}",
                    "source_kind": "pilot_csv_import",
                    "raw_row": dict(row),
                }
            )
    else:
        # Provider-neutral JSON format
        try:
            doc = json.loads(req.content)
        except ValueError as exc:
            raise AppError(
                status_code=400,
                code="INVALID_JSON",
                message="Import JSON could not be parsed.",
            ) from exc
        raw_list = doc.get("attempts") if isinstance(doc, dict) else doc
        if not isinstance(raw_list, list) or not raw_list:
            raise AppError(
                status_code=400,
                code="INVALID_JSON_SHAPE",
                message="JSON import must be a non-empty array or {'attempts': [...]} object.",
            )
        for idx, item in enumerate(raw_list, 1):
            if not isinstance(item, dict):
                parsed_items.append(
                    {"row_index": idx, "trial_code": None, "trial_id": None, "invalid_object": True}
                )
                continue
            tcode = str(item.get("trial_code") or item.get("trial_id") or "").strip().upper()
            tr = trials_by_id.get(str(item.get("trial_id") or "")) or trials_by_code.get(tcode)
            cv_raw = str(item.get("context_verified") or "declared").strip().lower()
            cv = cv_raw if cv_raw in {"yes", "no", "declared"} else "no"
            parsed_items.append(
                {
                    "row_index": idx,
                    "trial_code": str(tr["trial_code"]) if tr else (tcode or None),
                    "trial_id": str(tr["id"]) if tr else None,
                    "case_id": str(item.get("case_id") or item.get("case") or (tr["case_id"] if tr else "")).strip(),
                    "status": str(item.get("status") or "completed").strip().lower(),
                    "context_verified": cv,
                    "context_receipt": str(item.get("context_receipt") or "").strip() or None,
                    "base_sha": str(item.get("base_sha") or "").strip() or None,
                    "head_sha": str(item.get("head_sha") or "").strip() or None,
                    "review_text": str(item.get("review_text") or item.get("text") or ""),
                    "external_id": str(item.get("external_id") or "").strip() or None,
                    "source_kind": str(item.get("source_kind") or "json_import").strip(),
                    "raw_row": item,
                }
            )

    rows_report: list[dict[str, Any]] = []
    saved_ids: list[str] = []
    valid_count = 0
    invalid_count = 0
    duplicate_count = 0

    for item in parsed_items:
        errors: list[str] = []
        if item.get("invalid_object"):
            invalid_count += 1
            rows_report.append(
                {
                    "row_index": item["row_index"],
                    "trial_code": None,
                    "trial_id": None,
                    "status": "invalid",
                    "valid": False,
                    "duplicate": False,
                    "errors": ["Row must be a JSON object."],
                    "redacted_preview": "",
                    "branding_flags": [],
                }
            )
            continue

        tid = item["trial_id"]
        if not tid or tid not in trials_by_id:
            errors.append(f"Trial '{item.get('trial_code')}' was not found in this experiment.")
        else:
            tr = trials_by_id[tid]
            if item.get("case_id") and item["case_id"] != str(tr["case_id"]):
                errors.append(
                    f"Case ID '{item['case_id']}' does not match trial {tr['trial_code']} (expected '{tr['case_id']}'). "
                    "Preserve leading zeros in CSV editors."
                )

        status = str(item.get("status") or "")
        if status not in ALLOWED_IMPORT_STATUSES:
            errors.append(f"Unsupported status '{status}'.")

        if item.get("base_sha") and not is_valid_git_sha(item["base_sha"]):
            errors.append("base_sha must be a 40-character lowercase hexadecimal Git SHA.")
        if item.get("head_sha") and not is_valid_git_sha(item["head_sha"]):
            errors.append("head_sha must be a 40-character lowercase hexadecimal Git SHA.")

        if item.get("raw_reference_only") and status == "completed":
            errors.append(
                f"raw_review ('{item.get('raw_reference_label')}') points to an external file or URL without "
                "attached review text. Same Diff never fetches URLs or opens local paths from CSVs; attach "
                "a review_text column or paste the receipt text to score this row."
            )

        review_text = str(item.get("review_text") or "")
        sanitized, flags = sanitize_review_text(review_text, extra_terms=providers_list)

        if errors:
            invalid_count += 1
            rows_report.append(
                {
                    "row_index": item["row_index"],
                    "trial_code": item.get("trial_code"),
                    "trial_id": tid,
                    "status": status,
                    "valid": False,
                    "duplicate": False,
                    "errors": errors,
                    "redacted_preview": sanitized[:240],
                    "branding_flags": flags,
                }
            )
            continue

        valid_count += 1
        is_dup = False
        if not req.dry_run and tid is not None:
            att_id, is_dup = record_review_attempt(
                experiment_id=req.experiment_id,
                trial_id=tid,
                trigger_kind="operator_import",
                source_kind=item["source_kind"],
                status=status,
                context_verified=item["context_verified"],
                context_receipt=item.get("context_receipt"),
                external_id=item.get("external_id"),
                base_sha=item.get("base_sha"),
                head_sha=item.get("head_sha"),
                raw_text=review_text,
                raw_receipt={
                    "import_format": req.format,
                    "operator_supplied": True,
                    "row_index": item["row_index"],
                    "raw_reference_label": item.get("raw_reference_label"),
                },
                explicit_retry=req.explicit_retry,
            )
            if is_dup:
                duplicate_count += 1
            else:
                saved_ids.append(att_id)

        rows_report.append(
            {
                "row_index": item["row_index"],
                "trial_code": item.get("trial_code"),
                "trial_id": tid,
                "status": status,
                "valid": True,
                "duplicate": is_dup,
                "errors": [],
                "redacted_preview": sanitized[:240],
                "branding_flags": flags,
            }
        )

    return {
        "dry_run": req.dry_run,
        "valid_rows": valid_count,
        "invalid_rows": invalid_count,
        "duplicate_rows": duplicate_count,
        "saved_attempt_ids": saved_ids,
        "rows": rows_report,
    }
