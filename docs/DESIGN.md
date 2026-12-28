---
title: Design note
aliases:
  - DESIGN
  - Design note
tags:
  - project/mcdp
  - design
date: 2026-12-27
related:
  - "[[Home]]"
  - "[[PRODUCT_REQUIREMENTS]]"
  - "[[PLAN]]"
  - "[[CODE_QUALITY]]"
  - "[[AI_LOG]]"
---

# Design note — Mini Clinical Data Platform

## Goal and locked research rule

Turn four raw synthetic CSVs (`patients`, `conditions`, `medications`, `observations`) into one
clean, pseudonymized DuckDB file and answer:

> Number of patients aged 18+ at first metformin, with type 2 diabetes, who had at least one
> HbA1c > 5.7% strictly after their first metformin date.

```sql
first_metformin = MIN(start_date) per patient over is_metformin rows
age >= 18        = patients.birth_date <= first_metformin - INTERVAL 18 YEAR
type 2 diabetes  = EXISTS condition code '44054006' (any date)
HbA1c            = EXISTS observation 4548-4, unit '%', finite value_num > 5.7,
                   obs_date > first_metformin (same day excluded)
answer           = COUNT(DISTINCT patient_pseudo)
```

On the provided folder: **66 patients**, matching the naive preview of 66. All differences
from naive row counts are accounted for by the rules below (unit rejections and duplicates).

## Architecture and dependency rules

Four domain pillars with thin shared infrastructure:

```text
main.py -> query_api/router.py -> query_api services -> privacy + core
        -> agent/router.py    -> Pydantic AI + agent SQL guard/runner -> privacy + core
ingestion/pipeline.py -> normalization + privacy + core -> DuckDB (temp DB + atomic swap)
privacy/*             -> core only (no normalization/ingestion/query_api/agent)
normalization/*       -> core only (pure rules, no I/O)
core/*                -> stdlib + duckdb only
```

Enforced by import-linter forbidden contracts (6 kept) and checked each phase with pytest,
pylint duplication, radon complexity, vulture and import-linter. Reports and gate history:
[[CODE_QUALITY]].

## Ingestion rules and why rows are rejected

Order per row: CSV shape → required blanks → dates → drug/unit/value rules → known patient →
PHI strip + pseudonymize → duplicate fingerprint → batch insert. Every rejected or removed
row is written to `ingest_issues` with file, 1-based data row number, rule, static reason
(field names only, never cell values), action, and a hashed `row_ref`.

| Rule | Action | Rule applied |
|---|---|---|
| `malformed_row` | rejected | CSV cell count differs from checked header |
| `missing_required` | rejected | Blank required field; optional blanks allowed (`STOP`, `DEATHDATE`, `REASONCODE`/`REASONDESCRIPTION`, patient demographics, observation `ENCOUNTER`, blank `UNITS` for non-required tests) |
| `invalid_date` | rejected | Date is blank when required, impossible (`2023-02-30`), naive timestamp, or non-ISO-8601 |
| `unit_mismatch` | rejected | Registered LOINC code has missing or noncanonical unit |
| `non_numeric_value` | rejected | Registered lab/HbA1c value is blank, nonnumeric, NaN or infinite |
| `unknown_patient` | rejected | Reference not among accepted patients in this ingest (FK is the DB guard) |
| `duplicate_row` | removed | Canonical normalized stored row already seen in that file |

- **Dates:** accept `YYYY-MM-DD` and timezone-aware ISO-8601 timestamps; convert to UTC and
  store the UTC calendar `DATE` (time dropped). Invalid non-blank optional dates are rejected,
  not silently nulled.
- **Drugs:** generic description is trimmed, lowercased and whitespace-collapsed; metformin is
  the standalone token `metformin`. RxNorm code is kept as trimmed text. The derived boolean
  `medications.is_metformin` is computed once at ingest so `query_api` does not reimplement
  tokenization (and does not import `normalization`).
- **Units:** `normalization/units.py` holds 112 numeric LOINC canonical units. HbA1c `4548-4`
  is always `%`. Five mixed-unit codes use the predominant clinical unit; noncanonical variants
  are rejected and visible in the report: `33914-3` → `mL/min/{1.73_m2}` (rejects `mL/min`),
  `6768-6`, `1742-6`, `1920-8` → `U/L` (rejects `[iU]/L`), `10834-0` → `g/L` (rejects
  `g/dL`). Text/categorical codes and non-LOINC codes (`QALY`, `DALY`, `QOLS`) are unregistered:
  units are allowed and values can be text or numeric (numeric values become `value_num`).
