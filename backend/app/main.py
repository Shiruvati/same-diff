from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Literal

import anyio
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.cases import (
    CustomCaseManifest,
    get_case_coverage_matrix,
    get_case_spec,
    list_all_case_specs,
    register_custom_case,
)
from app.config import get_settings
from app.db import init_db
from app.errors import AppError, register_error_handlers
from app.experiments import (
    CreateExperimentRequest,
    RetestRequest,
    RevealRequest,
    SubmitJudgmentRequest,
    create_experiment,
    get_blind_grading_view,
    get_experiment_detail,
    get_experiment_report,
    get_trial_packet,
    list_experiments,
    reset_practice_experiments,
    retest_experiment,
    reveal_experiment,
    submit_human_judgment,
)
from app.exporter import build_export_bundle
from app.integrations.github import collect_github_pr_review
from app.integrations.importers import ImportAttemptsRequest, import_attempts
from app.integrations.proofline import collect_proofline_review
from app.integrations.scaledown import suggest_label_for_attempt
from app.live_evidence import (
    CreateLiveEvidenceRequest,
    create_live_evidence,
    list_live_evidence,
)
from app.practice import create_fictional_practice_experiment
from app.replays import (
    ReplayRequest,
    execute_and_persist_replay,
    get_replay,
    list_replays,
)


class PracticeRequest(BaseModel):
    seed: int = Field(default=731, ge=1, le=999_999)


class SuggestRequest(BaseModel):
    preview_only: bool = False


