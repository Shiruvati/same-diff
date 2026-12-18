from __future__ import annotations

from pathlib import Path
import tempfile

from fastapi.testclient import TestClient
import pytest

from app.cases import CASE_07_HEAD
from app.config import clear_settings_cache
from app.db import init_db
from app.main import create_app
from app.replays import run_case_07_single


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "openapi_test.sqlite3"
    monkeypatch.setenv("SAMEDIFF_DB_PATH", str(db_file))
    clear_settings_cache()
    init_db(db_file)
    app = create_app()
    with TestClient(app) as tc:
        yield tc
    clear_settings_cache()


def test_openapi_declares_all_required_routes(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    paths = set(schema["paths"].keys())
    expected = {
        "/health",
        "/integrations",
        "/cases",
        "/cases/{case_id}",
        "/replays",
        "/replays/{replay_id}",
        "/experiments",
        "/experiments/{experiment_id}",
        "/experiments/practice",
        "/experiments/{experiment_id}/retest",
        "/trials/{trial_id}/packet",
        "/attempts/import",
        "/attempts/capture",
        "/grading/{attempt_id}",
        "/grading/{attempt_id}/judgments",
        "/grading/{attempt_id}/suggest",
        "/experiments/{experiment_id}/reveal",
        "/experiments/{experiment_id}/report",
        "/experiments/{experiment_id}/export",
        "/live-evidence",
        "/admin/reset-practice",
    }
    missing = expected - paths
    assert not missing, f"Missing OpenAPI routes: {missing}"


def test_case_07_temp_directories_clean_up_without_leaks() -> None:
    tmp_root = Path(tempfile.gettempdir())
    before = {p.name for p in tmp_root.glob("samediff-c07-*")}
    for _ in range(5):
        run_case_07_single(shared=True)
        run_case_07_single(shared=False)
    after = {p.name for p in tmp_root.glob("samediff-c07-*")}
    assert after == before


def test_live_evidence_records_distinguish_local_smoke_from_aws(client: TestClient) -> None:
    bad_sha = client.post(
        "/live-evidence",
        json={
            "case_id": "07",
            "environment_label": "local_smoke_check",
            "commit_sha": "not-a-sha",
            "receipt_notes": "Invalid SHA test",
        },
    )
    assert bad_sha.status_code == 422

    ok = client.post(
        "/live-evidence",
        json={
            "case_id": "07",
            "environment_label": "local_smoke_check",
            "commit_sha": CASE_07_HEAD,
            "request_id": "local-smoke-001",
            "receipt_notes": "Local handler smoke test only; does not prove AWS shared-file race.",
        },
    )
    assert ok.status_code == 201
    listed = client.get("/live-evidence").json()["records"]
    assert len(listed) == 1
    assert listed[0]["environment_label"] == "local_smoke_check"
