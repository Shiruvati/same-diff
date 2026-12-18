from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.cases import CASE_07_HEAD
from app.config import clear_settings_cache
from app.db import init_db
from app.errors import AppError
from app.experiments import (
    CreateExperimentRequest,
    create_experiment,
    record_review_attempt,
)
from app.integrations.github import collect_github_pr_review
from app.integrations.proofline import collect_proofline_review
from app.integrations.scaledown import suggest_label_for_attempt


def _load_scaledown_fixture() -> dict[str, Any]:
    path = Path(__file__).resolve().parent / "fixtures" / "scaledown_contract.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _setup_attempt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    raw_text: str,
    scaledown_key: str | None = "test-sd-secret-key-999",
) -> tuple[str, str, str]:
    db_file = tmp_path / "contracts.sqlite3"
    monkeypatch.setenv("SAMEDIFF_DB_PATH", str(db_file))
    if scaledown_key is None:
        monkeypatch.setenv("SCALEDOWN_API_KEY", "")
    else:
        monkeypatch.setenv("SCALEDOWN_API_KEY", scaledown_key)
    monkeypatch.setenv("PROOFLINE_TOKEN", "test-pl-token-123")
    monkeypatch.setenv("PROOFLINE_ORGANIZATION_ID", "00000000-0000-0000-0000-000000000001")
    monkeypatch.setenv("PROOFLINE_ALLOWED_REPOS", "org/allowed-repo")
    monkeypatch.setenv("GITHUB_TOKEN", "test-gh-token-123")
    monkeypatch.setenv("GITHUB_ALLOWED_REPOS", "org/allowed-repo")
    clear_settings_cache()
    init_db(db_file)

    exp = create_experiment(
        CreateExperimentRequest(name="Contract Exp", case_ids=["07"], providers=["Proofline"])
    )
    exp_id = exp["id"]
    trial_id = exp["trials"][0]["id"]
    att_id, _ = record_review_attempt(
        experiment_id=exp_id,
        trial_id=trial_id,
        trigger_kind="test",
        source_kind="manual",
        status="completed",
        context_verified="yes",
        raw_text=raw_text,
        raw_receipt={"test": True},
        base_sha="1" * 40,
        head_sha=CASE_07_HEAD,
    )
    return exp_id, trial_id, att_id


@pytest.mark.anyio
async def test_scaledown_wire_contract_caching_and_no_answer_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _load_scaledown_fixture()
    _, _, att_id = _setup_attempt(
        tmp_path,
        monkeypatch,
        raw_text=(
            "Proofline says: Whether the second connection fails depends on whether the connections "
            "share a file. The provided snapshot omits that detail."
        ),
    )

    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json=fixture["mock_response"])

    transport = httpx.MockTransport(handler)
    res = await suggest_label_for_attempt(att_id, preview_only=False, transport=transport)
    assert len(captured) == 1
    req = captured[0]
    assert str(req.url) == fixture["url"]
    assert req.headers.get("x-api-key") == "test-sd-secret-key-999"
    assert req.headers.get("content-type") == "application/json"

    sent_body = json.loads(req.content.decode("utf-8"))
    assert sent_body["model"] == fixture["request"]["model"]
    assert sent_body["questions"] == fixture["request"]["questions"]
    # Must never send expected answers, vendor identity, or API key in body!
    serialized = json.dumps(sent_body).lower()
    assert "proofline" not in serialized
    assert "expected_judgment" not in serialized
    assert "test-sd-secret-key-999" not in serialized

    assert res["suggestion"]["choice"] == fixture["expected_label"]
    assert res["suggestion"]["confidence"] == 0.9
    assert res["suggestion"]["cached"] is False

    # Second identical call hits local cache without making another HTTP call
    res2 = await suggest_label_for_attempt(att_id, preview_only=False, transport=transport)
    assert len(captured) == 1
    assert res2["suggestion"]["cached"] is True
    clear_settings_cache()


