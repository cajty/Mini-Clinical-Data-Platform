---
title: AI log
aliases:
  - AI_LOG
  - AI tools log
tags:
  - project/mcdp
  - ai-log
  - compliance
date: 2026-12-27
related:
  - "[[Home]]"
  - "[[CODE_QUALITY]]"
  - "[[REUSE_MAP]]"
  - "[[DESIGN]]"
---

# AI log — Mini Clinical Data Platform

Declare every AI tool used and what it contributed. Update during the build.

| Date | Tool | Prompt / task | What it helped with | What was checked |
|---|---|---|---|---|
| 2026-12-27 | Claude Code CLI (model configured: `deepseek-flash`) | “Create a phase plan from `docs/PRODUCT_REQUIREMENTS.md` based on the domain; check pylint, radon, vulture, import-linter at every part” | Produced `docs/PLAN.md`: pillar-aligned phases 0–6, locked rule/unit/api decisions, per-phase quality gate and R1–R16 traceability | Plan checked against PRD scope, scaffold gaps, scoped constraints (DuckDB, single writer/worker, k-anonymity, no raw PHI) |
| 2026-12-27 | Claude Code CLI (`deepseek-flash`) | Phase 0–1: baseline + foundation | Replaced Postgres/psycopg with DuckDB 2.0.1 config, schema, core DB helpers, process lock, schema loader; app shell + `/health`; new tests; updated `.importlinter`/`quality.sh` radon threshold | `pytest` 37 passed; pylint 10.00; radon all A; vulture 80 clean; 6/6 import contracts; no Postgres leftovers |
| 2026-12-27 | Claude Code CLI (`deepseek-flash`) | Phase 2: normalization | Implemented pure date/drug/unit/blank/duplicate/patient-reference rules, rule registry/factory, 112-code LOINC unit registry and tests | Unit decisions checked against source observations profile; pytest 131; all four quality tools; vulture 60 triage |
| 2026-12-27 | Claude Code CLI (`deepseek-flash`) | Phase 3: privacy | Implemented HMAC pseudonyms without raw-ID cache, PHI allowlists/strip/scan, hashed row references, k-anonymity refusal, serialized fail-closed audit writer; tests | Privacy tests for allowlist, schema scan, threshold boundaries, audit concurrency/fail-closed; pytest 185; quality gate |
| 2026-12-27 | Claude Code CLI (`deepseek-flash`) | Phase 4: ingestion + commit request | Implemented CSV reader, DuckDB repo/pipeline with atomic temp-DB rebuild and process lock, report, CLI, `pipeline.sh`/`api.sh`, valid/bad fixtures, privacy scans; initialized Git and committed phases 1–4 on branch `phase-4-ingestion` (commit `639ff0c`) | 209 tests; bad-fixture ledger counts; DB/log raw-sentinel scans; rollback/lock/idempotence tests; full-dataset run after switching bulk inserts from `executemany` (>10 min) to DuckDB `Appender` (40.98 s); quality gate |
| 2026-12-27 | Claude Code CLI (`deepseek-flash`) | Phase 5: query API | Implemented whitelisted aggregate builder/validator, locked research SQL, short-lived read-only repo, Pydantic models, refusal/audit guard, sync routes, safe validation handler; found DuckDB mixed read/write process conflict and added shared `DB_ACCESS_LOCK` | 50 new tests; locked research SQL returns 66 on full dataset; 9/10/0 threshold tests; refusal body has no count; audit details contain no values/counts; concurrent read+audit test; quality gate |
| 2026-12-27 | Claude Code CLI (`deepseek-flash`) | Phase 6: acceptance, demo, docs, bonuses | Added `scripts/demo.sh`, red-team tests, `docs/DESIGN.md`, README/Home/Reuse updates, optional `--shift-dates` bonus and `/api/v1/quality/report`; fixed radon B blocks; Docker smoke test | Demo passed (66 answer, bad-input report, 403 refusal); full privacy scan 529 sentinels → 0 matches in DB/API/logs; full dataset 1,891,032 read = 1,874,997 accepted + 14,680 rejected + 1,355 removed, 40.98 s; Docker build + `/health` 200 + 403 refusal; final `quality.sh` green (273 tests, pylint 10.00, radon all A, vulture 80 clean, 6/6 contracts) |
| 2026-12-27 | Claude Code CLI (`deepseek-flash`) | Phase 7: post-plan hardening | Added per-client sliding-window query rate limit (`MCDP_RATE_LIMIT_PER_MINUTE`, hashed ephemeral client key, HTTP 429 + `rate_limited` audit) and GitHub Actions quality workflow; updated docs and tests | 289 tests pass; rate-limit window/pruning/429/audit tests; no client address persisted; quality gate green (pylint 10.00, radon all A, vulture 80 clean, 6/6 contracts) |

## Tools and licences

- **Claude Code CLI** (Anthropic harness; model configured as `deepseek-flash`) used for planning,
  implementation, tests, documentation and local verification via tool calls. No external
  patient data was sent to the model; inputs were project files, the synthetic Coherent Data
  Set, PRD/plan text and locally generated test fixtures. No `.env` or secrets were shared.
- **Runtime dependencies** (locked in `requirements.txt`): FastAPI 0.115.12, uvicorn 0.34.2,
  DuckDB 2.0.1 (transitive Pydantic). All are open-source; see upstream licences.
- **Dev/quality dependencies** (locked in `requirements-dev.txt`): pytest 9.2.0, httpx 0.29.0,
  pylint 4.2.0, radon 6.0.1, vulture 2.16, import-linter 2.17 — open-source upstream licences.
- **Prior work**: initial scaffold reused/adapted from the team's HK2026 project; see
  [[REUSE_MAP]] for what was kept and what was removed. No third-party code was copied into
  the project by the AI beyond the locked dependencies.

## Verification and limits

- **Automated verification run during the build:** `./scripts/quality.sh` (pytest, pylint
  duplication, radon threshold, vulture 80, import-linter), `./scripts/demo.sh`,
  full-dataset pipeline and privacy scan, and a Docker build/smoke test. Details are recorded
  in [[CODE_QUALITY]] and [[DESIGN]].
- **Human review:** AI output is a draft until reviewed by the submitting developer/judges.
  Before submission, review `docs/DESIGN.md`, `docs/CODE_QUALITY.md`, `docs/REUSE_MAP.md` and
  the commit diff, confirm no real patient data/secrets are present, and keep `docs/AI_LOG.md`
  updated if any further AI assistance is used.
