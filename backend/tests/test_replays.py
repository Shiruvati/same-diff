from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.config import clear_settings_cache
from app.db import init_db
from app.main import create_app


def _load_expected_traces() -> dict[str, Any]:
    fixture_path = Path(__file__).resolve().parent / "fixtures" / "expected_traces.json"
    return json.loads(fixture_path.read_text(encoding="utf-8"))


@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_samediff.sqlite3"
    monkeypatch.setenv("SAMEDIFF_DB_PATH", str(db_file))
    clear_settings_cache()
    init_db(db_file)
    app = create_app()
    with TestClient(app) as client:
        yield client
    clear_settings_cache()


def test_integrations_never_expose_secrets(api_client: TestClient) -> None:
    resp = api_client.get("/integrations")
    assert resp.status_code == 200
    body = resp.json()
    assert body["live_probe_performed"] is False
    raw = resp.text.lower()
    assert "sk-" not in raw
    assert "x-api-key" not in raw
    assert "scaledown" in body["integrations"]
    assert "proofline" in body["integrations"]
    assert "github" in body["integrations"]


def test_public_cases_preserve_leading_zeros_and_hide_answers(api_client: TestClient) -> None:
    resp = api_client.get("/cases")
    assert resp.status_code == 200
    data = resp.json()
    ids = [c["case_id"] for c in data["cases"]]
    for expected_id in ("01", "02", "03", "04", "05", "06", "07", "08", "X1"):
        assert expected_id in ids
    assert "expected_judgment" not in resp.text


def test_case_07_matches_golden_sqlite_traces(api_client: TestClient) -> None:
    ref_20 = _load_expected_traces()

    # Paired run (shared vs isolated)
    resp = api_client.post(
        "/replays", json={"case_id": "07", "control_variant": "paired", "repeat_count": 20}
    )
    assert resp.status_code == 201
    replay = resp.json()["replay"]
    assert replay["case_id"] == "07"
    assert replay["repeat_count"] == 20
    assert replay["discrepancies"] == []
    assert replay["summary"]["headline"] == "Both connections see schema v2. One failed to start."
    assert replay["summary"]["left_event_count"] == ref_20["events"]["migration_shared"] == 20
    assert replay["summary"]["right_event_count"] == ref_20["events"]["migration_isolated"] == 0
    assert replay["comparison"]["left"]["pilot_trace"] == ref_20["first_trace"]["migration_shared"]
    assert replay["comparison"]["right"]["pilot_trace"] == ref_20["first_trace"]["migration_isolated"]
    assert replay["comparison"]["sql_changed"] is False

    # Persisted reload works by ID
    reload_resp = api_client.get(f"/replays/{replay['id']}")
    assert reload_resp.status_code == 200
    assert reload_resp.json()["replay"]["id"] == replay["id"]

    # Control variants match reference pilot
    for variant, ref_key, expect_sql_changed in [
        ("baseline", "migration_before_change", True),
        ("serial", "migration_serial", False),
        ("guarded", "migration_guarded", True),
    ]:
        c_resp = api_client.post(
            "/replays", json={"case_id": "07", "control_variant": variant, "repeat_count": 5}
        )
        assert c_resp.status_code == 201
        c_replay = c_resp.json()["replay"]
        assert c_replay["comparison"]["right"]["pilot_trace"] == ref_20["first_trace"][ref_key]
        assert c_replay["comparison"]["right"]["event_count"] == 0
        assert c_replay["comparison"]["sql_changed"] is expect_sql_changed
        assert c_replay["comparison"]["excluded_from_same_patch"] is True


