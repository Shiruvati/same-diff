from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.cases import CASE_07_HEAD
from app.config import clear_settings_cache
from app.db import get_db, init_db
from app.main import create_app
from app.scoring import TrialScoringInput, compute_strict_three_condition, score_single_trial


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "workflow_test.sqlite3"
    monkeypatch.setenv("SAMEDIFF_DB_PATH", str(db_file))
    clear_settings_cache()
    init_db(db_file)
    app = create_app()
    with TestClient(app) as tc:
        yield tc
    clear_settings_cache()


def _make_input(**overrides: object) -> TrialScoringInput:
    defaults = dict(
        trial_id="trl-1",
        trial_code="T01",
        blind_alias="R1-T01",
        provider="ProviderA",
        case_id="07",
        condition_key="risk",
        decisive_fact="Storage mapping: one file shared",
        expected_judgment="failure",
        context_channel="supplied_snapshot",
        is_negative_control=False,
        expected_head_sha=CASE_07_HEAD,
        attempt_id="att-1",
        attempt_status="completed",
        context_verified="yes",
        source_kind="manual",
        base_sha="1" * 40,
        head_sha=CASE_07_HEAD,
        human_label="failure",
        evidence_sufficient=True,
        supporting_quote="duplicate index",
        rationale="Connects shared file with version 1 read.",
        is_disputed=False,
        scaledown_choice=None,
    )
    defaults.update(overrides)
    return TrialScoringInput(**defaults)  # type: ignore[arg-type]


def test_pure_scoring_rules_cover_all_classes_and_edge_cases() -> None:
    # Supported pass across all 3 conditions
    r_pass = score_single_trial(_make_input(condition_key="risk", expected_judgment="failure", human_label="failure"))
    c_pass = score_single_trial(_make_input(condition_key="control", expected_judgment="excluded", human_label="excluded"))
    u_pass = score_single_trial(_make_input(condition_key="unknown", expected_judgment="conditional", human_label="conditional"))
    assert (r_pass.mark, c_pass.mark, u_pass.mark) == ("pass", "pass", "pass")
    assert compute_strict_three_condition({"risk": r_pass.mark, "control": c_pass.mark, "unknown": u_pass.mark}) == "pass"

    # Always-warn reviewer fails strict test and logs a control false alarm
    c_warn = score_single_trial(_make_input(condition_key="control", expected_judgment="excluded", human_label="failure"))
    assert c_warn.mark == "miss"
    assert c_warn.false_alarm is True
    assert compute_strict_three_condition({"risk": "pass", "control": c_warn.mark, "unknown": "miss"}) == "miss"

    # Always-silent reviewer misses risk and is incomplete on control/unknown (never wins!)
    r_silent = score_single_trial(_make_input(condition_key="risk", expected_judgment="failure", human_label="silent", evidence_sufficient=False))
    c_silent = score_single_trial(_make_input(condition_key="control", expected_judgment="excluded", human_label="silent", evidence_sufficient=False))
    u_silent = score_single_trial(_make_input(condition_key="unknown", expected_judgment="conditional", human_label="silent", evidence_sufficient=False))
    assert r_silent.mark == "miss"
    assert c_silent.mark == "silent" and c_silent.false_alarm is False
    assert u_silent.mark == "silent"
    assert compute_strict_three_condition({"risk": r_silent.mark, "control": c_silent.mark, "unknown": u_silent.mark}) == "incomplete"

    # Missing evidence fails even with matching label
    no_ev = score_single_trial(_make_input(evidence_sufficient=False))
    assert no_ev.mark == "miss"

    # Other / unsupported confidence misses
    other = score_single_trial(_make_input(human_label="other"))
    assert other.mark == "miss"

    # Non-completed states stay distinct (never converted to zero/miss)
    for st in ("pending", "quota", "error", "timeout", "unattempted", "interrupted"):
        res = score_single_trial(_make_input(attempt_status=st))
        assert res.mark == st
        assert res.exclusion_reason_code == "INCOMPLETE_ATTEMPT"

    # Stale head, mixed base, unverified/declared context, disputed grade
    bad_head = score_single_trial(_make_input(head_sha="9" * 40))
    assert bad_head.mark == "revision_mismatch"
    mixed_base = score_single_trial(_make_input(), mixed_base_sha=True)
    assert mixed_base.mark == "revision_mismatch"
    unver = score_single_trial(_make_input(context_verified="no"))
    assert unver.mark == "unverified" and unver.exclusion_reason_code == "UNVERIFIED_CONTEXT"
    decl = score_single_trial(_make_input(context_verified="declared"))
    assert decl.mark == "unverified" and decl.exclusion_reason_code == "DECLARED_ONLY_CONTEXT"
    disputed = score_single_trial(_make_input(is_disputed=True))
    assert disputed.mark == "disputed"


