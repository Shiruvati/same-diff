from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.experiments import record_review_attempt

LINK_NEXT_RE = re.compile(r'<([^>]+)>;\s*rel="next"')
VALID_COMPLETION_STATES = frozenset({"COMMENTED", "CHANGES_REQUESTED", "APPROVED"})
CHATTER_PATTERNS = (
    re.compile(r"^\s*review\s+in\s+progress", re.IGNORECASE),
    re.compile(r"^\s*starting\s+review", re.IGNORECASE),
    re.compile(r"^\s*thanks\s+for\s+opening", re.IGNORECASE),
)


def _is_chatter(body: str) -> bool:
    trimmed = body.strip()
    if not trimmed:
        return True
    return any(p.search(trimmed) for p in CHATTER_PATTERNS)


async def _paginate_github(
    client: httpx.AsyncClient, url: str, headers: dict[str, str], max_pages: int = 10
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    next_url: str | None = url
    pages = 0
    while next_url and pages < max_pages:
        parsed = urlparse(next_url)
        if parsed.scheme != "https" or parsed.netloc != "api.github.com":
            raise AppError(
                status_code=502,
                code="GITHUB_UNSAFE_PAGINATION_URL",
                message="Blocked non-GitHub pagination link.",
            )
        resp = await client.get(next_url, headers=headers)
        if resp.status_code in {401, 403}:
            if resp.headers.get("X-RateLimit-Remaining") == "0":
                raise AppError(
                    status_code=429,
                    code="GITHUB_RATE_LIMITED",
                    message="GitHub REST API rate limit exceeded.",
                    retryable=True,
                )
            raise AppError(
                status_code=502,
                code="GITHUB_AUTH_ERROR",
                message="GitHub rejected GITHUB_TOKEN or repository access (401/403).",
            )
        if resp.status_code == 429:
            raise AppError(
                status_code=429,
                code="GITHUB_RATE_LIMITED",
                message="GitHub REST API rate limit exceeded (429).",
                retryable=True,
            )
        if resp.status_code != 200:
            raise AppError(
                status_code=502,
                code="GITHUB_UPSTREAM_ERROR",
                message=f"GitHub REST API returned HTTP {resp.status_code}.",
                retryable=resp.status_code >= 500,
            )
        try:
            page_data = resp.json()
        except ValueError as exc:
            raise AppError(
                status_code=502,
                code="GITHUB_MALFORMED_RESPONSE",
                message="GitHub returned non-JSON payload.",
            ) from exc
        if not isinstance(page_data, list):
            raise AppError(
                status_code=502,
                code="GITHUB_MALFORMED_RESPONSE",
                message="Expected JSON list from GitHub paginated endpoint.",
            )
        items.extend(x for x in page_data if isinstance(x, dict))
        link_header = resp.headers.get("Link", "")
        match = LINK_NEXT_RE.search(link_header)
        next_url = match.group(1) if match else None
        pages += 1
    return items


async def collect_github_pr_review(
    *,
    experiment_id: str,
    trial_id: str,
    repository: str,
    pr_number: int,
    bot_login: str,
    expected_base_sha: str | None = None,
    context_receipt: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Read-only GitHub PR collector: verifies base/head, paginates reviews/comments, isolates bot identity."""
    settings = get_settings()
    if not settings.has_github_token:
        raise AppError(
            status_code=503,
            code="GITHUB_NOT_CONFIGURED",
            message="GITHUB_TOKEN is not configured in backend/.env. Use manual import or configure a token.",
        )

    repo_clean = repository.strip()
    if "/" not in repo_clean or len(repo_clean.split("/")) != 2:
        raise AppError(
            status_code=400,
            code="INVALID_REPOSITORY",
            message="Repository must be in 'owner/repo' format.",
        )
    if repo_clean.lower() not in settings.github_allowed_repo_set:
        raise AppError(
            status_code=403,
            code="REPOSITORY_NOT_ALLOWLISTED",
            message=(
                f"Repository '{repo_clean}' is not in GITHUB_ALLOWED_REPOS. "
                "Add the test repository to GITHUB_ALLOWED_REPOS in backend/.env."
            ),
        )

    if not bot_login.strip():
        raise AppError(
            status_code=400,
            code="BOT_LOGIN_REQUIRED",
            message="Specify the exact GitHub bot login (e.g. coderabbitai[bot] or greptile-apps[bot]).",
        )
    target_bot = bot_login.strip().lower()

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

    assert settings.github_token is not None
    token = settings.github_token.get_secret_value().strip()
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    base_api = settings.github_api_base_url
    owner, repo = repo_clean.split("/", 1)
    timeout = httpx.Timeout(settings.github_timeout_s)

    async with httpx.AsyncClient(
        timeout=timeout, follow_redirects=False, transport=transport
    ) as client:
        try:
            pr_resp = await client.get(
                f"{base_api}/repos/{owner}/{repo}/pulls/{pr_number}", headers=headers
            )
        except httpx.TimeoutException as exc:
            raise AppError(
                status_code=504,
                code="GITHUB_TIMEOUT",
                message="Timed out contacting GitHub REST API.",
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise AppError(
                status_code=502,
                code="GITHUB_NETWORK_ERROR",
                message="Could not reach GitHub REST API.",
                retryable=True,
            ) from exc

        if pr_resp.status_code != 200:
            raise AppError(
                status_code=502 if pr_resp.status_code != 404 else 404,
                code="GITHUB_PR_FETCH_FAILED",
                message=f"Could not read PR #{pr_number} from {repo_clean} (HTTP {pr_resp.status_code}).",
                retryable=pr_resp.status_code in {429, 500, 502, 503, 504},
            )
        pr_data = pr_resp.json()
        pr_base_sha = (pr_data.get("base") or {}).get("sha")
        pr_head_sha = (pr_data.get("head") or {}).get("sha")

        reviews = await _paginate_github(
            client,
            f"{base_api}/repos/{owner}/{repo}/pulls/{pr_number}/reviews?per_page=100",
            headers,
        )
        inline_comments = await _paginate_github(
            client,
            f"{base_api}/repos/{owner}/{repo}/pulls/{pr_number}/comments?per_page=100",
            headers,
        )
        issue_comments = await _paginate_github(
            client,
            f"{base_api}/repos/{owner}/{repo}/issues/{pr_number}/comments?per_page=100",
            headers,
        )

    # Filter strictly to configured bot identity, deduplicate, and sort deterministically
    bot_reviews = [
        r
        for r in reviews
        if str((r.get("user") or {}).get("login") or "").lower() == target_bot
        and str(r.get("state") or "").upper() in VALID_COMPLETION_STATES
    ]
    bot_reviews.sort(key=lambda r: (str(r.get("submitted_at") or ""), int(r.get("id") or 0)))

    # Deduplicate inline comments by ID and group under parent pull_request_review_id
    seen_inline: set[int] = set()
    inline_by_review: dict[int, list[dict[str, Any]]] = {}
    for c in sorted(
        inline_comments,
        key=lambda x: (str(x.get("created_at") or ""), int(x.get("id") or 0)),
    ):
        cid = int(c.get("id") or 0)
        if cid in seen_inline:
            continue
        seen_inline.add(cid)
        if str((c.get("user") or {}).get("login") or "").lower() != target_bot:
            continue
        body = str(c.get("body") or "")
        if _is_chatter(body):
            continue
        parent_rev_id = int(c.get("pull_request_review_id") or 0)
        inline_by_review.setdefault(parent_rev_id, []).append(c)

    # Standalone issue comments cannot independently prove head commit alignment; preserve separately
    standalone_issue_comments: list[dict[str, Any]] = []
    seen_issue: set[int] = set()
    for ic in sorted(
        issue_comments,
        key=lambda x: (str(x.get("created_at") or ""), int(x.get("id") or 0)),
    ):
        icid = int(ic.get("id") or 0)
        if icid in seen_issue:
            continue
        seen_issue.add(icid)
        if str((ic.get("user") or {}).get("login") or "").lower() != target_bot:
            continue
        body = str(ic.get("body") or "")
        if _is_chatter(body):
            continue
        standalone_issue_comments.append(
            {
                "id": icid,
                "created_at": ic.get("created_at"),
                "body": body,
                "revision_link_verified": False,
            }
        )

    # A lack of submitted reviews is NO proof a reviewer finished!
    if not bot_reviews:
        status = "incomplete"
        first_review = None
        review_commit_sha = pr_head_sha
        composed_text = ""
        external_id = f"gh-{repo_clean}-pr{pr_number}-{target_bot}-incomplete"
    else:
        # Preserve the FIRST completed review at the target head (or earliest submitted review if head differs so mismatch is recorded!)
        matching_head_reviews = [
            r
            for r in bot_reviews
            if trial["expected_head_sha"]
            and str(r.get("commit_id") or "").lower() == str(trial["expected_head_sha"]).lower()
        ]
        first_review = matching_head_reviews[0] if matching_head_reviews else bot_reviews[0]
        status = "completed"
        review_commit_sha = first_review.get("commit_id") or pr_head_sha
        rev_id = int(first_review.get("id") or 0)
        external_id = f"gh-review-{rev_id}"

        sections: list[str] = []
        body = str(first_review.get("body") or "").strip()
        if body and not _is_chatter(body):
            sections.append(body)
        for ic in inline_by_review.get(rev_id, []):
            path = ic.get("path") or ""
            line = ic.get("line") or ic.get("original_line") or ""
            loc = f"[{path}:{line}] " if path else ""
            sections.append(f"{loc}{str(ic.get('body') or '').strip()}")
        composed_text = "\n\n".join(sections)

    # Base SHA verification: GitHub-only receipt cannot prove base at review time without manifest confirmation
    base_verified = bool(
        expected_base_sha
        and pr_base_sha
        and expected_base_sha.strip().lower() == str(pr_base_sha).lower()
    )
    has_context_receipt = bool(context_receipt and context_receipt.strip())
    context_verified: str = "yes" if (has_context_receipt and base_verified) else "no"

    receipt = {
        "adapter": "github_rest",
        "repository": repo_clean,
        "pr_number": pr_number,
        "bot_login": target_bot,
        "pr_base_sha": pr_base_sha,
        "pr_head_sha": pr_head_sha,
        "review_commit_sha": review_commit_sha,
        "base_verified_against_manifest": base_verified,
        "submitted_reviews_found": len(bot_reviews),
        "selected_review_id": first_review.get("id") if first_review else None,
        "grouped_inline_comments": len(
            inline_by_review.get(int(first_review.get("id") or 0), [])
        )
        if first_review
        else 0,
        "standalone_issue_comments_preserved_separately": standalone_issue_comments,
        "completion_receipt_present": first_review is not None,
    }

    attempt_id, deduplicated = record_review_attempt(
        experiment_id=experiment_id,
        trial_id=trial_id,
        trigger_kind="github_collect",
        source_kind="github_rest",
        status=status,
        context_verified=context_verified,  # type: ignore[arg-type]
        context_receipt=context_receipt if base_verified else None,
        external_id=external_id,
        repository=repo_clean,
        pr_number=pr_number,
        base_sha=str(pr_base_sha) if pr_base_sha else None,
        head_sha=str(review_commit_sha) if review_commit_sha else None,
        raw_text=composed_text,
        raw_receipt=receipt,
        completed_at=first_review.get("submitted_at") if first_review else None,
    )

    return {
        "attempt_id": attempt_id,
        "status": status,
        "deduplicated": deduplicated,
        "summary": {
            "repository": repo_clean,
            "pr_number": pr_number,
            "bot_login": target_bot,
            "completion_receipt_present": first_review is not None,
            "base_verified_against_manifest": base_verified,
            "standalone_issue_comments_count": len(standalone_issue_comments),
            "context_verified": context_verified,
        },
    }
