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
---

# Rapport qualité de code — pylint, radon, vulture, import-linter

Fill this report after each quality run. Do **not** copy HK2026 numbers.

- Date : 2026-12-27
- Scope : `api/app` — through Phase 4 (foundation + normalization + privacy + ingestion)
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
  ISO-8601 primitives are reused from `core/timeutil.py` instead of duplicated in
  `normalization/dates.py`; audit metadata validators live once in `privacy/audit.py`; one
  `FORBIDDEN_IDENTIFIER_COLUMNS` set; ingestion uses one `_insert_rows` helper and table-driven
  required-field constants; no copy-pasted per-file validation loops. No suppressions.

## radon — cyclomatic complexity

- Blocks analyzed : 140 top-level blocks across `api/app` (+2 closures checked by the gate)
- Average : 2.37 (A)
- Distribution : A 140 · B 0 · C 0 · D 0 · E 0 · F 0
- Max complexity : 5
- Remaining B blocks : none (target 0 B met)
- Two Phase 4 functions initially reached B (6): `privacy.phi.strip_phi` (repeated ID
  branches) and `ingestion.cli.main` (inline try/except + argument conditional). Both were
  split/table-driven back to grade A before exit.
- Gate hardening : `quality.sh` parses `radon cc -j` and fails on any block (including
  closures) > 10; the CLI alone only prints a report.

## vulture — dead code

- `--min-confidence 80` : 0 hits (clean).
- `--min-confidence 60` review : 10 hits, all triaged, no dead ingestion code found.
  - Pending Phase 5 query/API wiring:
    - `privacy.audit.record_query_audit`, `privacy.k_anonymity.enforce_min_group`,
      `privacy.k_anonymity.refusal_body`
    - `core.timeutil.isoformat_utc` (report timestamp helper)
    - `ingestion.report.count_by_rule` (shared report helper exercised by tests; wire in
      `/api/v1/ingest/report` or remove if unused)
  - Pending parity/review:
    - `normalization.dates.is_at_least_age` — locked age-rule reference helper; ingest does
      not filter by age (the research query applies the locked SQL rule); keep for parity
      tests or remove at Phase 5/6 cleanup
    - `privacy.phi.allowed_columns` — public allowlist accessor used in privacy tests/schema
      review; remove or wire if no runtime caller remains
  - Pending bonus / later phase:
    - `normalization.dates.shift_date` — Phase 6 date-shifting bonus; remove if skipped
  - Framework-called FastAPI handlers (false-positive class):
    - `main.health`, `query_api.router.handle_app_error` — invoked by FastAPI registration
- Removed in Phase 1 : unused scaffold helpers `unix_now`, `age_seconds`, `not_implemented`,
  `NotFoundError`, `ForbiddenError`; empty pillar stubs; legacy `routes/` and `services/`.
- Phase 4 wiring cleared : all normal ingestion rule/export functions are now called by
  `ingestion/pipeline.py`; `privacy.phi.strip_phi` and `pseudonym` are wired through it;
  `privacy.phi.scan_for_phi` guards the loaded schema; `core.db.load_schema` is wired through
  `ingestion.repo`; `privacy.row_hash` feeds every issue ledger row.
- No blanket vulture ignore list was added.

## import-linter — dependency direction

- Contracts : 6 forbidden-dependency contracts, all kept (0 broken).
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
- Phase 2 check : `normalization/*` is pure and imports only stdlib + `core.timeutil`; no
  imports of `privacy`, `ingestion`, or `query_api`.
- Phase 3 check : `privacy/*` imports only stdlib, `duckdb`, and `core` (`errors`, `db`);
  no imports of `normalization`, `ingestion`, or `query_api`. `core` still imports no pillars.
- Phase 4 check : `ingestion/*` imports only `normalization`, `privacy`, `core` (and stdlib);
  no `query_api`; analyzed 31 files / 34 dependencies, all contracts kept.

## Full-dataset benchmark — Phase 4

- Folder: `data/coherent-clinical-data-csv` — 1,891,032 data rows.
- Initial implementation used DuckDB `executemany` and exceeded 10 minutes (stopped); DuckDB
  per-row prepared execution was the bottleneck.
- Change: `ingestion/repo.py` bulk inserts now use DuckDB's `Appender` with explicit column
  lists inside the same transaction (rollback verified by test); Python CSV streaming and the
  per-rule issue ledger are unchanged. No raw staging table is created.
- Final command:
  `MCDP_HMAC_KEY=<benchmark-only> ./scripts/pipeline.sh --data data/coherent-clinical-data-csv --db-path /tmp/mcdp-full.duckdb`
- Result: **40.98 s** wall time, **489,100 KB** max RSS, 166 MB DuckDB file.
- Report: read 1,891,032 = accepted 1,874,997 + rejected 14,680 + removed 1,355.
  - `unit_mismatch` 14,680: eGFR `mL/min` variant 14,640 + `[iU]/L` 30 + `g/dL` 10
    (canonical-unit policy from `normalization/units.py`).
  - `duplicate_row` 1,355: medications 66 + observations 1,289.
  - All other rule counts 0 on this folder.
- Decision: keep Python CSV streaming with the Appender bulk path. Wall time is slightly
  above the ~30 s aspirational threshold; the DuckDB `read_csv` `all_varchar` temp-staging
  fallback in [[PLAN]] is not implemented. If a strict sub-30 s target is required, the next
  step is staging only the large observation file and transforming/deduping it in SQL, while
  keeping HMAC pseudonymization and the issue ledger in Python and dropping staging before
  commit.

## Interpretation for demo

- Duplication : shared infrastructure lives in `core/`; each clinical rule has one home in
  `normalization/`; 112 registered numeric LOINC canonical units (including 5 documented
  mixed-unit choices) live in one table; audit metadata has one whitelist validator;
  ingestion has one insert path and one rule loop.
- Complexity : every block through Phase 4 is grade A (max 5), small enough to test.
- Dead code : high-confidence scan clean; the 80% gate hides some unused functions, so the
  60% review is run each phase and its hits are explicitly triaged.
- Layers : `main` is a thin shell; app lifecycle/error wiring lives in `query_api.router`;
  `core` is isolated from all pillars; normalization does no I/O; privacy owns pseudonyms,
  allowlists, row hashes, k-anonymity, and fail-closed serialized audit writes; ingestion
  orchestrates through those pillars without HTTP imports. The forbidden contracts match
  the four challenge pillars instead of the old scaffold layers.