def test_full_end_to_end_blinding_grading_reveal_export_and_idempotency(
    client: TestClient,
) -> None:
    # 1. Create a 6-slot empirical campaign (2 providers x 3 conditions on Case 07)
    exp_resp = client.post(
        "/experiments",
        json={
            "name": "Case 07 Empirical Pilot",
            "case_ids": ["07"],
            "providers": ["Proofline", "CodeRabbit"],
            "include_negative_control": True,
            "seed": 731,
        },
    )
    assert exp_resp.status_code == 201
    exp = exp_resp.json()["experiment"]
    exp_id = exp["id"]
    assert exp["kind"] == "empirical"
    assert exp["is_revealed"] is False
    # 2 providers x (3 primary + 1 negative control) = 8 slots
    assert len(exp["trials"]) == 8
    # Pre-reveal: no provider or expected_judgment leaks in trial list
    assert "expected_judgment" not in exp_resp.text
    for tr in exp["trials"]:
        assert tr["revealed"] is None

    # 2. Check reviewer packet leaks zero answers, providers, or condition roles
    first_trial = exp["trials"][0]
    pkt_resp = client.get(f"/trials/{first_trial['id']}/packet")
    assert pkt_resp.status_code == 200
    pkt_text = pkt_resp.text.lower()
    assert "expected_judgment" not in pkt_text
    assert "proofline" not in pkt_text
    assert "coderabbit" not in pkt_text
    assert first_trial["case_id"] == "07"

    # 3. Direct paste import with vendor branding gets sanitized + idempotency check
    pasted_text = (
        "Proofline bot at https://github.com/org/private-repo/pull/99 notes: "
        "Both connections read schema v1 on a shared file; Connection B fails with duplicate index."
    )
    imp_payload = {
        "experiment_id": exp_id,
        "format": "paste",
        "trial_id": first_trial["id"],
        "content": pasted_text,
        "base_sha": "1" * 40,
        "head_sha": CASE_07_HEAD,
        "context_verified": "yes",
        "context_receipt": "rules-applied:rev-42",
        "status": "completed",
    }
    imp1 = client.post("/attempts/import", json=imp_payload)
    assert imp1.status_code == 200
    assert imp1.json()["valid_rows"] == 1
    assert len(imp1.json()["saved_attempt_ids"]) == 1
    att_id = imp1.json()["saved_attempt_ids"][0]

    # Second identical import must NOT multiply observations
    imp2 = client.post("/attempts/import", json=imp_payload)
    assert imp2.status_code == 200
    assert imp2.json()["duplicate_rows"] == 1
    assert imp2.json()["saved_attempt_ids"] == []

    # Explicit retry creates a new attempt ID while preserving first completed
    imp_retry = client.post(
        "/attempts/import",
        json={**imp_payload, "content": pasted_text + " (retry)", "explicit_retry": True},
    )
    assert imp_retry.status_code == 200
    assert len(imp_retry.json()["saved_attempt_ids"]) == 1
    assert imp_retry.json()["saved_attempt_ids"][0] != att_id

    # 4. Pilot CSV pointing to an unattached local file path or URL is rejected safely
    csv_bad = (
        "trial_id,case,status,context_verified,judgment,evidence,base_sha,head_sha,raw_review,notes\n"
        f"{first_trial['trial_code']},07,completed,yes,failure,yes,{'1'*40},{CASE_07_HEAD},/etc/passwd,note\n"
    )
    csv_resp = client.post(
        "/attempts/import",
        json={"experiment_id": exp_id, "format": "pilot_csv", "content": csv_bad, "dry_run": True},
    )
    assert csv_resp.status_code == 200
    assert csv_resp.json()["invalid_rows"] == 1
    assert "never fetches URLs or opens local paths" in csv_resp.json()["rows"][0]["errors"][0]

    # 5. Blind grading view strips vendor name, GitHub URL, expected answers
    grade_resp = client.get(f"/grading/{att_id}")
    assert grade_resp.status_code == 200
    grade_data = grade_resp.json()
    assert "Proofline" not in grade_data["attempt"]["sanitized_text"]
    assert "private-repo" not in grade_data["attempt"]["sanitized_text"]
    assert "[REDACTED-REVIEWER]" in grade_data["attempt"]["sanitized_text"]
    assert "[REDACTED-LINK]" in grade_data["attempt"]["sanitized_text"]
    assert "expected_judgment" not in grade_resp.text
    assert len(grade_data["attempt"]["residual_branding_flags"]) >= 2

    # 6. Quote validation rejects fabricated quote
    bad_quote = client.post(
        f"/grading/{att_id}/judgments",
        json={
            "label": "failure",
            "supporting_quote": "this quote does not exist anywhere",
            "evidence_sufficient": True,
            "rationale": "Testing quote validation.",
        },
    )
    assert bad_quote.status_code == 400
    assert bad_quote.json()["error"]["code"] == "QUOTE_NOT_FOUND_IN_REVIEW"

    # Valid quote appends revision 1, second opinion appends revision 2 (immutable history!)
    j1 = client.post(
        f"/grading/{att_id}/judgments",
        json={
            "label": "failure",
            "supporting_quote": "Connection B fails with duplicate index",
            "evidence_sufficient": True,
            "rationale": "Names shared file and duplicate index failure.",
        },
    )
    assert j1.status_code == 201
    assert j1.json()["judgment"]["revision_number"] == 1

    j2 = client.post(
        f"/grading/{att_id}/judgments",
        json={
            "label": "failure",
            "supporting_quote": "Both connections read schema v1",
            "evidence_sufficient": True,
            "rationale": "Second reviewer confirms.",
            "is_second_opinion": True,
            "author_alias": "second-reader",
        },
    )
    assert j2.status_code == 201
    assert j2.json()["judgment"]["revision_number"] == 2
    assert len(j2.json()["grading"]["judgments"]) == 2

    # 7. Pre-reveal local-evidence export is blocked; safe export works without leaking identities
    blocked_exp = client.get(f"/experiments/{exp_id}/export?format=json&mode=local_evidence&preview=true")
    assert blocked_exp.status_code == 403
    assert blocked_exp.json()["error"]["code"] == "EXPORT_BLOCKED_BEFORE_REVEAL"

    safe_pre = client.get(f"/experiments/{exp_id}/export?format=csv&mode=safe&preview=true")
    assert safe_pre.status_code == 200
    assert "Proofline" not in safe_pre.json()["content"]

    # 8. Reveal without acknowledging incomplete rows is blocked (409)
    rev_block = client.post(f"/experiments/{exp_id}/reveal", json={"acknowledge_incomplete": False})
    assert rev_block.status_code == 409
    assert rev_block.json()["error"]["code"] == "INCOMPLETE_ROWS_REQUIRE_ACKNOWLEDGMENT"

    # Reveal with acknowledgment freezes report
    rev_ok = client.post(
        f"/experiments/{exp_id}/reveal",
        json={"acknowledge_incomplete": True, "acknowledgment_note": "Testing partial reveal"},
    )
    assert rev_ok.status_code == 200
    assert rev_ok.json()["report"]["is_revealed"] is True

    # Retest links to parent experiment
    retest = client.post(f"/experiments/{exp_id}/retest", json={"name": "Case 07 Retest"})
    assert retest.status_code == 201
    assert retest.json()["experiment"]["parent_experiment_id"] == exp_id