- **Duplicates and natural keys:** first occurrence kept, later identical stored rows removed
  and logged. Fingerprints are SHA-256 over canonical JSON of the pseudonymized normalized row
  (patients keyed by `patient_pseudo`). Natural keys:

| Table | Natural key |
|---|---|
| `patients` | `patient_pseudo` |
| `conditions` | `patient_pseudo`, `encounter_pseudo`, `code`, `start_date`, `stop_date`, `description` |
| `medications` | `patient_pseudo`, `encounter_pseudo`, `rxnorm_code`, `drug_name`, `is_metformin`, `start_date`, `stop_date` |
| `observations` | `patient_pseudo`, `encounter_pseudo`, `loinc_code`, `obs_date`, `value_num`, `value_text`, `unit`, `description` |

## Privacy by construction

- Drop at ingest: names, SSN, driver's licence, passport, address/city/state/county/ZIP,
  lat/lon, birthplace, prefix/suffix/maiden, marital, healthcare costs/coverage, payer ID, and
  non-persisted reason fields. `privacy/phi.py` is an allowlist, not a denylist; the loaded
  schema is scanned with `scan_for_phi` before any write.
- Pseudonyms: HMAC-SHA256 from `MCDP_HMAC_KEY`, domain-separated patient/encounter tokens with
  readable `PAT-`/`ENC-` prefixes. No pseudonym map table and no raw-ID memoization cache.
  Known-patient matching uses a transient in-memory set cleared at the end of the run.
- Rejection reasons are static or field-name-only; `row_ref` is `SHA-256(file, row_number)`.
  Logs use the redacting logger; API validation errors return a static body without echoing
  input values.
- API returns aggregate cells/counts only; never row-level data or identifiers.

## Data loaded on the provided folder

| File | Read | Accepted | Rejected | Removed |
|---|---:|---:|---:|---:|
| `patients.csv` | 3,539 | 3,539 | 0 | 0 |
| `conditions.csv` | 35,874 | 35,874 | 0 | 0 |
| `medications.csv` | 371,210 | 371,144 | 0 | 66 |
| `observations.csv` | 1,480,409 | 1,464,440 | 14,680 | 1,289 |
| **Total** | **1,891,032** | **1,874,997** | **14,680** | **1,355** |

- All 14,680 rejections are `unit_mismatch`: 14,640 eGFR `mL/min` + 30 `[iU]/L` + 10 `g/dL`.
- All 1,355 removals are exact duplicate rows: 66 medications + 1,289 observations.
- Other rule counts are 0 on this folder; the synthetic bad fixture exercises every rule
  (`malformed_row`, `missing_required`, `invalid_date`, `unit_mismatch`,
  `non_numeric_value`, `unknown_patient`, `duplicate_row`).
- `ingest_runs` stores last ingest metadata (filenames, totals, rule counts); `/ingest/report`
  exposes counts/per-rule issues and accepted table totals only.

## DuckDB execution model and limits

- One embedded file (`MCDP_DB_PATH`), one writer process. Pipeline builds a fresh temp DB
  beside the target under an exclusive `<db>.lock`, applies schema, loads in one transaction,
  creates indexes after bulk load, writes `ingest_runs`, checkpoints, removes stale WAL and
  atomically swaps the file. Failures roll back/remove temp and leave the previous DB intact.
  `--reset` is required to replace an existing DB; `scripts/pipeline.sh` supplies it for safe
  rebuild. `--shift-dates` is the opt-in date-shifting bonus.
- API: single uvicorn worker, holds the same process lock for its lifetime (a second API or a
  concurrent pipeline fails fast). Sync `duckdb` calls run in sync `def` routes/threadpool;
  each call owns a short-lived connection and closes it. DuckDB rejects mixing read-only and
  write connections in one process, so `core.db.DB_ACCESS_LOCK` (`RLock`) serializes read
  connection lifetimes and short audit-write connections. Single-host/volume lock only; no
  NFS/multi-host claims.
- Bulk insert uses DuckDB `Appender` with explicit column lists inside the transaction.
  Benchmark on the provided folder: ~41 s wall, ~489 MB peak RSS, 166 MB DB. Python CSV
  streaming is retained for row numbers and the issue ledger; the `read_csv` `all_varchar`
  temp-staging fallback is documented as a follow-up if a strict <30 s target is needed.
