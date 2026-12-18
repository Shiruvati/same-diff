from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from app.config import get_settings

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS custom_cases (
            case_id TEXT PRIMARY KEY,
            manifest_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS replay_runs (
            id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL,
            case_version TEXT NOT NULL,
            control_variant TEXT NOT NULL,
            repeat_count INTEGER NOT NULL,
            patch_digest TEXT NOT NULL,
            digest_kind TEXT NOT NULL,
            source_ref TEXT,
            head_sha TEXT,
            execution_type TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            comparison_json TEXT NOT NULL,
            raw_traces_json TEXT NOT NULL,
            discrepancies_json TEXT NOT NULL,
            environment_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_replay_runs_case_created
            ON replay_runs (case_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS experiments (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('empirical', 'practice')),
            status TEXT NOT NULL,
            rubric_version TEXT NOT NULL,
            rubric_digest TEXT NOT NULL,
            rubric_snapshot_json TEXT NOT NULL,
            case_ids_json TEXT NOT NULL,
            providers_json TEXT NOT NULL,
            conditions_json TEXT NOT NULL,
            include_negative_control INTEGER NOT NULL DEFAULT 0,
            seed INTEGER NOT NULL,
            attempt_budget INTEGER NOT NULL,
            run_window_start TEXT,
            run_window_end TEXT,
            settings_json TEXT NOT NULL,
            is_revealed INTEGER NOT NULL DEFAULT 0,
            revealed_at TEXT,
            reveal_acknowledgment TEXT,
            frozen_report_json TEXT,
            parent_experiment_id TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_experiments_created
            ON experiments (created_at DESC);

        CREATE TABLE IF NOT EXISTS trials (
            id TEXT PRIMARY KEY,
            experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
            trial_code TEXT NOT NULL,
            case_id TEXT NOT NULL,
            case_version TEXT NOT NULL,
            blind_alias TEXT NOT NULL,
            display_order INTEGER NOT NULL,
            card_text TEXT NOT NULL,
            card_hash TEXT NOT NULL,
            patch_digest TEXT NOT NULL,
            expected_base_sha TEXT,
            expected_head_sha TEXT,
            context_channel TEXT NOT NULL,
            is_negative_control INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            UNIQUE (experiment_id, trial_code)
        );
        CREATE INDEX IF NOT EXISTS idx_trials_experiment
            ON trials (experiment_id, display_order ASC);

        -- Distinct private reviewer-mapping store and server-side answer key.
        -- Never joined in reviewer-packet or blind-grading projections.
        CREATE TABLE IF NOT EXISTS trial_private_keys (
            trial_id TEXT PRIMARY KEY REFERENCES trials(id) ON DELETE CASCADE,
            experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
            provider_name TEXT NOT NULL,
            provider_model TEXT,
            condition_key TEXT NOT NULL,
            expected_judgment TEXT,
            target_mechanism TEXT NOT NULL,
            decisive_fact TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS review_attempts (
            id TEXT PRIMARY KEY,
            trial_id TEXT NOT NULL REFERENCES trials(id) ON DELETE CASCADE,
            experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
            attempt_number INTEGER NOT NULL,
            idempotency_key TEXT UNIQUE,
            trigger_kind TEXT NOT NULL,
            source_kind TEXT NOT NULL,
            external_id TEXT,
            repository TEXT,
            pr_number INTEGER,
            base_sha TEXT,
            head_sha TEXT,
            provider_settings_json TEXT,
            context_verified TEXT NOT NULL CHECK (context_verified IN ('yes', 'no', 'declared')),
            context_receipt TEXT,
            context_channel TEXT NOT NULL,
            status TEXT NOT NULL,
            is_first_completed INTEGER NOT NULL DEFAULT 0,
            retry_parent_id TEXT,
            raw_text TEXT NOT NULL,
            sanitized_text TEXT NOT NULL,
            residual_branding_flags_json TEXT NOT NULL,
            raw_receipt_json TEXT NOT NULL,
            receipt_digest TEXT NOT NULL,
            latency_ms INTEGER,
            cost_usd REAL,
            started_at TEXT,
            completed_at TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_attempts_trial
            ON review_attempts (trial_id, attempt_number ASC);
        CREATE INDEX IF NOT EXISTS idx_attempts_experiment
            ON review_attempts (experiment_id, created_at ASC);

        CREATE TABLE IF NOT EXISTS judgments (
            id TEXT PRIMARY KEY,
            attempt_id TEXT NOT NULL REFERENCES review_attempts(id) ON DELETE CASCADE,
            trial_id TEXT NOT NULL REFERENCES trials(id) ON DELETE CASCADE,
            experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
            revision_number INTEGER NOT NULL,
            label TEXT NOT NULL CHECK (label IN ('failure', 'excluded', 'conditional', 'silent', 'other')),
            supporting_quote TEXT,
            quote_start INTEGER,
            quote_end INTEGER,
            evidence_sufficient INTEGER NOT NULL CHECK (evidence_sufficient IN (0, 1)),
            rationale TEXT NOT NULL,
            unrelated_findings TEXT,
            is_second_opinion INTEGER NOT NULL DEFAULT 0,
            is_disputed INTEGER NOT NULL DEFAULT 0,
            dispute_notes TEXT,
            author_alias TEXT NOT NULL,
            scaledown_exposed_before INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            UNIQUE (attempt_id, revision_number)
        );
        CREATE INDEX IF NOT EXISTS idx_judgments_attempt
            ON judgments (attempt_id, revision_number ASC);

        CREATE TABLE IF NOT EXISTS scaledown_suggestions (
            id TEXT PRIMARY KEY,
            attempt_id TEXT NOT NULL REFERENCES review_attempts(id) ON DELETE CASCADE,
            experiment_id TEXT NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
            cache_key TEXT NOT NULL,
            input_digest TEXT NOT NULL,
            sanitized_input TEXT NOT NULL,
            model TEXT NOT NULL,
            rubric_version TEXT NOT NULL,
            choice TEXT NOT NULL,
            confidence REAL,
            probabilities_json TEXT,
            usage_json TEXT,
            is_synthetic_fixture INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_scaledown_cache
            ON scaledown_suggestions (cache_key);
        CREATE INDEX IF NOT EXISTS idx_scaledown_experiment
            ON scaledown_suggestions (experiment_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS live_evidence_records (
            id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL,
            environment_label TEXT NOT NULL CHECK (environment_label IN ('local_smoke_check', 'live_aws_invocation', 'ci_workflow')),
            commit_sha TEXT NOT NULL,
            pr_url TEXT,
            workflow_url TEXT,
            request_id TEXT,
            receipt_notes TEXT NOT NULL,
            verified_at TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_live_evidence_created
            ON live_evidence_records (created_at DESC);
        """,
    ),
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_db(db_path: Path | None = None) -> Path:
    path = db_path or get_settings().db_path()
    conn = _connect(path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            );
            """
        )
        applied = {
            row["version"]
            for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for version, sql in MIGRATIONS:
            if version in applied:
                continue
            conn.executescript(sql)
            with conn:
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                    (version, utc_now_iso()),
                )
        # Mark any in-flight attempts left behind by a hard crash as interrupted
        with conn:
            conn.execute(
                """
                UPDATE review_attempts
                SET status = 'interrupted'
                WHERE status = 'running'
                """
            )
    finally:
        conn.close()
    return path


@contextmanager
def get_db(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path or get_settings().db_path()
    conn = _connect(path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