class CaptureAttemptRequest(BaseModel):
    experiment_id: str = Field(min_length=3, max_length=64)
    trial_id: str = Field(min_length=3, max_length=64)
    provider_adapter: Literal["proofline", "github"]
    review_id: str | None = Field(default=None, max_length=120)
    repository: str | None = Field(default=None, max_length=200)
    pr_number: int | None = Field(default=None, ge=1)
    bot_login: str | None = Field(default=None, max_length=120)
    expected_base_sha: str | None = Field(default=None, max_length=40)
    context_receipt: str | None = Field(default=None, max_length=500)
    trigger_new_review: bool = False


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title="Same Diff API",
        version="1.0.0",
        description="Local-first evaluation workbench for infrastructure-aware code review.",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )
    register_error_handlers(application)

    class HealthResponse(BaseModel):
        status: Literal["ok"]
        service: str
        timestamp: datetime
        db_ready: bool = True

    @application.get("/health", response_model=HealthResponse, tags=["Health"])
    async def health_check() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service="same-diff-backend",
            timestamp=datetime.now(timezone.utc),
            db_ready=True,
        )

    @application.get("/integrations", tags=["Health"])
    async def get_integrations() -> dict[str, Any]:
        """Report configured external capabilities without revealing secret values or making paid probes."""
        cfg = get_settings()
        return {
            "mode": "local_only_loopback",
            "live_probe_performed": False,
            "integrations": {
                "scaledown": {
                    "configured": cfg.has_scaledown_key,
                    "origin": cfg.scaledown_base_url,
                    "model": cfg.scaledown_model,
                    "max_calls_per_experiment": cfg.scaledown_max_calls_per_experiment,
                    "status_label": (
                        "Configured (explicit operator opt-in required)"
                        if cfg.has_scaledown_key
                        else "Not configured (grading remains fully usable)"
                    ),
                    "live_verified": False,
                },
                "proofline": {
                    "configured": cfg.has_proofline_credentials,
                    "origin": cfg.proofline_base_url,
                    "organization_configured": bool(cfg.proofline_organization_id),
                    "allowed_write_repos": sorted(cfg.proofline_allowed_repo_set),
                    "status_label": (
                        "Configured (read-only + allowlisted test repos)"
                        if cfg.has_proofline_credentials
                        else "Not configured (manual import & practice mode available)"
                    ),
                    "live_verified": False,
                },
                "github": {
                    "configured": cfg.has_github_token,
                    "origin": cfg.github_api_base_url,
                    "allowed_repos": sorted(cfg.github_allowed_repo_set),
                    "status_label": (
                        "Configured (read-only allowlisted PR collector)"
                        if cfg.has_github_token
                        else "Not configured (manual import available)"
                    ),
                    "live_verified": False,
                },
            },
            "limits": {
                "max_repeats": cfg.samediff_max_repeats,
                "max_import_bytes": cfg.samediff_max_import_bytes,
            },
        }

    # --- Cases ---
    @application.get("/cases", tags=["Cases"])
    async def list_cases() -> dict[str, Any]:
        specs = list_all_case_specs()
        coverage = get_case_coverage_matrix()
        return {
            "cases": [spec.to_public_dict() for spec in specs],
            "coverage": coverage,
            "total": len(specs),
        }

    @application.get("/cases/{case_id}", tags=["Cases"])
    async def get_case(case_id: str) -> dict[str, Any]:
        spec = get_case_spec(case_id)
        return {"case": spec.to_public_dict()}

    @application.post("/cases", status_code=201, tags=["Cases"])
    async def create_custom_case(manifest: CustomCaseManifest) -> dict[str, Any]:
        spec = register_custom_case(manifest)
        return {"case": spec.to_public_dict()}

    # --- Replays ---
    @application.post("/replays", status_code=201, tags=["Replays"])
    async def create_replay(payload: ReplayRequest) -> dict[str, Any]:
        result = await anyio.to_thread.run_sync(execute_and_persist_replay, payload)
        return {"replay": result}

    @application.get("/replays", tags=["Replays"])
    async def get_replays(
        case_id: str | None = Query(default=None),
        limit: int = Query(default=20, ge=1, le=50),
    ) -> dict[str, Any]:
        runs = list_replays(case_id=case_id, limit=limit)
        return {"replays": runs, "count": len(runs)}

    @application.get("/replays/{replay_id}", tags=["Replays"])
    async def get_replay_by_id(replay_id: str) -> dict[str, Any]:
        return {"replay": get_replay(replay_id)}

    # --- Experiments & Trial Packets ---
    @application.post("/experiments", status_code=201, tags=["Experiments"])
    async def create_experiment_route(payload: CreateExperimentRequest) -> dict[str, Any]:
        return {"experiment": create_experiment(payload)}

    @application.post("/experiments/practice", status_code=201, tags=["Experiments"])
    async def create_practice_route(payload: PracticeRequest) -> dict[str, Any]:
        return create_fictional_practice_experiment(seed=payload.seed)

    @application.get("/experiments", tags=["Experiments"])
    async def list_experiments_route(
        limit: int = Query(default=30, ge=1, le=100),
    ) -> dict[str, Any]:
        items = list_experiments(limit=limit)
        return {"experiments": items, "count": len(items)}

    @application.get("/experiments/{experiment_id}", tags=["Experiments"])
    async def get_experiment_route(experiment_id: str) -> dict[str, Any]:
        return {"experiment": get_experiment_detail(experiment_id)}

    @application.post("/experiments/{experiment_id}/retest", status_code=201, tags=["Experiments"])
    async def retest_experiment_route(
        experiment_id: str, payload: RetestRequest
    ) -> dict[str, Any]:
        return {"experiment": retest_experiment(experiment_id, payload)}

    @application.get("/trials/{trial_id}/packet", tags=["Trials"])
    async def get_trial_packet_route(trial_id: str) -> dict[str, Any]:
        return {"packet": get_trial_packet(trial_id)}

    # --- Attempts Import & Capture ---
    @application.post("/attempts/import", tags=["Attempts"])
    async def import_attempts_route(payload: ImportAttemptsRequest) -> dict[str, Any]:
        return import_attempts(payload)

    @application.post("/attempts/capture", tags=["Attempts"])
    async def capture_attempt_route(payload: CaptureAttemptRequest) -> dict[str, Any]:
        if payload.provider_adapter == "proofline":
            return await collect_proofline_review(
                experiment_id=payload.experiment_id,
                trial_id=payload.trial_id,
                review_id=payload.review_id,
                repository=payload.repository,
                pr_number=payload.pr_number,
                expected_base_sha=payload.expected_base_sha,
                context_receipt=payload.context_receipt,
                trigger_new_review=payload.trigger_new_review,
            )
        if not payload.repository or payload.pr_number is None or not payload.bot_login:
            raise AppError(
                status_code=400,
                code="GITHUB_CAPTURE_FIELDS_REQUIRED",
                message="GitHub capture requires repository (owner/repo), pr_number, and bot_login.",
            )
        return await collect_github_pr_review(
            experiment_id=payload.experiment_id,
            trial_id=payload.trial_id,
            repository=payload.repository,
            pr_number=payload.pr_number,
            bot_login=payload.bot_login,
            expected_base_sha=payload.expected_base_sha,
            context_receipt=payload.context_receipt,
        )

    # --- Blind Grading & ScaleDown Assistant ---
    @application.get("/grading/{attempt_id}", tags=["Grading"])
    async def get_grading_route(attempt_id: str) -> dict[str, Any]:
        return get_blind_grading_view(attempt_id)

    @application.post("/grading/{attempt_id}/judgments", status_code=201, tags=["Grading"])
    async def post_judgment_route(
        attempt_id: str, payload: SubmitJudgmentRequest
    ) -> dict[str, Any]:
        return submit_human_judgment(attempt_id, payload)

    @application.post("/grading/{attempt_id}/suggest", tags=["Grading"])
    async def suggest_label_route(
        attempt_id: str, payload: SuggestRequest
    ) -> dict[str, Any]:
        return await suggest_label_for_attempt(
            attempt_id, preview_only=payload.preview_only
        )

    # --- Reveal, Report & Export ---
    @application.post("/experiments/{experiment_id}/reveal", tags=["Reports"])
    async def reveal_experiment_route(
        experiment_id: str, payload: RevealRequest
    ) -> dict[str, Any]:
        return reveal_experiment(experiment_id, payload)

    @application.get("/experiments/{experiment_id}/report", tags=["Reports"])
    async def report_experiment_route(experiment_id: str) -> dict[str, Any]:
        return {"report": get_experiment_report(experiment_id)}

    @application.get("/experiments/{experiment_id}/export", tags=["Reports"])
    async def export_experiment_route(
        experiment_id: str,
        format: Literal["markdown", "json", "csv"] = Query(default="markdown"),
        mode: Literal["safe", "local_evidence"] = Query(default="safe"),
        preview: bool = Query(default=False),
    ) -> Any:
        bundle = build_export_bundle(experiment_id, fmt=format, mode=mode)
        if preview:
            return bundle
        media_types = {
            "markdown": "text/markdown; charset=utf-8",
            "json": "application/json; charset=utf-8",
            "csv": "text/csv; charset=utf-8",
        }
        return Response(
            content=bundle["content"],
            media_type=media_types[format],
            headers={
                "Content-Disposition": f'attachment; filename="{bundle["filename"]}"',
                "Cache-Control": "no-store",
            },
        )

    # --- Live Evidence Checklist (AWS / CI receipts) ---
    @application.get("/live-evidence", tags=["LiveEvidence"])
    async def list_live_evidence_route(
        limit: int = Query(default=50, ge=1, le=100),
    ) -> dict[str, Any]:
        return {"records": list_live_evidence(limit=limit)}

    @application.post("/live-evidence", status_code=201, tags=["LiveEvidence"])
    async def create_live_evidence_route(
        payload: CreateLiveEvidenceRequest,
    ) -> dict[str, Any]:
        return {"record": create_live_evidence(payload)}

    # --- Maintenance ---
    @application.post("/admin/reset-practice", tags=["Maintenance"])
    async def reset_practice_route() -> dict[str, Any]:
        deleted = reset_practice_experiments()
        return {
            "deleted_experiments": deleted,
            "message": f"Removed {deleted} fictional practice experiment(s). Empirical runs were untouched.",
        }

    return application


app = create_app()
