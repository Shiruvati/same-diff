# Verification

## Runtime & toolchain versions
- Node.js `24.14.0`, Next.js `16.5.3` (Turbopack, `cacheComponents: true`, `partialPrefetching: true`), React `19.3.1`, TypeScript `5`, ESLint `10`, `playwright-core` `1.66.1`
- Python `3.12.3`, SQLite `3.45.1`, FastAPI `0.168.3`, Pydantic `2.14.4`, `httpx` `0.29.0`, `uvicorn` `0.58.0`, `pytest` `9.2.0`

## Check results

| Boundary | Command / Scope | Result | Notes |
| --- | --- | --- | --- |
| Local backend | `cd backend && uv run pytest -v` | PASS (19/19) | Golden Case `07`/`06` SQLite traces, Case `X1`, temp-dir cleanup, scoring & blinding workflow, idempotency, CSV formula escaping, crash-restart recovery, OpenAPI schema |
| Mocked contracts | `backend/tests/test_integrations_contracts.py` | PASS (4/4) | `httpx.MockTransport` verification of ScaleDown (`classify-1` schema, caching, quiet-review skip, error codes), Proofline read/allowlist, GitHub pagination & bot filtering |
| Local frontend | `npm run test:unit` | PASS (3/3) | Typed API client error & non-JSON handling (`tests/api-client.test.mts`) |
| Static checks | `npm run typecheck`, `npm run lint` | PASS | 0 TypeScript errors, 0 ESLint errors/warnings |
| Production build | `npm run build` | PASS | Built with no running backend, no API keys, and no remote fonts |
| End-to-end browser | `npm run test:e2e` against `uvicorn` + `next start` | PASS | Cold start Case `07` (`20x`), keyboard detail panel, hide/restore mapping, `IF NOT EXISTS` control, saved-run reload + browser refresh, Case `06`, Case `X1`, empirical `0/6` run, neutral packet, invalid CSV rejection, practice blind grading, ScaleDown override & `503` fallback (mocked at browser boundary), reveal, exclusion trace, export-vs-API parity, offline refresh preservation, `200%` zoom (`720x450`), 0 console/page errors, 0 horizontal overflow |
| Restart persistence | Stop/restart `uvicorn` against `backend/data/samediff.sqlite3` | PASS | Replays (`4`), revealed practice run (`6/6`), and empty empirical run (`0/6`) survived restart; Case `07` empirical coverage stayed `0/0` |
| Live ScaleDown | `POST https://api.scaledown.ai/v1/scaledown` | Opt-in / not probed | `SCALEDOWN_API_KEY` stays server-side; triggered only when operator confirms preview |
| Live Proofline / GitHub | Live PR review collection | Unconfigured | Requires `PROOFLINE_TOKEN` / `PROOFLINE_ORGANIZATION_ID` or `GITHUB_TOKEN` + allowlists in `backend/.env` |
| Live AWS Lambda | `docs/aws-checklist.md` | Not run | Requires personal AWS authorization |

## Visual captures (`docs/screenshots/`)

All captures use local execution traces or fictional practice data:
- `docs/screenshots/01-case07-desktop-1440x900.png` — Case `07` paired trace above the fold (`1440x900`)
- `docs/screenshots/02-case07-detail-1280x800.png` — Trace detail drawer with ordered SQLite events and verbatim `OperationalError` (`1280x800`)
- `docs/screenshots/03-case07-withheld-1440x900.png` — Evidence-limited preview (`Storage mapping missing`, `1440x900`)
- `docs/screenshots/04-case07-guarded-1440x900.png` — Modified SQL guard variant (`IF NOT EXISTS`, `1440x900`)
- `docs/screenshots/05-case06-tablet-768x1024.png` — Case `06` queue rollback comparison (`768x1024`)
- `docs/screenshots/06-casex1-mobile-390x844.png` — Case `X1` lease expiry mobile A/B toggle (`390x844`)
- `docs/screenshots/07-reviews-grading-1440x900.png` — Blind grading drawer with quote verification and ScaleDown preview/disagreement (`1440x900`)
- `docs/screenshots/08-report-revealed-1440x900.png` — Revealed practice report matrix and `UNVERIFIED_CONTEXT` exclusion (`1440x900`)
- `docs/screenshots/09-report-mobile-390x844.png` — Responsive report layout (`390x844`)
