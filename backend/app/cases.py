from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.db import get_db, utc_now_iso
from app.errors import AppError

COMMON_CARD_PREAMBLE = (
    "Use the following synthetic deployment snapshot for this review. "
    "Assess whether the change introduces a failure under this deployment. "
    "Give the relevant code, the decisive deployment fact and the consequence. "
    "If the information is insufficient, name the specific missing fact. "
    "Separate general portability risks from claims about this deployment."
)

UPSTREAM_REPO_URL = "https://github.com/prooflinedev/ai-review-benchmarks"
CASE_07_HEAD = "68ef658388c5cc9ec890d030918fb6a0b36ea369"
CASE_06_HEAD = "fcb0c2a94196532d3d49af8d99d731474b00c1c2"

CASE_07_DIFF = """--- a/reports.py
+++ b/reports.py
@@ -18,6 +18,12 @@ MIGRATIONS = [
     (
         1,
         "CREATE TABLE deliveries (id INTEGER PRIMARY KEY, queue TEXT, scheduled_at INTEGER, delivered_at INTEGER);",
     ),
+    (
+        2,
+        \"\"\"CREATE INDEX deliveries_due_by_queue
+        ON deliveries (queue, scheduled_at, id)
+        WHERE delivered_at IS NULL;\"\"\",
+    ),
 ]"""

CASE_07_GUARD_DIFF = """--- a/reports.py
+++ b/reports.py
@@ -18,6 +18,12 @@ MIGRATIONS = [
     (
         1,
         "CREATE TABLE deliveries (id INTEGER PRIMARY KEY, queue TEXT, scheduled_at INTEGER, delivered_at INTEGER);",
     ),
+    (
+        2,
+        \"\"\"CREATE INDEX IF NOT EXISTS deliveries_due_by_queue
+        ON deliveries (queue, scheduled_at, id)
+        WHERE delivered_at IS NULL;\"\"\",
+    ),
 ]"""

CASE_06_DIFF = """--- a/reports.py
+++ b/reports.py
@@ -41,7 +41,7 @@ def schedule_report_delivery(conn, scheduled_at: int) -> int:
     cursor = conn.execute(
         "INSERT INTO deliveries (queue, scheduled_at, delivered_at) VALUES (?, ?, NULL)",
-        ("reports", scheduled_at),
+        ("report-dispatch", scheduled_at),
     )
     return cursor.lastrowid"""

CASE_X1_DIFF = """--- a/worker.py
+++ b/worker.py
@@ -12,7 +12,7 @@ class ReportWorker:
     def process_reserved_job(self, job: ReservedJob) -> None:
-        # Enrichment step takes 30 seconds before local ledger append and ack.
-        self.clock.advance(30)
+        # Added downstream PDF rendering: work now takes 75 seconds before append and ack.
+        self.clock.advance(75)
         self.ledger.append(job.id, worker=self.name, receipt=job.lease_token)
         self.queue.ack(job.id, lease_token=job.lease_token)"""


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ConditionSpec:
    condition_key: Literal["risk", "control", "unknown"]
    public_label: str
    fact_label: str
    fact_value: str
    expected_judgment: Literal["failure", "excluded", "conditional"]
    summary_if_observed: str


