---
title: Code quality report
aliases:
  - CODE_QUALITY
  - Rapport qualité de code
tags:
  - project/mcdp
  - quality
date: 2026-12-27
related:
  - "[[Home]]"
  - "[[REUSE_MAP]]"
  - "[[AI_LOG]]"
  - "[[PLAN]]"
  - "[[DESIGN]]"
---

# Rapport qualité de code — pylint, radon, vulture, import-linter

Fill this report after each quality run. Do **not** copy HK2026 numbers.

- Date : 2026-12-27
- Scope : `api/app` — final, through Phase 7 (foundation, normalization, privacy, ingestion, query API, bonuses, hardening)
- Tools : pylint (`.pylintrc`: `duplicate-code`), radon, vulture, import-linter (`.importlinter`)
- Command : `./scripts/quality.sh`

## Gate history

| Date | Phase | pytest | pylint | radon | vulture | import-linter |
|---|---|---|---|---|---|---|
| 2026-12-27 | 0 — scaffold baseline | Old Postgres tests/config and empty pillar stubs were present | Gate not green before restructure | Not a gate | Not a gate | Old `routes -> gateway -> hot_database -> core` layers |
| 2026-12-27 | 1 — foundation | 37 passed | 10.00/10, 0 `R0801` | 41 blocks, max 5, avg 2.27 (A), A:41 B:0 | 80: 0 hits; 60 review: 9 triaged | 6 kept, 0 broken |
| 2026-12-27 | 2 — normalization | 131 passed | 10.00/10, 0 `R0801` | 59 blocks (+2 closures), max 5, avg 2.20 (A), A:59 B:0 | 80: 0 hits; 60 review: 20 triaged | 6 kept, 0 broken |
| 2026-12-27 | 3 — privacy | 185 passed | 10.00/10, 0 `R0801` | 81 blocks (+2 closures), max 5, avg 2.33 (A), A:81 B:0 | 80: 0 hits; 60 review: 24 triaged | 6 kept, 0 broken |
| 2026-12-27 | 4 — ingestion | 209 passed | 10.00/10, 0 `R0801` | 140 blocks (+2 closures), max 5, avg 2.37 (A), A:140 B:0 | 80: 0 hits; 60 review: 10 triaged | 6 kept, 0 broken |
| 2026-12-27 | 5 — query API | 259 passed | 10.00/10, 0 `R0801` | 180 blocks (+3 closures), max 5, avg 2.34 (A), A:180 B:0 | 80: 0 hits; 60 review: 14 triaged | 6 kept, 0 broken |
| 2026-12-27 | 6 — acceptance + bonuses | 273 passed | 10.00/10, 0 `R0801` | 190 blocks (+3 closures), max 5, avg 2.32 (A), A:190 B:0 | 80: 0 hits; 60 review: 17 triaged | 6 kept, 0 broken (37 files, 52 deps) |
| 2026-12-27 | 7 — hardening: rate limit + CI (final) | **289 passed** | **10.00/10, 0 `R0801`** | **200 blocks (+3 closures), max 5, avg 2.39 (A), A:200 B:0** | **80: 0 hits; 60 review: 17 triaged** | **6 kept, 0 broken** (38 files, 54 deps) |

The Phase 0 row records the scaffold state that was replaced in Phase 1; Phase 1 is the first
run with the target DuckDB architecture and the full quality gate.

## Commands

```bash
./scripts/setup-dev.sh
./scripts/quality.sh
```

Manual commands:

```bash
.venv/bin/python -m pytest -q api/tests
.venv/bin/python -m pylint api/app
.venv/bin/python -m radon cc api/app -s -a
.venv/bin/python -m vulture api/app --min-confidence 80
.venv/bin/python -m vulture api/app --min-confidence 60
PYTHONPATH=api .venv/bin/lint-imports --no-logo
```

## pylint — duplication (R0801)

- Result : 10.00/10, 0 `R0801` messages.
- Fixes applied : legacy Postgres/pillar stubs removed; shared error/HTTP helpers live in
  `core`; DB/transaction/lock helper logic is in one module (`core/db.py`); date-only and
  ISO-8601 primitives are reused from `core/timeutil.py`; audit metadata validators live once
  in `privacy/audit.py`; one `FORBIDDEN_IDENTIFIER_COLUMNS` set; ingestion uses one
  `_insert_rows` helper and table-driven required-field constants. Phase 5 initially hit one
  `R0801` between the refusal/audit tails of `query_api/aggregate.py` and
  `query_api/research.py`; both now call the single `query_api/guard.py::guard_counts` gate.
  No suppressions.