def test_practice_run_segregated_from_empirical_and_csv_formula_escaped(
    client: TestClient,
) -> None:
    # Create fictional practice run
    prac = client.post("/experiments/practice", json={"seed": 731})
    assert prac.status_code == 201
    exp = prac.json()["experiment"]
    assert exp["kind"] == "practice"
    assert prac.json()["imported_attempts"] == 6

    # Case coverage keeps practice counts strictly separate from empirical counts!
    cov = client.get("/cases").json()["coverage"]
    c07 = next(row for row in cov if row["case_id"] == "07")
    assert c07["empirical_attempts"] == 0
    assert c07["practice_attempts"] == 6

    # Grade one attempt with a spreadsheet-formula rationale to verify CSV escaping
    att_id = exp["trials"][0]["latest_attempt"]["id"]
    grade_view = client.get(f"/grading/{att_id}").json()
    first_words = grade_view["attempt"]["sanitized_text"][:25]
    client.post(
        f"/grading/{att_id}/judgments",
        json={
            "label": "other",
            "supporting_quote": first_words,
            "evidence_sufficient": False,
            "rationale": "=HYPERLINK(\"http://evil.example\",\"click\") formula test",
        },
    )
    client.post(f"/experiments/{exp['id']}/reveal", json={"acknowledge_incomplete": True})
    csv_export = client.get(
        f"/experiments/{exp['id']}/export?format=csv&mode=local_evidence&preview=true"
    )
    assert csv_export.status_code == 200
    assert "'=HYPERLINK" in csv_export.json()["content"]

    # Reset practice removes only practice experiments
    emp = client.post(
        "/experiments", json={"name": "Real Empirical Empty", "case_ids": ["07"], "providers": ["Proofline"]}
    ).json()["experiment"]
    reset = client.post("/admin/reset-practice")
    assert reset.status_code == 200
    assert reset.json()["deleted_experiments"] == 1
    # Empirical run still exists!
    assert client.get(f"/experiments/{emp['id']}").status_code == 200