@pytest.mark.anyio
async def test_scaledown_skips_quiet_review_and_handles_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, quiet_att = _setup_attempt(tmp_path, monkeypatch, raw_text="   ")
    called = False

    def fail_if_called(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    res = await suggest_label_for_attempt(
        quiet_att, transport=httpx.MockTransport(fail_if_called)
    )
    assert called is False
    assert res["skipped_quiet_review"] is True
    assert res["suggestion"] is None

    # Test missing key, 401, 429, 500, invalid JSON, unknown label, redirect, timeout
    _, _, att_no_key = _setup_attempt(
        tmp_path / "nokey", monkeypatch, raw_text="Duplicate index error on shared file.", scaledown_key=None
    )
    with pytest.raises(AppError) as exc:
        await suggest_label_for_attempt(att_no_key, transport=httpx.MockTransport(fail_if_called))
    assert exc.value.code == "SCALEDOWN_NOT_CONFIGURED"

    _, _, att_err = _setup_attempt(
        tmp_path / "errs", monkeypatch, raw_text="Duplicate index error on shared file."
    )
    cases = [
        (httpx.Response(401, json={"error": "bad key"}), "SCALEDOWN_AUTH_ERROR"),
        (httpx.Response(422, json={"error": "bad schema"}), "SCALEDOWN_INVALID_REQUEST"),
        (httpx.Response(429, json={"error": "limit"}), "SCALEDOWN_RATE_LIMITED"),
        (httpx.Response(503, text="unavailable"), "SCALEDOWN_UPSTREAM_ERROR"),
        (httpx.Response(302, headers={"Location": "https://evil.example"}), "SCALEDOWN_REDIRECT_BLOCKED"),
        (httpx.Response(200, text="<html>not json</html>"), "SCALEDOWN_MALFORMED_RESPONSE"),
        (
            httpx.Response(200, json={"model": "classify-1", "answers": {"claim": {"choice": "bogus_label"}}}),
            "SCALEDOWN_UNKNOWN_LABEL",
        ),
        (
            httpx.Response(200, json={"model": "classify-1", "answers": {"claim": {"choice": "failure", "confidence": 1.8}}}),
            "SCALEDOWN_MALFORMED_RESPONSE",
        ),
    ]
    for mock_resp, expected_code in cases:
        with pytest.raises(AppError) as err_info:
            await suggest_label_for_attempt(
                att_err, transport=httpx.MockTransport(lambda _req, r=mock_resp: r)
            )
        assert err_info.value.code == expected_code
        assert "test-sd-secret-key-999" not in err_info.value.message

    def timeout_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with pytest.raises(AppError) as timeout_err:
        await suggest_label_for_attempt(att_err, transport=httpx.MockTransport(timeout_handler))
    assert timeout_err.value.code == "SCALEDOWN_TIMEOUT"
    clear_settings_cache()


@pytest.mark.anyio
async def test_proofline_adapter_contracts_and_allowlist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exp_id, trial_id, _ = _setup_attempt(tmp_path, monkeypatch, raw_text="seed")

    # Reject write trigger for non-allowlisted repository
    with pytest.raises(AppError) as blocked:
        await collect_proofline_review(
            experiment_id=exp_id,
            trial_id=trial_id,
            repository="org/forbidden-repo",
            pr_number=7,
            trigger_new_review=True,
        )
    assert blocked.value.code == "REPOSITORY_NOT_ALLOWLISTED"

    # Read-only collection checks head SHA and does NOT assume context verified without rule receipt
    def pl_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-pl-token-123"
        return httpx.Response(
            200,
            json={
                "id": "rev-777",
                "status": "completed",
                "head_sha": CASE_07_HEAD,
                "base_sha": "1" * 40,
                "summary": "Found concurrent migration risk on shared SQLite.",
                "findings": [{"title": "Duplicate index", "path": "reports.py", "line": 22, "message": "CREATE INDEX lacks IF NOT EXISTS."}],
                "rules_applied": [],
                "assessments": [],
            },
        )

    res = await collect_proofline_review(
        experiment_id=exp_id,
        trial_id=trial_id,
        review_id="rev-777",
        transport=httpx.MockTransport(pl_handler),
    )
    assert res["status"] == "completed"
    assert res["summary"]["head_matches_expected"] is True
    assert res["summary"]["context_verified"] == "no"
    assert res["summary"]["environment_verified"] is False
    clear_settings_cache()


@pytest.mark.anyio
async def test_github_adapter_pagination_bot_filtering_and_issue_comment_separation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exp_id, trial_id, _ = _setup_attempt(tmp_path, monkeypatch, raw_text="seed")

    def gh_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/pulls/7"):
            return httpx.Response(
                200, json={"base": {"sha": "1" * 40}, "head": {"sha": CASE_07_HEAD}}
            )
        if "/pulls/7/reviews" in url and "page=2" not in url:
            return httpx.Response(
                200,
                headers={
                    "Link": '<https://api.github.com/repos/org/allowed-repo/pulls/7/reviews?per_page=100&page=2>; rel="next"'
                },
                json=[
                    {
                        "id": 10,
                        "user": {"login": "human-reviewer"},
                        "state": "COMMENTED",
                        "commit_id": CASE_07_HEAD,
                        "submitted_at": "2026-06-01T10:00:00Z",
                        "body": "Human comment that must be excluded",
                    }
                ],
            )
        if "/pulls/7/reviews" in url and "page=2" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 20,
                        "user": {"login": "coderabbitai[bot]"},
                        "state": "COMMENTED",
                        "commit_id": CASE_07_HEAD,
                        "submitted_at": "2026-06-01T10:01:00Z",
                        "body": "Concurrent startup creates duplicate index on shared DB.",
                    }
                ],
            )
        if "/pulls/7/comments" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 301,
                        "pull_request_review_id": 20,
                        "user": {"login": "coderabbitai[bot]"},
                        "created_at": "2026-06-01T10:01:01Z",
                        "path": "reports.py",
                        "line": 22,
                        "body": "CREATE INDEX lacks IF NOT EXISTS.",
                    },
                    {
                        "id": 302,
                        "pull_request_review_id": 20,
                        "user": {"login": "coderabbitai[bot]"},
                        "created_at": "2026-06-01T10:01:02Z",
                        "path": "reports.py",
                        "line": 22,
                        "body": "Review in progress...",  # chatter excluded
                    },
                ],
            )
        if "/issues/7/comments" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 401,
                        "user": {"login": "coderabbitai[bot]"},
                        "created_at": "2026-06-01T10:02:00Z",
                        "body": "Standalone walkthrough summary (no commit link).",
                    }
                ],
            )
        return httpx.Response(404)

    res = await collect_github_pr_review(
        experiment_id=exp_id,
        trial_id=trial_id,
        repository="org/allowed-repo",
        pr_number=7,
        bot_login="coderabbitai[bot]",
        expected_base_sha="1" * 40,
        context_receipt="custom-rule-v1",
        transport=httpx.MockTransport(gh_handler),
    )
    assert res["status"] == "completed"
    assert res["summary"]["completion_receipt_present"] is True
    assert res["summary"]["base_verified_against_manifest"] is True
    assert res["summary"]["standalone_issue_comments_count"] == 1
    assert res["summary"]["context_verified"] == "yes"
    clear_settings_cache()