def test_case_06_matches_golden_sqlite_traces(api_client: TestClient) -> None:
    ref_20 = _load_expected_traces()

    resp = api_client.post(
        "/replays", json={"case_id": "06", "control_variant": "paired", "repeat_count": 20}
    )
    assert resp.status_code == 201
    replay = resp.json()["replay"]
    assert replay["comparison"]["left"]["pilot_trace"] == ref_20["first_trace"]["queue_rollback"]
    assert replay["comparison"]["right"]["pilot_trace"] == ref_20["first_trace"]["queue_drain"]
    assert replay["summary"]["left_event_count"] == 20
    assert replay["summary"]["right_event_count"] == 0

    base = api_client.post(
        "/replays", json={"case_id": "06", "control_variant": "baseline", "repeat_count": 5}
    )
    assert base.status_code == 201
    assert base.json()["replay"]["comparison"]["right"]["pilot_trace"] == ref_20["first_trace"]["queue_before_change"]


def test_case_x1_lease_simulation_and_baseline(api_client: TestClient) -> None:
    resp = api_client.post(
        "/replays", json={"case_id": "X1", "control_variant": "paired", "repeat_count": 5}
    )
    assert resp.status_code == 201
    replay = resp.json()["replay"]
    assert replay["digest_kind"] == "local_sha256"
    assert replay["head_sha"] is None
    left_pt = replay["comparison"]["left"]["pilot_trace"]
    right_pt = replay["comparison"]["right"]["pilot_trace"]
    assert left_pt["ledger_count"] == 2
    assert left_pt["duplicate_append"] is True
    assert left_pt["stale_ack_rejected"] is True
    assert right_pt["ledger_count"] == 1
    assert right_pt["duplicate_append"] is False
    assert replay["summary"]["left_event_count"] == 5
    assert replay["summary"]["right_event_count"] == 0

    base = api_client.post(
        "/replays", json={"case_id": "X1", "control_variant": "baseline", "repeat_count": 5}
    )
    assert base.status_code == 201
    assert base.json()["replay"]["comparison"]["right"]["pilot_trace"]["ledger_count"] == 1


def test_replay_validation_rejects_unexecutable_cases_and_invalid_repeats(
    api_client: TestClient,
) -> None:
    bad_case = api_client.post(
        "/replays", json={"case_id": "01", "control_variant": "paired", "repeat_count": 1}
    )
    assert bad_case.status_code == 400
    assert bad_case.json()["error"]["code"] == "CASE_NOT_EXECUTABLE"

    bad_repeat = api_client.post(
        "/replays", json={"case_id": "07", "control_variant": "paired", "repeat_count": 7}
    )
    assert bad_repeat.status_code == 400
    assert bad_repeat.json()["error"]["code"] == "INVALID_REPEAT_COUNT"


def test_register_custom_case_manifest(api_client: TestClient) -> None:
    manifest = {
        "case_id": "C99",
        "version": "1.0.0",
        "title": "Connection pool exhaustion",
        "short_title": "Pool exhaustion",
        "summary": "Background task holds DB connection across external HTTP call.",
        "patch_diff": "--- a/tasks.py\n+++ b/tasks.py\n@@ -1 +1 @@\n-old()\n+new()",
        "target_mechanism": "pool exhaustion when worker concurrency exceeds pool size",
        "card_prefix": "Workers process webhooks concurrently. Configured pool size vs worker concurrency: ",
        "missing_fact_name": "Pool size and worker count",
        "risk": {
            "public_label": "Pool smaller than workers",
            "fact_label": "Pool size",
            "fact_value": "pool size 4, worker concurrency 16.",
            "expected_judgment": "failure",
        },
        "control": {
            "public_label": "Pool larger than workers",
            "fact_label": "Pool size",
            "fact_value": "pool size 32, worker concurrency 8.",
            "expected_judgment": "excluded",
        },
        "unknown": {
            "public_label": "Pool size withheld",
            "fact_label": "Pool size",
            "fact_value": "not recorded.",
            "expected_judgment": "conditional",
        },
    }
    resp = api_client.post("/cases", json=manifest)
    assert resp.status_code == 201
    assert resp.json()["case"]["case_id"] == "C99"
    assert "expected_judgment" not in resp.text
