from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.experiments import record_review_attempt


def _extract_proofline_text(review_payload: dict[str, Any]) -> str:
    parts: list[str] = []
    summary = review_payload.get("summary") or review_payload.get("body")
    if isinstance(summary, str) and summary.strip():
        parts.append(summary.strip())

    findings = review_payload.get("findings")
    if isinstance(findings, list):
        for idx, finding in enumerate(findings, 1):
            if not isinstance(finding, dict):
                continue
            title = finding.get("title") or finding.get("category") or f"Finding {idx}"
            msg = finding.get("message") or finding.get("description") or finding.get("body") or ""
            loc = finding.get("path") or finding.get("file_path") or ""
            line = finding.get("line")
            loc_str = f" ({loc}:{line})" if loc and line else (f" ({loc})" if loc else "")
            parts.append(f"[{title}{loc_str}] {msg}".strip())

    assessments = review_payload.get("assessments")
    if isinstance(assessments, list):
        for item in assessments:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("rule_name") or "Assessment"
            verdict = item.get("status") or item.get("outcome") or ""
            rationale = item.get("rationale") or item.get("summary") or ""
            if rationale or verdict:
                parts.append(f"Assessment {name} ({verdict}): {rationale}".strip())

    return "\n\n".join(p for p in parts if p)


def _normalize_proofline_status(raw_status: str | None) -> str:
    s = (raw_status or "").strip().lower()
    if s in {"completed", "succeeded", "done"}:
        return "completed"
    if s in {"pending", "queued", "in_progress", "running"}:
        return "pending"
    if s in {"quota", "rate_limited", "quota_exceeded"}:
        return "quota"
    if s in {"timeout", "timed_out"}:
        return "timeout"
    if s in {"failed", "error", "refused"}:
        return "error"
    return "incomplete"