## radon — cyclomatic complexity

- Blocks analyzed : 200 top-level blocks across `api/app` (+3 closures checked by the gate)
- Average : 2.39 (A)
- Distribution : A 200 · B 0 · C 0 · D 0 · E 0 · F 0
- Max complexity : 5
- Remaining B blocks : none (target 0 B met)
- Fixes in Phases 4–7 : `privacy.phi.strip_phi` and `ingestion.cli.main` (Phase 4),
  `query_api.aggregate._validate_range` (Phase 5), `privacy.date_shift.date_offset` and
  `query_api.repo.fetch_query_audit_summary` (Phase 6), and
  `privacy.rate_limit.ClientRateLimiter.__init__` (Phase 7, split `_require_limit` /
  `_require_window`) were all reduced back to A.
- Gate hardening : `quality.sh` parses `radon cc -j` and fails on any block (including
  closures) > 10; the CLI alone only prints a report.

## vulture — dead code

- `--min-confidence 80` : 0 hits (clean).
- `--min-confidence 60` review : 17 entries, all triaged, no dead code found.
  - Pydantic model fields/config (runtime-read by Pydantic; false-positive class):
    - `query_api/models.py`: `model_config`, `patient_count`, `last_ingest` (×2),
      `accepted_totals` (×2), `ingest_rule_counts`, `query_audit`
  - Framework-called FastAPI handlers/routes (invoked by registration/decorators):
    - `main.health`
    - `query_api/router.py`: `handle_app_error`, `handle_request_validation`,
      `aggregate_query`, `research_metformin_hba1c`, `ingest_report`, `quality_report`
  - Kept public/parity helpers:
    - `normalization.dates.is_at_least_age` — locked age-rule parity helper; the research query
      applies the SQL rule; exercised by normalization tests
    - `privacy.phi.allowed_columns` — allowlist accessor used by privacy tests/schema review
- Removed in Phase 1 : unused scaffold helpers `unix_now`, `age_seconds`, `not_implemented`,
  `NotFoundError`, `ForbiddenError`; empty pillar stubs; legacy `routes/` and `services/`.
- Removed in Phase 6 : unused `ingestion.report.count_by_rule` helper.
- Wired/cleared across phases : all ingestion rule exports (Phase 4); `privacy.audit`,
  `privacy.k_anonymity.enforce_min_group`/`refusal_body`, `core.timeutil.isoformat_utc`
  (Phase 5); `normalization.dates.shift_date` via optional `--shift-dates` bonus (Phase 6).
- No blanket vulture ignore list was added.

## import-linter — dependency direction

- Contracts : 6 forbidden-dependency contracts, all kept (0 broken); analyzed 37 files /
  52 dependencies.
  - `core` imports no pillars
  - `normalization` imports only `core`
  - `privacy` imports only `core`
  - `ingestion` does not import `query_api`
  - `query_api` imports only `privacy` and `core`
  - `main` imports only `config` and `query_api.router` (direct-import check;
    `allow_indirect_imports = True` documented because `main -> query_api.router -> core`
    is the intended allowed chain)
- Note : `api/app/config.py` is top-level shared settings, not a pillar; `app.core` may use
  stdlib + `duckdb` only. Legacy `routes/`, `services/` removed.
- Phase 2 check : `normalization/*` is pure and imports only stdlib + `core.timeutil`.
- Phase 3 check : `privacy/*` imports only stdlib, `duckdb`, and `core` (`errors`, `db`).
- Phase 4 check : `ingestion/*` imports only `normalization`, `privacy`, `core` (and stdlib).
- Phase 5 check : `query_api/*` imports only stdlib, pydantic, fastapi, `privacy`, and
  `core`; no `normalization` or `ingestion` imports (research SQL repeats code/unit
  predicates instead of importing normalization rules).
- Phase 6 check : `privacy/date_shift.py` is pure stdlib; ingestion imports it via `privacy`;
  quality-report endpoint composes existing query_api repo helpers only.
- Phase 7 check : `privacy/rate_limit.py` is pure stdlib; router imports it via `privacy`;
  CI workflow is outside Python package boundaries.

## Phase 5–6 implementation and acceptance checks

