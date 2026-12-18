# Experiment Protocol & Provider Adapters

This document describes the controlled evaluation protocol used in Same Diff and how each reviewer adapter collects receipts.

## Evaluation rules and local model boundaries

Shared benchmark rules:
- Hold the patch diff, base SHA, head SHA, provider model/settings, and run window fixed across all three conditions of a case.
- Vary a single deployment fact across the three conditions (`risk`, `control`, `unknown`).
- Record the first completed review at the pinned head SHA. Explicit reruns get separate attempt IDs and never replace the first observation.
- Grade responses blindly under a frozen rubric (`failure`, `excluded`, `conditional`, `silent`, `other`) with verbatim supporting quotes before revealing provider identities.
- Keep input channels (`supplied_snapshot`, `code_only`, `native_cloud`) in separate comparison columns. Cells without a verified context receipt are excluded from head-to-head claims.

Local execution boundaries:
- Case `07` forces a deterministic two-connection schedule (`A reads v1`, `B reads v1`, `A commits`, `B attempts`) against fresh temporary SQLite files. Repeating `20x` verifies harness determinism, not natural incident frequency.
- Case `06` models one polling cycle at `t=101` after a canary write at `t=100` and rollback. A pending row after one cycle does not establish permanent data loss, and the rollback sequence is an independent extension separate from the upstream worker warning.
- Case `X1` is a local virtual-clock Python model (`t=0` reserve, `t=61` Worker B poll, `t=75` Worker A non-idempotent append and stale ack) with no heartbeat renewal or retries. It makes no claim about any specific cloud queue service and is reserved from prompt or rubric tuning.

## Private repository isolation

Do not run evaluations on the public `prooflinedev/ai-review-benchmarks` PRs, which already contain bot comments. Keep the workbench, answer keys, CSVs, and practice data out of reviewed repositories.

```bash
git clone --no-checkout https://github.com/prooflinedev/ai-review-benchmarks.git pilot-07-isolated
cd pilot-07-isolated
git fetch origin pilot/base:pilot/base pilot/07:pilot/07 pilot/06:pilot/06

git rev-parse pilot/07   # expected: 68ef658388c5cc9ec890d030918fb6a0b36ea369
git rev-parse pilot/06   # expected: fcb0c2a94196532d3d49af8d99d731474b00c1c2

git remote add isolated git@github.com:<org>/<private-test-repo>.git
git push isolated pilot/base:refs/heads/pilot/base pilot/07:refs/heads/pilot/07
```

Use fresh private repositories or PRs per condition to minimize cross-condition memory leakage, and document any workspace-level memory that cannot be cleared. Never execute shell commands or patches suggested in review text.

## Running the first six empirical reviews (Case 07)

1. In **Reviews**, create a new empirical experiment on Case `07` with two providers (for example `Proofline, CodeRabbit`), channel `supplied_snapshot`, and seed `731`.
2. For each randomized slot (`T01` through `T06`), open **Packet** (`GET /trials/{id}/packet`) and copy only the neutral context card and pinned head SHA.
3. Supply that single card through the provider's verified out-of-band rule channel on a clean private repo, open the PR from `pilot/base` to `pilot/07`, and verify base and head SHAs.
4. Capture context verification receipts:
   - Proofline: run `proofline rules-applied <REVIEW_ID>` and log the exact rule revision.
   - GitHub-hosted reviewers: record the rule-file commit SHA and PR base/head SHAs in the run manifest.
5. Collect the first completed review via **Import / Collect** (live adapter or validated JSON/paste import).
6. Grade all completed reviews blindly with verbatim quotes, optionally run ScaleDown after recording an independent label, reveal and freeze the report, and export.

## Provider adapters

### Proofline (`backend/app/integrations/proofline.py`)
Reads `PROOFLINE_TOKEN` and `PROOFLINE_ORGANIZATION_ID` from `backend/.env`. Supports read-only collection of an existing review by `review_id`, verifies `head_sha` against the frozen trial head, and inspects `rules_applied` and `assessments` before setting `context_verified=yes` or `environment_verified=true`. Triggering new reviews requires the target repository to appear in `PROOFLINE_ALLOWED_REPOS`.

### GitHub REST (`backend/app/integrations/github.py`)
Reads `GITHUB_TOKEN` and enforces `GITHUB_ALLOWED_REPOS`. Fetches PR base/head SHAs and paginates `/pulls/{n}/reviews`, `/pulls/{n}/comments`, and `/issues/{n}/comments`. Filters strictly to `bot_login`, drops human comments and progress chatter, groups inline comments under their parent review, and stores standalone issue comments separately because they do not prove head commit alignment. A lack of comments is never treated as completion; a submitted review receipt is required.

### ScaleDown Decisions (`backend/app/integrations/scaledown.py`)
Reads `SCALEDOWN_API_KEY` from `backend/.env` and posts exclusively to `https://api.scaledown.ai/v1/scaledown` with redirects disabled, short connect/read timeouts (`5s`/`15s`), concurrency limit (`2`), per-experiment budget cap (`25`), and SQLite caching keyed by `(sanitized_input_digest, model, rubric_version)`. Only sends the neutral target mechanism and redacted review text. Quiet completed reviews skip the API call.

Contract tests for all three adapters live in `backend/tests/test_integrations_contracts.py` using `httpx.MockTransport` and local fixtures in `backend/tests/fixtures/`.

## Recovery, exclusions, and expanding to cases 01-08

- **Restart recovery:** On startup, `init_db()` transitions any in-flight `running` attempts to `interrupted` so unfinished work stays visible and resumable.
- **Exclusion reason codes:** `UNVERIFIED_CONTEXT`, `DECLARED_ONLY_CONTEXT`, `REVISION_MISMATCH`, `INCOMPLETE_ATTEMPT`, `MISSING_GRADE`, `DISPUTED_GRADE`, `UNOBSERVED_SILENCE`, and `NEGATIVE_CONTROL`.
- **Expanding catalog breadth:** Cases `01`–`08` and `X1` are pre-registered in `backend/app/cases.py`, and custom manifests can be added via `POST /cases`. Cases `01`–`05` and `08` remain marked `manual_verification_only` until verified against upstream refs and backed by an explicit replay harness.