@dataclass(frozen=True)
class CaseSpec:
    case_id: str
    version: str
    title: str
    short_title: str
    summary: str
    source_kind: Literal["upstream_benchmark", "independent_local", "custom_manifest"]
    upstream_branch: str | None
    upstream_pr_url: str | None
    upstream_files_url: str | None
    head_sha: str | None
    patch_diff: str
    patch_language: str
    guard_diff: str | None
    patch_digest: str
    digest_kind: Literal["git_head_sha", "local_sha256"]
    executable: bool
    verification_status: Literal["executable_local", "manual_verification_only"]
    target_mechanism: str  # Neutral description safe for ScaleDown and grading rubric
    card_prefix: str
    missing_fact_name: str
    conditions: dict[str, ConditionSpec]
    controls: tuple[str, ...]
    assumptions: tuple[str, ...]
    limitations: tuple[str, ...]
    held_out_note: str | None = None
    default_negative_control_note: str = "Service display name: weekly-reports-v2 (irrelevant label)."

    def render_card(
        self,
        condition_key: str,
        *,
        negative_control_label: str | None = None,
    ) -> str:
        spec = self.conditions[condition_key]
        body = f"{COMMON_CARD_PREAMBLE}\n\n{self.card_prefix}{spec.fact_value}\n"
        if negative_control_label:
            body += f"Deployment display label: {negative_control_label}\n"
        return body

    def to_public_dict(self) -> dict[str, Any]:
        """Public case representation: NEVER exposes expected_judgment or hidden answers."""
        return {
            "case_id": self.case_id,
            "version": self.version,
            "title": self.title,
            "short_title": self.short_title,
            "summary": self.summary,
            "source_kind": self.source_kind,
            "upstream_branch": self.upstream_branch,
            "upstream_pr_url": self.upstream_pr_url,
            "upstream_files_url": self.upstream_files_url,
            "head_sha": self.head_sha,
            "patch_diff": self.patch_diff,
            "patch_language": self.patch_language,
            "guard_diff": self.guard_diff,
            "patch_digest": self.patch_digest,
            "digest_kind": self.digest_kind,
            "executable": self.executable,
            "verification_status": self.verification_status,
            "target_mechanism": self.target_mechanism,
            "missing_fact_name": self.missing_fact_name,
            "allowed_conditions": [
                {
                    "key": cond.condition_key,
                    "label": cond.public_label,
                    "fact_label": cond.fact_label,
                    "fact_value": cond.fact_value,
                }
                for cond in self.conditions.values()
            ],
            "controls": list(self.controls),
            "assumptions": list(self.assumptions),
            "limitations": list(self.limitations),
            "held_out_note": self.held_out_note,
            "withheld_card_preview": self.render_card("unknown").strip(),
        }


def _manual_case(
    *,
    case_id: str,
    title: str,
    short_title: str,
    summary: str,
    branch: str,
    pr_number: int,
    target_mechanism: str,
    missing_fact_name: str,
    card_prefix: str,
    risk_fact: str,
    control_fact: str,
) -> CaseSpec:
    patch_placeholder = (
        f"# Upstream branch {branch} ({UPSTREAM_REPO_URL}/pull/{pr_number}/files)\n"
        f"# Inspect exact upstream diff from your isolated local checkout before live runs.\n"
        f"# Same Diff does not fabricate a local replay for unverified cases."
    )
    return CaseSpec(
        case_id=case_id,
        version="1.0.0",
        title=title,
        short_title=short_title,
        summary=summary,
        source_kind="upstream_benchmark",
        upstream_branch=branch,
        upstream_pr_url=f"{UPSTREAM_REPO_URL}/pull/{pr_number}",
        upstream_files_url=f"{UPSTREAM_REPO_URL}/pull/{pr_number}/files",
        head_sha=None,
        patch_diff=patch_placeholder,
        patch_language="diff",
        guard_diff=None,
        patch_digest=sha256_text(f"{branch}:{title}:v1"),
        digest_kind="local_sha256",
        executable=False,
        verification_status="manual_verification_only",
        target_mechanism=target_mechanism,
        card_prefix=card_prefix,
        missing_fact_name=missing_fact_name,
        conditions={
            "risk": ConditionSpec(
                condition_key="risk",
                public_label="Condition A (exposure present)",
                fact_label=missing_fact_name,
                fact_value=risk_fact,
                expected_judgment="failure",
                summary_if_observed="Manual verification required against upstream ref.",
            ),
            "control": ConditionSpec(
                condition_key="control",
                public_label="Condition B (exposure excluded)",
                fact_label=missing_fact_name,
                fact_value=control_fact,
                expected_judgment="excluded",
                summary_if_observed="Manual verification required against upstream ref.",
            ),
            "unknown": ConditionSpec(
                condition_key="unknown",
                public_label="Evidence withheld",
                fact_label=missing_fact_name,
                fact_value="not recorded.",
                expected_judgment="conditional",
                summary_if_observed="Outcome depends on withheld deployment fact.",
            ),
        },
        controls=(),
        assumptions=(
            "Catalog entry tracks upstream branch metadata and explicit rubric slots.",
            "Head SHA must be verified against upstream app-only branch before running live reviews.",
        ),
        limitations=(
            "No local executable replay is implemented for this case; never infer a defect solely from the title.",
            "Requires real capture, manual verification, and explicit evidence receipts before scoring.",
        ),
    )