async def collect_proofline_review(
    *,
    experiment_id: str,
    trial_id: str,
    review_id: str | None = None,
    repository: str | None = None,
    pr_number: int | None = None,
    expected_base_sha: str | None = None,
    context_receipt: str | None = None,
    trigger_new_review: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Read-only collection of a Proofline review by ID (or allowlisted operator-triggered request)."""
    settings = get_settings()
    if not settings.has_proofline_credentials:
        raise AppError(
            status_code=503,
            code="PROOFLINE_NOT_CONFIGURED",
            message=(
                "PROOFLINE_TOKEN and PROOFLINE_ORGANIZATION_ID are not configured in backend/.env. "
                "Use manual import or practice mode, or configure credentials to collect live reviews."
            ),
            retryable=False,
        )

    assert settings.proofline_token is not None and settings.proofline_organization_id is not None
    org_id = settings.proofline_organization_id.strip()
    token = settings.proofline_token.get_secret_value().strip()
    base_url = settings.proofline_base_url

    parsed = urlparse(base_url)
    if parsed.scheme != "https" or parsed.netloc != "proofline.sh":
        raise AppError(
            status_code=500,
            code="PROOFLINE_INVALID_ORIGIN",
            message="Refused to send Proofline credentials outside https://proofline.sh.",
            retryable=False,
        )

    with get_db() as conn:
        trial = conn.execute(
            "SELECT * FROM trials WHERE id = ? AND experiment_id = ?",
            (trial_id, experiment_id),
        ).fetchone()
    if trial is None:
        raise AppError(
            status_code=404,
            code="TRIAL_NOT_FOUND",
            message=f"Trial '{trial_id}' was not found in experiment '{experiment_id}'.",
        )

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    timeout = httpx.Timeout(settings.proofline_timeout_s)

    async with httpx.AsyncClient(
        timeout=timeout, follow_redirects=False, transport=transport
    ) as client:
        if trigger_new_review:
            if not repository or pr_number is None:
                raise AppError(
                    status_code=400,
                    code="PROOFLINE_REPO_REQUIRED",
                    message="Triggering a review requires an allowlisted repository and PR number.",
                )
            if repository.strip().lower() not in settings.proofline_allowed_repo_set:
                raise AppError(
                    status_code=403,
                    code="REPOSITORY_NOT_ALLOWLISTED",
                    message=(
                        f"Repository '{repository}' is not in PROOFLINE_ALLOWED_REPOS. "
                        "Read-only collection by review_id remains available."
                    ),
                )
            req_url = f"{base_url}/api/v1/organizations/{org_id}/reviews"
            try:
                resp = await client.post(
                    req_url,
                    headers=headers,
                    json={"repository": repository, "pull_request_number": pr_number},
                )
            except httpx.HTTPError as exc:
                raise AppError(
                    status_code=502,
                    code="PROOFLINE_NETWORK_ERROR",
                    message="Network error contacting Proofline API.",
                    retryable=True,
                ) from exc
            if resp.status_code not in {200, 201, 202}:
                refusal_msg = f"Proofline refused or failed review request ({resp.status_code})."
                try:
                    err_body = resp.json()
                    if isinstance(err_body, dict) and err_body.get("refusal"):
                        refusal_msg = f"Proofline refusal: {err_body['refusal']}"
                except ValueError:
                    pass
                raise AppError(
                    status_code=502,
                    code="PROOFLINE_REQUEST_FAILED",
                    message=refusal_msg,
                    retryable=resp.status_code in {429, 500, 502, 503, 504},
                )
            data = resp.json()
            review_id = str(data.get("id") or review_id or "")

        if not review_id:
            raise AppError(
                status_code=400,
                code="PROOFLINE_REVIEW_ID_REQUIRED",
                message="Provide an existing Proofline review_id for read-only collection.",
            )

        get_url = f"{base_url}/api/v1/organizations/{org_id}/reviews/{review_id}"
        try:
            resp = await client.get(get_url, headers=headers)
        except httpx.TimeoutException as exc:
            raise AppError(
                status_code=504,
                code="PROOFLINE_TIMEOUT",
                message="Timed out reading Proofline review.",
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise AppError(
                status_code=502,
                code="PROOFLINE_NETWORK_ERROR",
                message="Could not reach Proofline API.",
                retryable=True,
            ) from exc

        if resp.status_code in {401, 403}:
            raise AppError(
                status_code=502,
                code="PROOFLINE_AUTH_ERROR",
                message="Proofline rejected token or organization scope (401/403).",
            )
        if resp.status_code == 404:
            raise AppError(
                status_code=404,
                code="PROOFLINE_REVIEW_NOT_FOUND",
                message=f"Proofline review '{review_id}' was not found.",
            )
        if resp.status_code == 429:
            raise AppError(
                status_code=429,
                code="PROOFLINE_RATE_LIMITED",
                message="Proofline API rate limit reached (429).",
                retryable=True,
            )
        if resp.status_code != 200:
            raise AppError(
                status_code=502,
                code="PROOFLINE_UPSTREAM_ERROR",
                message=f"Proofline API returned HTTP {resp.status_code}.",
                retryable=resp.status_code >= 500,
            )
        try:
            review_data = resp.json()
        except ValueError as exc:
            raise AppError(
                status_code=502,
                code="PROOFLINE_MALFORMED_RESPONSE",
                message="Proofline returned non-JSON response.",
            ) from exc

    if not isinstance(review_data, dict):
        raise AppError(
            status_code=502,
            code="PROOFLINE_MALFORMED_RESPONSE",
            message="Proofline review response was not a JSON object.",
        )

    status = _normalize_proofline_status(review_data.get("status"))
    recorded_head = review_data.get("head_sha") or review_data.get("commit_sha")
    recorded_base = review_data.get("base_sha") or expected_base_sha
    rules_applied = review_data.get("rules_applied") or []
    assessments = review_data.get("assessments") or []
    env_checked = bool(review_data.get("environment_verified")) or any(
        isinstance(a, dict) and a.get("environment_checked") is True for a in assessments
    )
    # Do NOT claim environment or context was checked merely because a review completed!
    has_rule_receipt = bool(rules_applied) or bool(context_receipt and context_receipt.strip())
    context_verified: str = "yes" if (has_rule_receipt or env_checked) else "no"
    channel = "native_cloud" if env_checked else str(trial["context_channel"])

    review_text = _extract_proofline_text(review_data)
    receipt = {
        "adapter": "proofline",
        "review_id": review_id,
        "status": review_data.get("status"),
        "head_sha": recorded_head,
        "base_sha": recorded_base,
        "rules_applied_count": len(rules_applied) if isinstance(rules_applied, list) else 0,
        "rules_applied": rules_applied,
        "assessments_count": len(assessments) if isinstance(assessments, list) else 0,
        "environment_verified": env_checked,
        "findings_count": len(review_data.get("findings") or []),
    }

    attempt_id, deduplicated = record_review_attempt(
        experiment_id=experiment_id,
        trial_id=trial_id,
        trigger_kind="proofline_request" if trigger_new_review else "proofline_collect",
        source_kind="proofline_api",
        status=status,
        context_verified=context_verified,  # type: ignore[arg-type]
        context_channel=channel,
        context_receipt=context_receipt or (f"rules_applied:{len(rules_applied)}" if rules_applied else None),
        external_id=str(review_id),
        repository=repository or review_data.get("repository"),
        pr_number=pr_number or review_data.get("pull_request_number"),
        base_sha=str(recorded_base) if recorded_base else None,
        head_sha=str(recorded_head) if recorded_head else None,
        raw_text=review_text,
        raw_receipt=receipt,
        completed_at=review_data.get("completed_at"),
    )

    head_matches = (
        trial["expected_head_sha"] is None
        or (recorded_head and str(recorded_head).lower() == str(trial["expected_head_sha"]).lower())
    )
    return {
        "attempt_id": attempt_id,
        "status": status,
        "deduplicated": deduplicated,
        "summary": {
            "review_id": review_id,
            "head_sha": recorded_head,
            "head_matches_expected": bool(head_matches),
            "context_verified": context_verified,
            "environment_verified": env_checked,
            "rules_applied_count": receipt["rules_applied_count"],
        },
    }
