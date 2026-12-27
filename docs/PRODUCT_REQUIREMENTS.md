---
title: Product requirements
aliases:
  - PRD
  - PRODUCT_REQUIREMENTS
tags:
  - project/mcdp
  - requirements
  - architecture
date: 2026-12-27
related:
  - "[[Home]]"
  - "[[REUSE_MAP]]"
  - "[[CODE_QUALITY]]"
  - "[[AI_LOG]]"
---

# Product requirements — Mini Clinical Data Platform

Status: draft for review. Updated 2026-12-27.

## Goal

Turn four raw synthetic CSV files into one clean, private, queryable dataset, and answer:

> How many patients aged 18 or over when they started metformin, with type 2 diabetes,
> had at least one HbA1c above 5.7% after their first metformin date?

Scoring priorities: correctness (25), privacy and safety (25), code quality (20),
original thinking (15), demo and AI log (15). Privacy and correctness come first.

## Database decision — DuckDB

Chosen: **DuckDB** (`duckdb==2.0.1`, Python ≥3.11; Docker base 3.12), single embedded file
at `MCDP_DB_PATH` (default `data/mcdp.duckdb`).

Why:
- Local analytics workload: 1.9M rows, aggregations and `COUNT(DISTINCT)` in milliseconds.
- Zero-server, zero-Docker developer experience; one file, delete to reset.
- Native fast CSV reading and SQL window functions (for example first metformin per patient).
- Easy one-command run on any folder with the same CSV layout, offline.

Accepted constraints (must be enforced by design):
1. **One writer process.** Pipeline runs before the API starts, or with the API open read-only.
   No two processes write the same `.duckdb` file at the same time.
2. **Single API process.** One uvicorn worker only. DuckDB is not a client/server database.
3. **Sync driver.** `duckdb` Python calls block; FastAPI endpoints use `def` routes or run calls
   in a threadpool. One connection per call/thread; no shared connection across threads.
4. **Serialized audit writes.** `query_audit` inserts go through an app-level write lock and a
   short write connection; API reads use read-only connections.
5. **No auto-installed extensions.** Pipeline works offline with core DuckDB only.
6. **No raw identifiers persisted.** Duplicate/validation staging happens in temp tables
   dropped before commit, or in memory; final DB holds pseudonymized rows only.

DuckDB tune-ups (adopted):
- **Explicit schema on any CSV read**: pass explicit columns with `all_varchar=true`
  (plus `header=true`); never rely on type sniffing (loses leading zeros, conflates
  empty/missing, fails late on bad cells).
- **Connection config**: set `memory_limit` and `threads` explicitly per connection.
- **Indexes after bulk load**: create secondary indexes only after ingestion finishes;
  indexes slow bulk inserts.
- **Ingestion path**: default is Python `csv` streaming so every row gets line number +
  per-rule ledger. If ingestion is slow (>~30s on the 1.9M-row folder), switch the bulk load
  to DuckDB `read_csv` into a temp staging table (explicit `all_varchar` columns), then run
  normalization rules and drop the temp table before commit. Benchmark before switching.
- **Concurrency verified against DuckDB docs**: one process may read+write; other processes
  open with `access_mode='READ_ONLY'`. Avoid CLI pipeline and API writing the same file at
  once; retry whole transaction on optimistic conflict if any.

Scaffold changes required:
- Replace `psycopg` / `psycopg-pool` with `duckdb==2.0.1` in `requirements.txt`.
- Rewrite `api/app/core/db.py` as a DuckDB connection/transaction helper (read-only open for
  API, write connection + lock for audit, `run_in_threadpool` compatible).
- Adapt SQL migrations to DuckDB dialect (sequences for ids, `JSON` type, `TIMESTAMP`),
  loaded by the pipeline instead of the Postgres init mount.
- Drop the `postgres` service from `docker-compose.yml`; API container mounts the `data/` volume
  or runs locally.