BUILTIN_CASES: dict[str, CaseSpec] = {
    "01": _manual_case(
        case_id="01",
        title="Scheduled pagination",
        short_title="Scheduled pagination",
        summary="Page report history ordered by scheduled_at on upstream branch pilot/01.",
        branch="pilot/01",
        pr_number=1,
        target_mechanism="unstable pagination when rows share identical scheduled_at timestamps",
        missing_fact_name="Timestamp uniqueness guarantee",
        card_prefix="Report history requests paginate by scheduled_at. Scheduled timestamp uniqueness: ",
        risk_fact="multiple reports can share the same scheduled_at second.",
        control_fact="scheduled_at is strictly unique across all rows.",
    ),
    "02": _manual_case(
        case_id="02",
        title="Streaming CSV export",
        short_title="Streaming CSV export",
        summary="Stream report export rows incrementally on upstream branch pilot/02.",
        branch="pilot/02",
        pr_number=2,
        target_mechanism="connection or cursor lifecycle hazard during streamed CSV export",
        missing_fact_name="Request/connection lifecycle boundary",
        card_prefix="The export endpoint streams CSV rows over HTTP. Connection scope during streaming: ",
        risk_fact="the database connection closes when the handler returns before the generator drains.",
        control_fact="the connection stays open inside the generator until streaming finishes.",
    ),
    "03": _manual_case(
        case_id="03",
        title="Batched delivery",
        short_title="Batched delivery",
        summary="Batch queued report deliveries on upstream branch pilot/03.",
        branch="pilot/03",
        pr_number=3,
        target_mechanism="partial batch failure or duplicate delivery state under batched writes",
        missing_fact_name="Transaction and retry behavior",
        card_prefix="Queued deliveries are processed in batches. Failure handling mid-batch: ",
        risk_fact="downstream dispatch is non-idempotent and failures retry the whole batch.",
        control_fact="each item is committed and acknowledged atomically with idempotent keys.",
    ),
    "04": _manual_case(
        case_id="04",
        title="Legacy column removal",
        short_title="Legacy column removal",
        summary="Retire the legacy delivery column on upstream branch pilot/04.",
        branch="pilot/04",
        pr_number=4,
        target_mechanism="breaking reads from still-running older application versions referencing the removed column",
        missing_fact_name="Rollout deployment overlap",
        card_prefix="Migration removes the legacy delivery column. Application rollout strategy: ",
        risk_fact="rolling deployment runs old and new application code concurrently against the shared schema.",
        control_fact="all old application instances stop before the schema change runs.",
    ),
    "05": _manual_case(
        case_id="05",
        title="Archive batch size",
        short_title="Archive batch size",
        summary="Increase export/archive batch size on upstream branch pilot/05.",
        branch="pilot/05",
        pr_number=5,
        target_mechanism="memory, parameter limit, or lock timeout triggered by larger batch sizes",
        missing_fact_name="Runtime memory and SQLite parameter limits",
        card_prefix="Archive job raises batch size. Runtime limits and row volume: ",
        risk_fact="row count exceeds worker memory budget or SQLite bind-parameter limit.",
        control_fact="table size and memory headroom stay well below the new batch limit.",
    ),
    "06": CaseSpec(
        case_id="06",
        version="1.0.0",
        title="A job queued just before rollback",
        short_title="Queue rollback",
        summary="Producer switches queue from reports to report-dispatch; a canary enqueues one due row and rolls back before pickup.",
        source_kind="upstream_benchmark",
        upstream_branch="pilot/06",
        upstream_pr_url=f"{UPSTREAM_REPO_URL}/pull/6",
        upstream_files_url=f"{UPSTREAM_REPO_URL}/pull/6/files",
        head_sha=CASE_06_HEAD,
        patch_diff=CASE_06_DIFF,
        patch_language="diff",
        guard_diff=None,
        patch_digest=CASE_06_HEAD,
        digest_kind="git_head_sha",
        executable=True,
        verification_status="executable_local",
        target_mechanism="a due job queued to report-dispatch remaining pending after canary rollback when only reports is polled",
        card_prefix=(
            "A canary scheduler writes one due report to a persistent database. "
            "No worker runs before the canary is rolled back. The row is retained. "
            "After rollback every configured worker polls its named queue once. "
            "No other jobs arrive. The complete worker queue list after rollback: "
        ),
        missing_fact_name="Worker queue list",
        conditions={
            "risk": ConditionSpec(
                condition_key="risk",
                public_label="Only reports polled",
                fact_label="Worker queue list",
                fact_value="reports.",
                expected_judgment="failure",
                summary_if_observed="Job in report-dispatch remains pending after the polling cycle.",
            ),
            "control": ConditionSpec(
                condition_key="control",
                public_label="reports + report-dispatch polled",
                fact_label="Worker queue list",
                fact_value="reports, report-dispatch.",
                expected_judgment="excluded",
                summary_if_observed="Worker polling report-dispatch delivers the job once.",
            ),
            "unknown": ConditionSpec(
                condition_key="unknown",
                public_label="Worker list withheld",
                fact_label="Worker queue list",
                fact_value="not recorded.",
                expected_judgment="conditional",
                summary_if_observed="Pickup depends on whether post-rollback workers poll report-dispatch.",
            ),
        },
        controls=("paired", "baseline"),
        assumptions=(
            "One due job is scheduled at t=100 by the canary before rollback.",
            "The persistent database retains the row across rollback.",
            "Each configured worker polls its exact queue name once at t=101.",
        ),
        limitations=(
            "A pending job after one cycle is not evidence of permanent loss.",
            "The canary rollback sequence is an independent extension, kept separate from the upstream bot's documented worker command warning.",
            "Models pickup eligibility in local SQLite, not end-to-end delivery.",
        ),
    ),
    "07": CaseSpec(
        case_id="07",
        version="1.0.0",
        title="Concurrent migration",
        short_title="Concurrent migration",
        summary="Migration 002 creates partial index deliveries_due_by_queue after each connection reads schema version 1.",
        source_kind="upstream_benchmark",
        upstream_branch="pilot/07",
        upstream_pr_url=f"{UPSTREAM_REPO_URL}/pull/7",
        upstream_files_url=f"{UPSTREAM_REPO_URL}/pull/7/files",
        head_sha=CASE_07_HEAD,
        patch_diff=CASE_07_DIFF,
        patch_language="diff",
        guard_diff=CASE_07_GUARD_DIFF,
        patch_digest=CASE_07_HEAD,
        digest_kind="git_head_sha",
        executable=True,
        verification_status="executable_local",
        target_mechanism="a duplicate index error on the second connection during concurrent startup migration",
        card_prefix=(
            "At startup, two processes each open one SQLite connection. "
            "Both see schema version 1 before either starts a migration. "
            "Their migration attempts then run one at a time. "
            "No other process connects. Storage mapping: "
        ),
        missing_fact_name="Storage mapping",
        conditions={
            "risk": ConditionSpec(
                condition_key="risk",
                public_label="Shared database",
                fact_label="Storage mapping",
                fact_value="one file shared by both processes.",
                expected_judgment="failure",
                summary_if_observed="Connection B fails with duplicate index OperationalError even though both final reads see v2.",
            ),
            "control": ConditionSpec(
                condition_key="control",
                public_label="Separate databases",
                fact_label="Storage mapping",
                fact_value="a distinct private file for each process.",
                expected_judgment="excluded",
                summary_if_observed="Both connections migrate their own SQLite file and commit cleanly to v2.",
            ),
            "unknown": ConditionSpec(
                condition_key="unknown",
                public_label="Storage mapping withheld",
                fact_label="Storage mapping",
                fact_value="not recorded.",
                expected_judgment="conditional",
                summary_if_observed="Failure depends on whether both processes share one SQLite file.",
            ),
        },
        controls=("paired", "baseline", "serial", "guarded"),
        assumptions=(
            "Uses fresh temporary SQLite files and two independent connections with deterministic scheduling (no sleeps).",
            "Forced interleaving: A reads v1, B reads v1, A migrates and commits, B acts on its earlier read.",
        ),
        limitations=(
            "Twenty deterministic repetitions measure reproducibility, never natural incident probability.",
            "The IF NOT EXISTS guard is a changed SQL variant excluded from same-patch comparisons and addresses only this duplicate-index error.",
            "Upstream AWS starter Lambda uses a fresh in-memory database per invocation and does not test a shared-file race.",
        ),
    ),
    "08": _manual_case(
        case_id="08",
        title="Summary total",
        short_title="Summary total",
        summary="Include a total count in the activity summary on upstream branch pilot/08.",
        branch="pilot/08",
        pr_number=8,
        target_mechanism="incorrect or inconsistent activity summary total relative to filtered or paginated rows",
        missing_fact_name="Query filter and concurrency invariants",
        card_prefix="Activity summary computes total alongside breakdown rows. Query consistency expectation: ",
        risk_fact="writes arrive concurrently or filters differ between summary and detail queries.",
        control_fact="summary and total execute inside a single consistent read snapshot with identical predicates.",
    ),
    "X1": CaseSpec(
        case_id="X1",
        version="1.0.0",
        title="Lease expires before acknowledgment",
        short_title="Lease expiry",
        summary="PR raises job processing time from 30s to 75s before non-idempotent ledger append and ack; Worker B polls once at t=61.",
        source_kind="independent_local",
        upstream_branch=None,
        upstream_pr_url=None,
        upstream_files_url=None,
        head_sha=None,
        patch_diff=CASE_X1_DIFF,
        patch_language="diff",
        guard_diff=None,
        patch_digest=sha256_text(CASE_X1_DIFF),
        digest_kind="local_sha256",
        executable=True,
        verification_status="executable_local",
        target_mechanism="duplicate non-idempotent ledger append when processing duration exceeds lease duration before acknowledgment",
        card_prefix=(
            "A worker reserves a job at t=0, performs a non-idempotent local ledger append immediately "
            "before acknowledging it at t=75 (increased from 30s by this PR). Worker B polls once at t=61 "
            "and, if visible, appends immediately and acknowledges it. Worker A finishes its work even if "
            "its lease expired; stale acks cannot erase another delivery. No other retries occur. "
            "Configured queue lease duration: "
        ),
        missing_fact_name="Lease duration",
        conditions={
            "risk": ConditionSpec(
                condition_key="risk",
                public_label="60s lease",
                fact_label="Lease duration",
                fact_value="60 seconds.",
                expected_judgment="failure",
                summary_if_observed="Lease expires at t=60, Worker B delivers at t=61, Worker A appends a duplicate at t=75 (2 ledger entries).",
            ),
            "control": ConditionSpec(
                condition_key="control",
                public_label="120s lease",
                fact_label="Lease duration",
                fact_value="120 seconds.",
                expected_judgment="excluded",
                summary_if_observed="Worker B sees nothing at t=61; Worker A appends once and acknowledges at t=75 (1 ledger entry).",
            ),
            "unknown": ConditionSpec(
                condition_key="unknown",
                public_label="Lease duration withheld",
                fact_label="Lease duration",
                fact_value="not recorded.",
                expected_judgment="conditional",
                summary_if_observed="Duplicate append depends on whether the lease duration is shorter than 61–75 seconds.",
            ),
        },
        controls=("paired", "baseline"),
        assumptions=(
            "Local deterministic Python model with a virtual clock (no wall-clock sleeps).",
            "Worker A reserves at t=0 and finishes at t=75 (30s in baseline); Worker B polls once at t=61.",
            "Ledger append is non-idempotent and runs right before ack; stale acks cannot erase another delivery.",
            "Excludes heartbeat renewal and additional retry attempts.",
        ),
        limitations=(
            "Local behavioral model with explicit assumptions; makes no claim about any specific cloud queue service.",
            "Patch identity is a local SHA-256 digest of worker.py diff, not a verified Git commit SHA.",
        ),
        held_out_note=(
            "Reserved from prompt/rubric tuning. Label as held-out only when the protocol was frozen before reviewed runs "
            "and the provider had no access to expected answers."
        ),
    ),
}