- **Research answer.** Locked research SQL returns **66** on the full dataset, matching the
  naive preview. The service writes one allowed `metformin_hba1c_query` audit row with only
  `endpoint` and `min_group_size` details.
- **Refusal/validation safety.** Small cells (including 9 and 0 for research, and any small
  aggregate cell or narrow singling filter) return HTTP 403 with only `error` and `reason`,
  never a count/rows/threshold number. Whitelist validation denials write
  `result=denied, cause=validation` audit rows with only endpoint/minimum metadata. Pydantic
  request errors return a static 422 body without echoing input values.
- **Routes.** Aggregate, research, ingest-report and quality-report handlers are sync `def`
  functions (threadpool-friendly); OpenAPI has no patient/encounter identifier parameters.
- **Mixed-mode concurrency.** DuckDB rejects mixing read-only and write connections in one
  process (`ConnectionException`). `core.db.DB_ACCESS_LOCK` (`RLock`) is shared by
  `query_api/repo.py` read connections and `privacy/audit.py` write connections; concurrent
  read + audit tests pass with all audit rows written.
- **Date shifting bonus.** `--shift-dates` applies a deterministic bounded offset derived
  from the patient pseudonym to all dates for that patient; intervals and the research answer
  are unchanged (tested on unshifted vs shifted DBs). Default off.
- **Quality report bonus.** `GET /api/v1/quality/report` returns ingest rule counts + query
  audit totals, refusals by cause and counts per action — counts only.
- **Phase 7 rate limit.** Aggregate and research routes share an in-memory, thread-safe
  sliding-window budget per hashed client key (`MCDP_RATE_LIMIT_PER_MINUTE`, default 60;
  single API worker; reset on restart). Over-budget requests return HTTP 429
  `{"error":"rate_limited","reason":"client query rate limit exceeded"}` and a fail-closed
  `query_audit` row (`result=denied`, `cause=rate_limited`, endpoint/minimum metadata only;
  no raw client address stored or logged). Unit tests cover window recovery, stale-key pruning
  and validation; route test covers 429 body and audit rows.
- **Phase 7 CI.** `.github/workflows/quality.yml` runs `./scripts/quality.sh` and synthetic
  valid/bad ingestion smoke tests on Python 3.12.
- **Demo.** `./scripts/demo.sh` passed end-to-end: full ingest report, API answer `66`,
  synthetic bad-input report with every rule, small-fixture privacy refusal HTTP 403.
- **Full privacy scan.** 529 sampled raw identifiers/PHI/encounter/payer values from source
  CSVs → **0** matches across all 7 DuckDB tables (1.8M+ rows), schema column scan, API
  responses and demo logs.
- **Docker.** `docker compose config` valid; image built and smoke-tested with host
  `MCDP_UID`/`MCDP_GID`: `/health` 200, small-fixture research refused 403 and audit write
  succeeded under the mounted `data/` volume. Container requires write access to `data/` for
  lock/audit WAL; single-host lock only.
- **Full-dataset benchmark.** Initial DuckDB `executemany` exceeded 10 minutes; switched to
  DuckDB `Appender` with explicit columns inside one transaction. Final full run: **40.98 s**
  wall, 489,100 KB RSS, 166 MB DB; read 1,891,032 = accepted 1,874,997 + rejected 14,680 +
  removed 1,355. Python CSV streaming retained; `read_csv` temp-staging fallback documented in
  [[PLAN]]/[[DESIGN]] as a follow-up if a strict sub-30 s target is required.

## Interpretation for demo

- Duplication : shared infrastructure lives in `core/`; each clinical rule has one home in
  `normalization/`; 112 registered numeric LOINC canonical units (including 5 documented
  mixed-unit choices) live in one table; audit metadata has one whitelist validator; query
  refusal/audit has one shared guard.
- Complexity : every block through Phase 7 is grade A (max 5), small enough to test.
- Dead code : high-confidence scan clean; the 80% gate hides some unused functions, so the
  60% review is run each phase and its hits are explicitly triaged.
- Layers : `main` is a thin shell; app lifecycle/error wiring lives in `query_api.router`;
  `core` is isolated from all pillars; normalization does no I/O; privacy owns pseudonyms,
  allowlists, row hashes, k-anonymity, date shift offsets, and fail-closed serialized audit
  writes; ingestion orchestrates through those pillars without HTTP imports; query API
  consumes normalized columns through `privacy`/`core` only. The forbidden contracts match
  the four challenge pillars instead of the old scaffold layers.
