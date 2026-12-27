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
---

# What was reused from HK2026 and what was changed

## Reused / adapted

| HK2026 source | New file | Change |
|---|---|---|
| `api/app/config.py` | `api/app/config.py` | `MCDP_*` env names; removed HK/MinIO/jury secrets; added `min_group_size` |
| `api/app/main.py` | `api/app/main.py` | Minimal FastAPI assembly; only health route |
| `api/app/core/db.py` | `api/app/core/db.py` | Docstring only; plain Postgres pool |
| `api/app/core/errors.py` | `api/app/core/errors.py` | Removed HK-specific ingest checks; added clinical `ValidationError`, `PrivacyRefusalError` |
| `api/app/core/logging.py` | `api/app/core/logging.py` | Added patient identifiers (`patient_id`, `mrn`, `name`, `address`, `dob`, ...) to redaction keys |
| `api/app/core/pseudonym.py` + `hklib.pseudonym` | `api/app/core/pseudonym.py` | Self-contained HMAC-SHA256, no kit dependency; added readable `fake_id(prefix, ...)` |
| `api/app/core/timeutil.py` | `api/app/core/timeutil.py` | Removed HK freshness window helper; kept UTC/ISO helpers |
| `api/app/core/rest.py` | `api/app/core/rest.py` | Removed SUJET reference |
| `api/app/routes/health.py` + `services/gateway/health.py` | same paths | Minimal health payload |
| `db/migrations/001_socle.sql` (`rejections`, `audit_log`) | `db/migrations/001_ingest_and_query_audit.sql` | Removed Timescale/custody/events; added `ingest_issues` and `query_audit` |
| `.pylintrc`, `.importlinter`, `.gitignore`, `.dockerignore` | same names | Adapted layers and local paths |
| `api/tests/test_config.py`, `test_helpers.py`, `test_routes.py` | adapted | Kept test patterns; dropped HK crypto/kit tests |
| `docs/code-quality-report.md` | `docs/CODE_QUALITY.md` | Blank template to rerun on this repo |
| `api/Dockerfile` | `api/Dockerfile` | Simple non-root Python image, no offline wheel copy |

## Deliberately not reused

- PoW, ECDSA, Merkle, custody chain, `hklib.py` formulas
- MinIO/N1/N2/N3 storage, WORM, integrity verifier/repair, archive worker
- HK batch schema, exact 7 ingest checks, jury auth/approvals, crypto-erasure, forensics
- HK metrics names, Prometheus/Grafana, preuves, test-logs, kit contracts
- TimescaleDB extension/retention
- `.env` or any real secrets

## Add next for the challenge

1. `services/gateway/normalize.py`: date, drug, lab unit, duplicate, blank, unknown patient rules.
2. `services/gateway/ingest_csv.py` + `services/hot_database/ingest_repo.py`: load 4 CSVs, write `ingest_issues`.
3. `services/gateway/queries.py` + `routes/queries.py`: aggregate counts only, refuse groups < 10, write `query_audit`.
4. `db/migrations/002_clinical.sql`: normalized clinical tables with FKs/constraints.
5. Tests for bad inputs + privacy leak scan + k-anonymity refusals.