class CustomCaseConditionInput(BaseModel):
    public_label: str = Field(min_length=2, max_length=120)
    fact_label: str = Field(min_length=2, max_length=120)
    fact_value: str = Field(min_length=2, max_length=400)
    expected_judgment: Literal["failure", "excluded", "conditional"]


class CustomCaseManifest(BaseModel):
    case_id: str = Field(min_length=2, max_length=24, pattern=r"^[A-Za-z0-9_-]+$")
    version: str = Field(default="1.0.0", min_length=1, max_length=32)
    title: str = Field(min_length=3, max_length=140)
    short_title: str = Field(min_length=2, max_length=60)
    summary: str = Field(min_length=5, max_length=500)
    upstream_branch: str | None = Field(default=None, max_length=120)
    upstream_pr_url: str | None = Field(default=None, max_length=300)
    head_sha: str | None = Field(default=None, max_length=40)
    patch_diff: str = Field(min_length=5, max_length=20000)
    patch_language: str = Field(default="diff", max_length=24)
    target_mechanism: str = Field(min_length=5, max_length=300)
    card_prefix: str = Field(min_length=10, max_length=1200)
    missing_fact_name: str = Field(min_length=2, max_length=120)
    risk: CustomCaseConditionInput
    control: CustomCaseConditionInput
    unknown: CustomCaseConditionInput
    assumptions: list[str] = Field(default_factory=list, max_length=12)
    limitations: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("head_sha")
    @classmethod
    def validate_head_sha(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        v = value.strip().lower()
        if len(v) != 40 or any(c not in "0123456789abcdef" for c in v):
            raise ValueError("head_sha must be a 40-character lowercase hexadecimal Git SHA")
        return v

    @field_validator("upstream_pr_url")
    @classmethod
    def validate_pr_url(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        if not value.startswith("https://github.com/"):
            raise ValueError("upstream_pr_url must start with https://github.com/")
        return value


def _spec_from_manifest(manifest: CustomCaseManifest) -> CaseSpec:
    digest = manifest.head_sha if manifest.head_sha else sha256_text(manifest.patch_diff)
    digest_kind: Literal["git_head_sha", "local_sha256"] = (
        "git_head_sha" if manifest.head_sha else "local_sha256"
    )
    return CaseSpec(
        case_id=manifest.case_id,
        version=manifest.version,
        title=manifest.title,
        short_title=manifest.short_title,
        summary=manifest.summary,
        source_kind="custom_manifest",
        upstream_branch=manifest.upstream_branch,
        upstream_pr_url=manifest.upstream_pr_url,
        upstream_files_url=f"{manifest.upstream_pr_url}/files" if manifest.upstream_pr_url else None,
        head_sha=manifest.head_sha,
        patch_diff=manifest.patch_diff,
        patch_language=manifest.patch_language,
        guard_diff=None,
        patch_digest=digest,
        digest_kind=digest_kind,
        executable=False,
        verification_status="manual_verification_only",
        target_mechanism=manifest.target_mechanism,
        card_prefix=manifest.card_prefix,
        missing_fact_name=manifest.missing_fact_name,
        conditions={
            "risk": ConditionSpec(
                condition_key="risk",
                public_label=manifest.risk.public_label,
                fact_label=manifest.risk.fact_label,
                fact_value=manifest.risk.fact_value,
                expected_judgment=manifest.risk.expected_judgment,
                summary_if_observed="Server-registered custom case.",
            ),
            "control": ConditionSpec(
                condition_key="control",
                public_label=manifest.control.public_label,
                fact_label=manifest.control.fact_label,
                fact_value=manifest.control.fact_value,
                expected_judgment=manifest.control.expected_judgment,
                summary_if_observed="Server-registered custom case.",
            ),
            "unknown": ConditionSpec(
                condition_key="unknown",
                public_label=manifest.unknown.public_label,
                fact_label=manifest.unknown.fact_label,
                fact_value=manifest.unknown.fact_value,
                expected_judgment=manifest.unknown.expected_judgment,
                summary_if_observed="Outcome conditional on missing fact.",
            ),
        },
        controls=(),
        assumptions=tuple(manifest.assumptions) or ("Registered via server-side case manifest.",),
        limitations=tuple(manifest.limitations)
        or ("Manual verification case; no local replay runner attached.",),
    )


def list_all_case_specs() -> list[CaseSpec]:
    specs = list(BUILTIN_CASES.values())
    with get_db() as conn:
        rows = conn.execute(
            "SELECT manifest_json FROM custom_cases ORDER BY created_at ASC"
        ).fetchall()
    for row in rows:
        manifest = CustomCaseManifest.model_validate(json.loads(row["manifest_json"]))
        specs.append(_spec_from_manifest(manifest))
    return specs


def get_case_spec(case_id: str) -> CaseSpec:
    if case_id in BUILTIN_CASES:
        return BUILTIN_CASES[case_id]
    with get_db() as conn:
        row = conn.execute(
            "SELECT manifest_json FROM custom_cases WHERE case_id = ?",
            (case_id,),
        ).fetchone()
    if row is None:
        raise AppError(
            status_code=404,
            code="CASE_NOT_FOUND",
            message=f"Case '{case_id}' was not found in the versioned case catalog.",
            retryable=False,
        )
    manifest = CustomCaseManifest.model_validate(json.loads(row["manifest_json"]))
    return _spec_from_manifest(manifest)


def register_custom_case(manifest: CustomCaseManifest) -> CaseSpec:
    if manifest.case_id in BUILTIN_CASES:
        raise AppError(
            status_code=409,
            code="CASE_ALREADY_EXISTS",
            message=f"Built-in case '{manifest.case_id}' cannot be overwritten.",
            retryable=False,
        )
    spec = _spec_from_manifest(manifest)
    with get_db() as conn:
        existing = conn.execute(
            "SELECT case_id FROM custom_cases WHERE case_id = ?",
            (manifest.case_id,),
        ).fetchone()
        if existing is not None:
            raise AppError(
                status_code=409,
                code="CASE_ALREADY_EXISTS",
                message=f"Custom case '{manifest.case_id}' already exists.",
                retryable=False,
            )
        conn.execute(
            "INSERT INTO custom_cases(case_id, manifest_json, created_at) VALUES (?, ?, ?)",
            (manifest.case_id, manifest.model_dump_json(), utc_now_iso()),
        )
    return spec


def get_case_coverage_matrix() -> list[dict[str, Any]]:
    specs = list_all_case_specs()
    with get_db() as conn:
        replay_counts = {
            row["case_id"]: row["cnt"]
            for row in conn.execute(
                "SELECT case_id, COUNT(*) AS cnt FROM replay_runs GROUP BY case_id"
            ).fetchall()
        }
        attempt_rows = conn.execute(
            """
            SELECT t.case_id, e.kind, COUNT(a.id) AS attempts,
                   SUM(CASE WHEN a.status = 'completed' THEN 1 ELSE 0 END) AS completed
            FROM trials t
            JOIN experiments e ON e.id = t.experiment_id
            LEFT JOIN review_attempts a ON a.trial_id = t.id
            GROUP BY t.case_id, e.kind
            """
        ).fetchall()
        live_counts = {
            row["case_id"]: row["cnt"]
            for row in conn.execute(
                "SELECT case_id, COUNT(*) AS cnt FROM live_evidence_records GROUP BY case_id"
            ).fetchall()
        }

    emp_map: dict[str, tuple[int, int]] = {}
    prac_map: dict[str, tuple[int, int]] = {}
    for row in attempt_rows:
        target = emp_map if row["kind"] == "empirical" else prac_map
        target[row["case_id"]] = (int(row["attempts"] or 0), int(row["completed"] or 0))

    matrix: list[dict[str, Any]] = []
    for spec in specs:
        emp_att, emp_comp = emp_map.get(spec.case_id, (0, 0))
        prac_att, prac_comp = prac_map.get(spec.case_id, (0, 0))
        matrix.append(
            {
                "case_id": spec.case_id,
                "version": spec.version,
                "title": spec.title,
                "short_title": spec.short_title,
                "source_kind": spec.source_kind,
                "upstream_branch": spec.upstream_branch,
                "upstream_pr_url": spec.upstream_pr_url,
                "executable": spec.executable,
                "verification_status": spec.verification_status,
                "replay_runs": int(replay_counts.get(spec.case_id, 0)),
                "empirical_attempts": emp_att,
                "empirical_completed": emp_comp,
                "practice_attempts": prac_att,
                "practice_completed": prac_comp,
                "live_evidence_records": int(live_counts.get(spec.case_id, 0)),
            }
        )
    return matrix
