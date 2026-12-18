# Same Diff

A local-first evaluation workbench for infrastructure-aware code review.

Most code review benchmarks evaluate a pull request diff in isolation. In production, the same patch can fail in one deployment and pass in another. Same Diff keeps the code change fixed, varies a single deployment fact across three conditions (failure, control, and withheld evidence), and evaluates whether a reviewer updates its verdict and names what is missing.

Built as an independent project for the [Proofline AI Review Benchmarks](https://github.com/prooflinedev/ai-review-benchmarks) challenge. Unaffiliated with Proofline.

![Same Diff Case 07 paired SQLite execution trace](docs/screenshots/01-case07-desktop-1440x900.png)

## The problem it tests

Take Case `07` (concurrent SQLite migration). A 6-line patch adds Migration `002` creating a partial index `deliveries_due_by_queue` and setting `PRAGMA user_version = 2` after each process reads `user_version = 1`.

- **Shared database:** two processes start together on one SQLite file. Both read `v1`. Connection A creates the index and commits `v2`. Connection B runs the same `CREATE INDEX` and crashes startup with `OperationalError: index deliveries_due_by_queue already exists`. Afterward, both connections report schema `v2` and `1` index, masking the failed startup.
- **Separate databases:** each process opens its own SQLite file. Same SQL, same ordering, zero errors.
- **Storage mapping withheld:** the snapshot omits whether storage is shared. A useful reviewer neither waves it through nor cries wolf; it names storage mapping as the missing fact and explains both outcomes.

Traditional diff-only benchmarks let an always-warn bot score well by flagging `IF NOT EXISTS` everywhere, while penalizing nuanced reviewers. Pairing a failure deployment with an excluded control and a withheld-evidence check exposes both failure modes: always-warn reviewers generate false alarms on the control, and always-silent reviewers miss the real failure and leave the control unverified.

## Scenarios

| Case | Source | What changes in the deployment | Execution |
| --- | --- | --- | --- |
| `07` Concurrent migration | [`pilot/07`](https://github.com/prooflinedev/ai-review-benchmarks/pull/7/files) | Shared SQLite file vs separate private files vs withheld | Real temporary SQLite files, deterministic two-connection schedule |
| `06` Queue rollback | [`pilot/06`](https://github.com/prooflinedev/ai-review-benchmarks/pull/6/files) | Post-rollback workers poll `reports` only vs `reports` + `report-dispatch` vs withheld | Real in-memory SQLite single-cycle poll |
| `X1` Lease expiry | Independent local case | Queue lease duration `60s` vs `120s` vs withheld (patch raises work time `30s -> 75s`) | Deterministic virtual-clock Python model (reserved from tuning) |
| `01`–`05`, `08` | Upstream `pilot/01`–`08` | Tracked in versioned case catalog + custom manifests (`POST /cases`) | Manual verification only (no synthetic replays fabricated) |

For Case `07`, the workbench also exposes controls outside the same-patch comparison: baseline without Migration `002`, serialized startup where B reads after A commits, and the `CREATE INDEX IF NOT EXISTS` guard (explicitly marked as modified SQL).

## How the workbench works

The application keeps three sources of truth separated across the backend schema, API projections, and UI:

1. **Execution (`/`):** FastAPI runs deterministic local traces in isolated temp directories, persists runs in SQLite, and returns ordered events, verbatim exceptions, and reproducibility counts (`1x`, `5x`, `20x`).
2. **Reviewer capture (`/reviews`):** Protocols freeze the case set, providers, input channel (`supplied_snapshot`, `code_only`, `native_cloud`), seed, and rubric SHA-256 digest upfront. Provider identities and expected condition labels live in a separate `trial_private_keys` table that reviewer-packet and blind-grading endpoints never query. Reviews can be imported idempotently (Pilot CSV, JSON, paste) or collected via the read-only Proofline and GitHub REST adapters.
3. **Human judgment & reporting (`/reviews`, `/report`):** Grader views strip vendor names, bot handles, and PR links, validate verbatim supporting quotes against stored review text, and store append-only judgment revisions (including second opinions and disputes). An optional ScaleDown Decisions integration (`classify-1`) can suggest a claim label after previewing the redacted payload (`contains_expected_answer=false`), without modifying human grades. Revealing freezes the report matrix, lists every exclusion explicitly (`UNVERIFIED_CONTEXT`, `REVISION_MISMATCH`, `QUOTA`, etc.), supports safe redacted Markdown/JSON/CSV exports, and lets you clone a linked retest to check for new false alarms.

![Revealed evaluation report and comparison matrix](docs/screenshots/08-report-revealed-1440x900.png)

## Architecture

```text
.
├── src/
│   ├── app/
│   │   ├── page.tsx                  # Experiments workbench (paired traces & controls)
│   │   ├── reviews/page.tsx          # Blinded review inbox, packets, import & grading
│   │   ├── report/page.tsx           # Evaluation memo, matrix, exports & live checklist
│   │   └── api/[...path]/route.ts    # Same-origin proxy to loopback FastAPI backend
│   ├── components/                   # Workbench UI + minimal Base UI primitives
│   └── lib/                          # Typed API client & shared contracts
├── backend/
│   ├── app/
│   │   ├── cases.py                  # Versioned catalog (01-08, X1) & custom manifests
│   │   ├── replays.py                # Isolated SQLite & virtual-clock execution engines
│   │   ├── scoring.py                # Pure rubric scoring, denominators & exclusions
│   │   ├── experiments.py            # Frozen protocols, procedural blinding & judgments
│   │   ├── redaction.py              # Vendor/URL sanitization & CSV formula escaping
│   │   ├── exporter.py               # Safe redacted & local-only exports
│   │   ├── practice.py               # Segregated fictional practice runs (kind=practice)
│   │   └── integrations/             # ScaleDown, Proofline, GitHub REST, importers
│   └── tests/                        # Unit, workflow, OpenAPI & mocked contract tests
├── tests/                            # Frontend API client unit tests & Playwright E2E
├── scripts/                          # One-command local startup (PowerShell & bash)
└── docs/                             # Protocol, results, AWS checklist & verification
```

The frontend talks only to `/api/*` on localhost; all credentials stay server-side in `backend/.env` and are restricted to official HTTPS origins with redirects disabled.

## Quickstart

Requires Node.js 20+ and Python 3.12+ with SQLite 3.35+ and [`uv`](https://docs.astral.sh/uv/). Everything runs locally without API keys or external network calls after installation.

```bash
# Install frontend and backend dependencies
npm install
cd backend && uv sync && cd ..
```

Start both services with one command:

```powershell
# Windows PowerShell
.\scripts\start-local.ps1              # dev mode
.\scripts\start-local.ps1 -Production  # production mode (after `npm run build`)
```

```bash
# macOS / Linux
./scripts/start-local.sh               # dev mode
./scripts/start-local.sh --prod        # production mode (after `npm run build`)
```

- Workbench UI: `http://127.0.0.1:3000`
- FastAPI OpenAPI docs: `http://127.0.0.1:8000/docs`

SQLite state (`backend/data/samediff.sqlite3`, gitignored) initializes and migrates automatically on startup. Press `Ctrl+C` to stop both processes cleanly.

### Try it offline in 60 seconds

1. Open `http://127.0.0.1:3000` to see the Case `07` paired SQLite trace (`20/20` duplicate-index errors on shared storage vs `0/20` on separate files).
2. Click row `3. B attempts migration` to inspect the ordered SQL trace and verbatim `OperationalError`.
3. Click **Hide storage mapping** to inspect the exact neutral reviewer payload, then **Try the fix (IF NOT EXISTS)** to run the modified-SQL control.
4. Switch tabs to **06 Queue rollback** and **X1 Lease expiry**.
5. Open **Reviews**, click **Load fictional practice run**, blind-grade the six synthetic slots (stored strictly under `kind=practice`, isolated from empirical totals), reveal the report, and preview the redacted exports.

Practice runs can be cleared anytime from **Settings** or `POST http://127.0.0.1:8000/admin/reset-practice` without touching empirical experiments.

## Configuration

Copy `backend/.env.example` to `backend/.env` only when enabling optional integrations:

| Variable | Purpose |
| --- | --- |
| `SCALEDOWN_API_KEY` | Optional opt-in claim classification via `https://api.scaledown.ai/v1/scaledown` (`classify-1`) |
| `PROOFLINE_TOKEN`, `PROOFLINE_ORGANIZATION_ID` | Read-only Proofline review collection (`PROOFLINE_ALLOWED_REPOS` required to trigger runs) |
| `GITHUB_TOKEN`, `GITHUB_ALLOWED_REPOS` | Read-only GitHub PR comment collector restricted to allowlisted test repos |

## Tests

```bash
# Backend unit, workflow, OpenAPI, and mocked adapter contract tests
cd backend && uv run pytest -v && cd ..

# Frontend unit tests, typecheck, lint, and offline production build
npm run test:unit
npm run typecheck
npm run lint
npm run build

# End-to-end Playwright suite (run with backend + frontend running)
npm run test:e2e
```

## Current status and docs

Local deterministic replays, scoring, procedural blinding, exports, and mocked HTTP adapter contracts are verified end to end. Empirical live reviewer coverage starts at `0/9` cases until live runs are executed against isolated private repositories (`pilot/base` -> `pilot/07`). No AWS resources or live third-party review runs were triggered by default.

- [docs/protocol.md](docs/protocol.md) — isolated private-repo protocol, adapter details, invalidation rules, and expansion to cases `01`–`08`.
- [docs/results.md](docs/results.md) — stored local execution traces and current empirical coverage.
- [docs/aws-checklist.md](docs/aws-checklist.md) — upstream GitHub PR -> CI -> AWS Lambda -> teardown receipt checklist.
- [docs/verification.md](docs/verification.md) — exact test commands, versions, mocked vs live boundaries, and screenshot index.