- Config: replace Postgres `db_*` settings with `MCDP_DB_PATH` (keep `MCDP_HMAC_KEY`,
  `MCDP_MIN_GROUP_SIZE`, `MCDP_PUBLIC_PORT`).

## Dependencies (locked)

Runtime — `requirements.txt`:
```text
fastapi==0.115.12
uvicorn==0.34.2
duckdb==2.0.1
```
- `pydantic` comes transitively with FastAPI; used for API request/response models.
- `uvicorn` runs with **one worker** (`--no-access-log`).
- No ORM (`sqlalchemy`/`sqlmodel` rejected): raw DuckDB SQL + Pydantic models; no
  `duckdb-engine` third-party dialect.
- No pandas/polars/pyarrow/pandera/Great Expectations: stdlib `csv` + pure Python rules +
  DuckDB SQL covers the workload.

Dev + quality — `requirements-dev.txt` (unchanged):
```text
pytest==9.2.0
httpx==0.29.0
pylint==4.2.0
radon==6.0.1
vulture==2.16
import-linter==2.17
```
Scripts use `bash`, `pip`, `venv`, `curl`; Docker optional for API container only.

## Functional requirements

| ID | Requirement |
|---|---|
| R1 | `./scripts/pipeline.sh --data <dir>` creates/rebuilds the DuckDB file, loads the 4 CSVs, prints an ingest report. Re-runnable (idempotent reset) and transactional. |
| R2 | Stream or stage rows with explicit schemas (`all_varchar=true` if DuckDB `read_csv` staging): validate → normalize → pseudonymize → insert. Raw names, addresses and IDs never reach persistent tables, logs, issues or API output. Temp staging dropped before commit. |
| R3 | Every rejected or removed row is recorded in `ingest_issues` (file, row number, rule, reason, action). Report counts per rule. |
| R4 | Dates: accept date-only `YYYY-MM-DD` and ISO-8601 UTC timestamps, store one format — UTC calendar `date` (time dropped). Reject missing/impossible dates on required fields. |
| R5 | Drug names normalized (trim, lowercase, collapse spaces). Metformin detected by token `metformin` in the generic drug name; RxNorm code kept. |
| R6 | Lab units: canonical unit per LOINC. HbA1c (`4548-4`) must be numeric with unit `%`; wrong/missing unit or non-numeric value → reject with rule. |
| R7 | Blank policy: required fields reject; documented optional fields allowed (`STOP`, `DEATHDATE`, `REASONCODE`/`REASONDESCRIPTION`, patient optional columns, observation `ENCOUNTER`, blank `UNITS` on non-required tests). |
| R8 | Exact duplicate rows removed and logged; rows referencing an unknown patient rejected. |
| R9 | Pseudonyms: stable HMAC-SHA256 fake IDs from `MCDP_HMAC_KEY`, applied to patient and encounter IDs; readable prefix. No pseudonym map table. |
| R10 | Query API: safe aggregate endpoint (group by diagnosis / drug / lab with whitelisted filters, no free SQL) plus named research endpoint for the main question. |
| R11 | Minimum group size `MCDP_MIN_GROUP_SIZE` (default 10). Any count below it → refusal response, no number, row written to `query_audit`. Refuse whole query if any cell is too small. |
| R12 | API never returns individual records or identifying fields. |
| R13 | Bad-input fixtures and tests: wrong unit, impossible date, unknown patient, blank required value, duplicate row, singling query refusal (at least these; add one more). |
| R14 | Demo script: run pipeline → show research answer → show bad-input rejections and privacy refusal. |
| R15 | One-page design note: rules, limits, query-inference handling, what was rejected and why, AI log in `AI_LOG.md`. |
| R16 | Reusable: data folder is an argument; no patient IDs, answers or paths hardcoded. Same layout with different patients works. |

## Query semantics (locked)

