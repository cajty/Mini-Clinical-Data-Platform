---
title: Reuse map
aliases:
  - REUSE_MAP
  - Reuse from HK2026
tags:
  - project/mcdp
  - architecture
  - reuse
date: 2026-12-27
related:
  - "[[Home]]"
  - "[[CODE_QUALITY]]"
  - "[[AI_LOG]]"
  - "[[DESIGN]]"
---

# What was reused from HK2026 and what was changed

This table reflects the final project state after phases 1–6.

## Reused / adapted

| HK2026 source | Final file(s) | Change |
|---|---|---|
| `api/app/config.py` | `api/app/config.py` | `MCDP_*` env names; dropped Postgres `db_*`/`db_dsn`; `MCDP_DB_PATH` (Path), hidden `hmac_key`, `min_group_size`, `public_port`; validation and redacted `repr` |
| `api/app/main.py` | `api/app/main.py` | Thin FastAPI assembly; `/health`; lifespan DB check + process lock via `query_api.router`; imports only `config` + `query_api.router` |
| `api/app/core/db.py` | `api/app/core/db.py` | Full rewrite: sync DuckDB read-only/write connections with explicit `memory_limit`/`threads`, transaction helper, exclusive `process_lock`, `DB_ACCESS_LOCK` for mixed RO/write threads, schema loader; no psycopg pool |
| `api/app/core/errors.py` | `api/app/core/errors.py`, `api/app/core/rest.py` | Kept `AppError` cause/status model; added `ValidationError`, `PrivacyRefusalError`, `DatabaseUnavailableError`; removed unused HK-specific error types/HTTP re-exports kept minimal |
| `api/app/core/logging.py` | `api/app/core/logging.py` | Kept safe logger and redaction; added `patient`, `subject`, `person` to sensitive keys; wired into router startup/error logs |
| `api/app/core/pseudonym.py` + `hklib.pseudonym` | `api/app/privacy/pseudonym.py` | Moved to privacy pillar; self-contained HMAC-SHA256 with domain-separated `PAT-`/`ENC-` prefixes; removed raw-value `lru_cache`; dropped unused helper APIs |
| `api/app/core/timeutil.py` | `api/app/core/timeutil.py` | Kept UTC clock/ISO-8601 helpers; added strict `parse_iso_date`; removed unused freshness/age helpers |
| `api/app/routes/health.py` + `services/gateway/health.py` | `api/app/main.py`, `api/app/query_api/router.py` | Old layered routes/services removed; `/health` stays in `main.py`; app lifecycle/error wiring lives in `query_api.router` |
| `db/migrations/001_socle.sql` (`rejections`, `audit_log`) | `db/schema/001_ingest_and_query_audit.sql`, `db/schema/002_clinical.sql` | DuckDB dialect (sequences, `TIMESTAMP`, `JSON`, `DOUBLE`, `DATE`); `ingest_issues`, `query_audit`, `ingest_runs`; pseudonymized clinical tables; FK to patients; indexes after load |
| `.pylintrc`, `.importlinter`, `.gitignore`, `.dockerignore` | same names | `.importlinter` replaced by 6 forbidden pillar contracts; `.gitignore` ignores `*.zip`; same quality tooling |
| `api/tests/test_config.py`, `test_helpers.py`, `test_routes.py` | `api/tests/**` | Rewritten/extended to 273 tests across core, normalization, privacy, ingestion, query API, fixtures and red-team cases |
| `docs/code-quality-report.md` | `docs/CODE_QUALITY.md` | Filled with real Phase 1–6 gate history and metrics; no copied numbers |
| `api/Dockerfile` / `docker-compose.yml` | same names | API-only single-worker image; removed Postgres service; `data/` bind volume; UID/GID override note; healthcheck |
| `.skel.json` (dev-only) | `.skel.json` | Layers/invariants updated to four pillars; still scaffold metadata, not part of runtime/quality gate |

## Deliberately not reused

- PoW, ECDSA, Merkle, custody chain, `hklib.py` formulas
- MinIO/N1/N2/N3 storage, WORM, integrity verifier/repair, archive worker
- HK batch schema, HK-specific ingest checks, jury auth/approvals, crypto-erasure, forensics
- HK metrics names, Prometheus/Grafana, preuves, test-logs, kit contracts
- Postgres/psycopg/psycopg-pool, TimescaleDB extension/retention, Docker Postgres service
- `.env` or any real secrets
- Old `routes/`, `services/`, Postgres migration seed, and empty scaffold stubs

## Delivered for the challenge (was “add next”)

1. `normalization/*`: pure date, drug, LOINC unit, blank, duplicate and patient-reference rules.
2. `privacy/*`: HMAC pseudonyms, PHI allowlist/strip/scan, row hash, k-anonymity, fail-closed audit, optional date shift.
3. `ingestion/*`: streaming CSV reader, DuckDB Appender repo, atomic temp-DB pipeline, ingest report, CLI; `scripts/pipeline.sh`.
4. `query_api/*`: whitelisted aggregate, locked research query, ingest/quality reports, sync routes, safe errors, shared refusal/audit guard; `scripts/api.sh`.
5. Synthetic valid/bad fixtures, 273 tests, full-dataset acceptance, demo script, design note, quality report and AI log.
6. Optional bonuses: `--shift-dates` deterministic date shifting (research answer invariant) and
   `GET /api/v1/quality/report` self-auditing quality report.
7. Phase 7 hardening: per-client query rate limit (`MCDP_RATE_LIMIT_PER_MINUTE`, HTTP 429 +
   `rate_limited` audit, hashed ephemeral client key) and GitHub Actions CI workflow.

## Remaining follow-ups (not required for core acceptance)

- If a strict sub-30 s full ingest is required, stage the large observations CSV via DuckDB
  `read_csv(..., all_varchar=true)` into a temp table and drop it before commit (Python CSV
  streaming currently takes ~41 s with the Appender bulk path).
- Production hardening beyond the demo: per-client rate limiting is now coded (Phase 7);
  complementary-query suppression, pre-execution narrow-selector rejection, rounding/noise and
  manual audit review remain documented in [[DESIGN]] but not coded.
- `.skel.json` file/symbol hashes still reflect the initial scaffold; regenerate with the
  external skel tool if that dev aid is used again.