- No ORM, pandas/polars/pyarrow, DuckDB extensions, or extra services; Docker is API-only and
  needs write access to `data/` for the lock and `query_audit` WAL (set `MCDP_UID`/`MCDP_GID`
  or `chown`).

## Query API, k-anonymity and query-inference handling

- `POST /api/v1/queries/aggregate`: static whitelist of three dimensions (`diagnosis`, `drug`,
  `lab`) and per-dimension filters (`code`/`rxnorm_code`/`loinc_code`, dates, drug
  `metformin_only`, lab `unit`/`min_value`/`max_value`). All identifiers come from static
  mappings; all filter values are bound `?` parameters. Response rows are
  `{key, label, patient_count}` with `COUNT(DISTINCT patient_pseudo)`.
- `GET /api/v1/queries/metformin-hba1c`: returns `{"count": N}` or HTTP 403
  `{"error":"privacy_refusal","reason":"count below minimum group size"}`.
- `GET /api/v1/ingest/report`: last ingest metadata, accepted table counts, issues per rule.
- `GET /api/v1/quality/report` (bonus): ingest rule counts + query audit totals, refusal counts
  by cause and counts per action — counts only.
- Rate-limited requests: aggregate/research over `MCDP_RATE_LIMIT_PER_MINUTE` return HTTP 429
  and are audited as `denied` with cause `rate_limited`.
- **Enforced now:** global minimum cell (`MCDP_MIN_GROUP_SIZE`, default 10); any cell below
  threshold refuses the whole query (no partial rows/counts); count 10 allowed, 9 and 0 refused
  for research; empty aggregate result allowed; whitelist validation denials audited; every
  aggregate/research decision writes `query_audit` before returning (fail-closed); `details`
  carries only `endpoint`, `group_by`, `filter_keys`, `min_group_size` — no filter values,
  counts, raw identifiers or free text. Phase 7 adds a per-client sliding-window query budget
  (`MCDP_RATE_LIMIT_PER_MINUTE`, default 60) for aggregate and research routes: over-budget
  requests get HTTP 429 `{"error":"rate_limited","reason":"client query rate limit exceeded"}`
  and a fail-closed audit row (`result=denied`, `cause=rate_limited`) with no client address
  stored. The limiter keys clients by a short SHA-256 hash held only in process memory (single
  API worker, reset on restart).
- **Residual risk (documented, not coded):** per-query minimum cells (and a per-client rate
  budget) reduce but do not eliminate differencing/complementary queries (two allowed
  overlapping queries can subtract to a small group), adaptive probing across clients/restarts,
  or inference from presence/absence. Written mitigations for a production deployment:
  global minimum applied uniformly; immutable audit trail for manual review; per-client
  rate limit/budget (now coded, in-memory); reject overly narrow selectors before execution;
  suppress complementary small cells across query history; consider bounded rounding/noise;
  periodic manual audit review. Complementary-query suppression, pre-execution narrow-selector
  rejection, rounding and noise are **not implemented** in this demo.

## Clinical data agent (Pydantic AI)

- **Query skill, structured builder and recipes:** `agent/query_skill/skill.py` holds the table
  catalog, SQL rules and verified example queries, exposed via `get_query_skill(topic)`.
  `structured.py` implements the default `query_aggregate(spec)` tool: a Pydantic
  `QueryAggregateSpec` selects a base table, metric (`patient_count`, `row_count`, `avg`,
  `sum`), whitelisted dimensions, ANDed typed filters, optional year/quarter/month date bucket
  and row limit. The model never supplies SQL for this path. `recipes.py` compiles deterministic
  SQL for `patient_counts`, `condition_cohort`, `medication_cohort`, `lab_cohort` and
  `first_metformin_hba1c`. Structured and recipe SQL both pass through the same guard,
  k-anonymity check and audit; filter values are type-checked and quoted. Unknown fields,
  operators, dimensions or parameters return safe tool errors. Raw SQL remains a guarded
  fallback for OR logic, custom joins and anti-joins. Optional WrenAI (Cloud `generate_sql`)
  is a SQL-proposal sidecar only: `agent/wrenai.py` sends projectId/question/returnSqlDialect,
  receives proposed DuckDB SQL, and passes it through the same guard/runner/audit. WrenAI has no
  DB credentials in this app, receives no rows/results/history, and never executes SQL; its
  output is treated as untrusted model text. Disabled when `MCDP_WRENAI_URL` is empty.