- **Age ≥ 18 at first metformin date**: `birth_date <= first_metformin_date - 18 years`.
- **First metformin date** = earliest valid `START` date across deduplicated metformin rows.
- **Type 2 diabetes** = condition code `44054006` on any date.
- **HbA1c** = observation code `4548-4`, unit `%`, numeric value strictly `> 5.7`, observed on a
  calendar date strictly later than the first metformin date (same day does not count).
- **Count** = `COUNT(DISTINCT patient_pseudo)`.
- A count `< 10` is refused and audited; no partial/true count is returned.

## Privacy and safety

- Drop at ingest: names, SSN, drivers, passport, address, city/state/county/ZIP, lat/lon,
  birthplace, prefix/suffix/maiden, payer ID.
- Rejection reasons carry no raw values; optional row hash only.
- Existing logger redaction stays; no secrets or identifiers in logs.
- Query-inference design (written, not coded): per-query minimum cell alone allows
  differencing/complementary queries. Mitigations to document: global minimum cell, audit
  trail, rate limit/budget per client, reject overly narrow selectors, suppress complementary
  small cells, consider rounding/noise, manual audit review.

## Bonuses (if core is done)

- **Date shifting**: deterministic per-patient offset derived from pseudonym, applied to birth
  date and all event dates across all four files; intervals and research answer unchanged.
- **Own feature**: self-auditing ingest/query quality report endpoint (per-rule counts and
  refusal summary) exposed via API; alternative: config-driven rule registry.

## Architecture — organized by the 4 challenge pillars

Package layout follows the "What to build" list: **1 Ingestion, 2 Normalization,
3 Privacy, 4 Query API**, plus thin shared infrastructure.

```
api/app/
  config.py                 MCDP_* env settings (incl. MCDP_DB_PATH)
  main.py                   FastAPI assembly, lifespan opens DuckDB read-only, health

  core/                     shared infrastructure only, no business rules
    db.py                   DuckDB connection helpers (read-only API, write conn + lock,
                            transaction, schema loader)
    errors.py               AppError types incl. ValidationError, PrivacyRefusalError
    logging.py              safe structured logger with identifier redaction
    rest.py                 HTTP response helpers
    timeutil.py             UTC clock + ISO date helpers

  ingestion/                PILLAR 1 — load 4 CSVs, record rejects
    cli.py                  pipeline entrypoint (--data, --db-path, --reset)
    reader.py               CSV streaming with row numbers + header check
    pipeline.py             orchestration: read → normalize → privacy → load
    repo.py                 DuckDB writes: normalized tables + ingest_issues
    report.py               per-rule counts summary (print + /ingest/report)

  normalization/            PILLAR 2 — deterministic pure rules, one home per rule
    registry.py             rule codes, names, descriptions, apply order
    dates.py                date-only + ISO-8601 → UTC calendar date
    drugs.py                generic drug name cleanup + metformin token match
    units.py                canonical unit per LOINC; HbA1c '%' check
    blanks.py               required vs optional field policy
    duplicates.py           exact-duplicate row detection
    patient_ref.py          unknown patient reference check

  privacy/                  PILLAR 3 — make data safe to store and query
    pseudonym.py            stable HMAC-SHA256 fake IDs (patient, encounter)
    phi.py                  drop list / stored-column allowlist; no raw PHI persists
    row_hash.py             hashed row_ref for ingest_issues (never raw values)
    k_anonymity.py          min group size policy + refusal decision
    audit.py                query_audit writer (write lock, no raw params)

  query_api/                PILLAR 4 — aggregate HTTP API
    router.py               FastAPI routes: aggregate, research, ingest report
    models.py               request/response schemas
    aggregate.py            whitelisted group-by/filter validation + query build
    research.py             metformin/HbA1c cohort query
    repo.py                 DuckDB aggregate SQL

db/schema/
  001_ingest_and_query_audit.sql   DuckDB dialect (ingest_issues, query_audit)
  002_clinical.sql                 DuckDB dialect (patients, conditions, medications, observations)

scripts/
  pipeline.sh               one command: schema + ingest, no Docker DB
  api.sh                    start single-process API
  demo.sh                   pipeline + research query + bad-input demo
  quality.sh                existing gate (pytest, pylint, radon, vulture, import-linter)

api/tests/
  ingestion/                reader, pipeline, idempotent reset, issue ledger
  normalization/            date, drug, unit, blank, duplicate, unknown patient rules
  privacy/                  pseudonym stability, PHI scan, refusal threshold, audit
  query_api/                aggregate + research routes, singling query refusal
  fixtures/                 tiny synthetic CSVs incl. bad rows

docs/                       Obsidian vault (this file, DESIGN, AI_LOG, CODE_QUALITY, REUSE_MAP)
```