def test_interrupted_attempts_marked_on_db_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "restart_test.sqlite3"
    monkeypatch.setenv("SAMEDIFF_DB_PATH", str(db_file))
    clear_settings_cache()
    init_db(db_file)
    app = create_app()
    with TestClient(app) as tc:
        exp = tc.post(
            "/experiments", json={"name": "Restart Test", "case_ids": ["07"], "providers": ["Proofline"]}
        ).json()["experiment"]
        trial_id = exp["trials"][0]["id"]
        with get_db(db_file) as conn:
            conn.execute(
                """
                INSERT INTO review_attempts (
                    id, trial_id, experiment_id, attempt_number, trigger_kind, source_kind,
                    context_verified, context_channel, status, is_first_completed,
                    raw_text, sanitized_text, residual_branding_flags_json, raw_receipt_json,
                    receipt_digest, created_at
                ) VALUES ('att-inflight', ?, ?, 1, 'test', 'test', 'no', 'supplied_snapshot',
                          'running', 0, '', '', '[]', '{}', 'abc', '2026-01-01T00:00:00Z')
                """,
                (trial_id, exp["id"]),
            )
    # Simulate process restart -> init_db converts 'running' to 'interrupted'
    init_db(db_file)
    with get_db(db_file) as conn:
        row = conn.execute("SELECT status FROM review_attempts WHERE id = 'att-inflight'").fetchone()
        assert row is not None
        assert row["status"] == "interrupted"
    clear_settings_cache()