- **Scope:** one agent role, answering questions from the pseudonymized database. Model is chosen
  in `.env` via `MCDP_AGENT_MODEL` (`openai:`, `anthropic:`, `google:`/`google-gla:`, `deepseek:`);
  provider keys stay in the SDK-standard environment variables and are never stored in
  `Settings`, logs or responses. Empty model disables the agent without stopping the API.
  `MCDP_AGENT_RATE_LIMIT_PER_MINUTE` (default 10) is a separate per-client in-memory budget.
- **Model output is untrusted input:** the model proposes SQL; `agent/sql_guard.py` parses exactly
  one statement with sqlglot and accepts only aggregate `SELECT`s over `patients`, `conditions`,
  `medications`, `observations` (plus non-recursive CTEs/derived SELECTs). It requires an explicit
  alias per output and a top-level `COUNT(DISTINCT patients.patient_pseudo) AS patient_count`
  computed by DuckDB. All non-aggregate outputs must match `GROUP BY`; either zero output rows or
  every returned row is k-checked. Allowed aggregates are `COUNT`, `SUM`, `AVG`; numeric-only
  arguments for `SUM`/`AVG`. `MIN`/`MAX`/quantiles, windows, file/network functions, table
  functions, system/audit tables, DDL/DML, unions, predicate/scalar subqueries, `OFFSET`,
  schema-qualified tables, conditional aggregates (`CASE`/`IF`/`FILTER`), internal CTE
  aggregates, raw pseudonym output and raw date output/grouping are rejected. Pseudonyms may
  appear only inside intermediate CTE cohort projections and join-equality keys; raw dates are
  usable in filters and allowed as coarse buckets (year/quarter/month at most).
  `HAVING` may not use the patient count or output aliases.
- **Execution:** `agent/sql_runner.py` opens a short-lived read-only connection with external
  access and extension loading disabled, under `DB_ACCESS_LOCK`, with row/time/size caps. The
  query's `patient_count` column is checked row by row; one tiny row rejects the whole result
  with no count/rows/threshold. Audit is fail-closed before rows return. `query_audit` uses
  actions `agent_ask` and `agent_sql_query` with only `endpoint`/`min_group_size`; no question,
  history, SQL, result rows, client address or key is persisted or logged. The model provider
  does receive the question, bounded browser-supplied history (last four Q/A pairs, size-capped,
  no server session) and allowed aggregate rows.
- **Evidence:** the API response includes server-captured SQL attempts, status and allowed result
  tables; refused attempts carry a reason code only. The UI renders model text, SQL and DB labels
  through DOM text nodes (no `innerHTML` for model data).
- **Residual risk:** R10 originally said "no free SQL". This feature intentionally relaxes that
  with the parser-enforced aggregate gate. k-anonymity still does not prevent differencing across
  multiple allowed agent queries, and summary statistics (`SUM`/`AVG`) on a k-sized group can
  reveal attribute information. Prompt injection through DB labels or history cannot escape the
  guard's capabilities but can mislead the model's prose; evidence tables let the user verify the
  actual rows. Production hardening would add per-session query budgets and complementary-query
  suppression.

## Bonuses

- **Date shifting (optional `--shift-dates`):** deterministic per-patient offset in
  `[-1825, +1825]` days from `SHA-256("shift:" + patient_pseudo)`, applied via
  `normalization.dates.shift_date` to birth/death, condition/medication start/stop and
  observation dates for every row of that patient. Intervals and the research answer are
  invariant; tested by comparing unshifted vs shifted DBs. Default is off.
- **Self-auditing quality report:** `GET /api/v1/quality/report` as above.

## Acceptance evidence

- `./scripts/demo.sh` passed end-to-end: full pipeline report, API research answer `66`,
  synthetic bad-input report with every rule, small-fixture privacy refusal (HTTP 403).
- Full-dataset privacy scan: sampled 529 raw identifiers/PHI/encounter/payer values from source
  CSVs; 0 matches across all 7 DuckDB tables (1.8M+ rows), all API responses, schema column
  scan, and demo logs.
- `./scripts/quality.sh` passed at final Phase 7 gate; see [[CODE_QUALITY]] for versions and
  per-phase history. Docker Compose config validated; image built and smoke-tested
  (`/health` 200, small-fixture research refusal 403 with `query_audit` write).
- GitHub Actions workflow `.github/workflows/quality.yml` added for CI quality gate + synthetic
  ingestion smoke tests (Python 3.12).
- 289 tests cover ingestion, normalization, privacy, query semantics, refusal/audit,
  rate limiting, concurrency/locks, API safety, date shifting, and red-team
  malformed/injection inputs.