### Dependency rules (replaces old `routes -> gateway -> hot_database -> core`)

- Pillars are top-level packages; no `services/` sub-packages.
- `core` imports nothing from pillars (stdlib + duckdb only).
- `normalization` and `privacy` are leaf pillars: may import `core`; must not import
  `ingestion`, `query_api`, or each other.
- `ingestion` may import `normalization`, `privacy`, `core`.
- `query_api` may import `privacy`, `core`; must not import `ingestion` or `normalization`.
  (Query-time privacy checks come from `privacy.k_anonymity` / `privacy.audit`.)
- `main.py` imports `query_api.router` only.
- Import-linter contract updated to a forbidden-dependency contract enforcing these rules.

### How pillars map to requirements

| Pillar | Requirements |
|---|---|
| 1 Ingestion | R1–R3, R7–R8, R13, R16 |
| 2 Normalization | R4–R8 |
| 3 Privacy | R2, R9, R10–R12, R14 (query-inference note in R15) |
| 4 Query API | R10–R12, R14 |
| Bonuses | date shifting in `privacy`/`ingestion`; quality report in `query_api` |

## Data model (DuckDB)

```
patients(patient_pseudo PK, birth_date DATE, death_date DATE, gender, race, ethnicity)

conditions(condition_id PK, patient_pseudo FK, encounter_pseudo, start_date DATE,
           stop_date DATE, code, description)

medications(medication_id PK, patient_pseudo FK, encounter_pseudo, start_date DATE,
            stop_date DATE, rxnorm_code, drug_name)

observations(observation_id PK, patient_pseudo FK, encounter_pseudo, obs_date DATE,
             loinc_code, description, value_num DOUBLE, value_text, unit)

ingest_issues(id PK, at TIMESTAMP, source_file, row_number, rule, reason, action, row_ref)

query_audit(id PK, at TIMESTAMP, action, result, cause, details JSON)
```

- Exact-duplicate protection: unique natural keys per table (e.g. patient + code + date +
  encounter + value) or post-load dedupe before insert; document the key.
- FK patient_pseudo → patients(patient_pseudo) enforces known-patient rule.
- No raw/PHI columns, no pseudonym map table.
- DuckDB ids via sequences (no `bigserial`); `JSON` type for `query_audit.details`.

## API sketch

- `GET /health`
- `GET /api/v1/ingest/report` — counts per rule, totals, last ingest metadata.
- `POST /api/v1/queries/aggregate` — whitelisted group-by/filter request → rows with counts;
  refuse if any count `< 10`.
- `GET /api/v1/queries/metformin-hba1c` — research answer `{"count": N}` or refusal body
  `{"error": "privacy_refusal", "reason": "count below minimum group size"}` (no count).
- All query decisions written to `query_audit`.

## Acceptance checks

- Pipeline on `data/coherent-clinical-data-csv` succeeds in one command; no Docker DB needed.
- Naive preview answer was 66 patients for the provided folder; final pipeline reproduces
  or documents any difference via rules.
- Refusal path returns no count and writes audit row.
- DB file contains no raw identifiers (scan test).
- `./scripts/quality.sh` passes.
- Red team: break pipeline with bad CSVs and singling query.
