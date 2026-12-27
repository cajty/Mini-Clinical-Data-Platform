---
title: Implementation plan
aliases:
  - PLAN
  - IMPLEMENTATION_PLAN
tags:
  - project/mcdp
  - plan
  - architecture
date: 2026-12-27
related:
  - "[[Home]]"
  - "[[PRODUCT_REQUIREMENTS]]"
  - "[[CODE_QUALITY]]"
  - "[[AI_LOG]]"
  - "[[REUSE_MAP]]"
---

# Implementation plan — Mini Clinical Data Platform

Source of truth: [[PRODUCT_REQUIREMENTS|Product requirements]] (updated 2026-12-27).
Status: ready to execute, phase by phase.

## 1. Delivery rules

- **Domain phases.** Work follows the four challenge pillars — Ingestion, Normalization,
  Privacy, Query API — plus a foundation phase and a hardening/demo phase.
- **One home per rule.** A clinical rule lives in exactly one module. `query_api` never
  reimplements `normalization` logic; it consumes normalized/derived columns.
- **Privacy by construction.** Raw identifiers and PHI never reach persistent tables, logs,
  `ingest_issues`, `query_audit`, or API output. They may exist only in transient memory
  during ingestion.
- **Quality is a phase deliverable.** Every phase ends with the full quality gate:
  pytest, pylint (duplication), radon (complexity), vulture (dead code), import-linter
  (dependency direction). Gate evidence is recorded in `docs/CODE_QUALITY.md`.
- **No dead placeholders.** Empty `pass` stubs from the scaffold are deleted or replaced by
  real, wired code in the phase that owns them.
- **Reusable by argument.** Data folder, DB path, HMAC key, and minimum group size come from
  CLI arguments or `MCDP_*` environment variables. No patient ID, answer, or dataset path is
  hardcoded.
- **Correctness before features.** Core requirements R1–R16 pass first. Bonuses only start
  after the final gate is green.

## 2. Starting point — scaffold vs target

| Area | Current scaffold | Target | Phase |
|---|---|---|---|
| Dependency | `psycopg[binary]`, `psycopg-pool` | `duckdb==2.0.1` only | 1 |
| Config | `db_host/port/name/user/password`, `db_dsn` | `MCDP_DB_PATH`, `MCDP_HMAC_KEY`, `MCDP_MIN_GROUP_SIZE`, `MCDP_PUBLIC_PORT` | 1 |
| DB helpers | async psycopg pool | sync DuckDB helpers: RO connection, write transaction, process lock, schema loader | 1 |
| Schema | `db/migrations/001_*.sql` (Postgres: `bigserial`, `jsonb`, `timestamptz`) | `db/schema/001_*.sql`, `002_*.sql` (DuckDB: sequences, `JSON`, `TIMESTAMP`) | 1 |
| App shell | `main.py -> routes.health -> services.gateway.health` | `main.py` + `query_api.router`; legacy `routes/`, `services/` deleted | 1 / 5 |
| Pillar packages | Mostly `pass` stubs; only `privacy/pseudonym.py` implemented | Four real pillars with tests | 2–5 |
| Import contract | `routes -> gateway -> hot_database -> core` layers | Forbidden-dependency contracts for the four pillars | 1 |
| Runtime | Postgres service in `docker-compose.yml` | API-only container with `data/` volume; local pipeline | 4 / 6 |
| Scripts | `setup-dev.sh`, `quality.sh`, skel helpers | `pipeline.sh`, `api.sh`, `demo.sh`, updated `quality.sh` | 4 / 6 |
| Tests | Old Postgres config/health tests | Tests per pillar + fixtures + privacy scans + red-team cases | 1–6 |

## 3. Quality gate — run at the end of every phase

Command: `./scripts/quality.sh`. The script runs all five checks and fails on any failure.

| Tool | Command | Pass condition | Typical fix |
|---|---|---|---|
| pytest | `pytest -q api/tests` | All tests pass; new modules/rules have tests | Add focused tests; keep fixtures synthetic |
| pylint — duplication | `pylint api/app` (`.pylintrc`: `duplicate-code` only, min 4 similar lines) | 0 `R0801`; score 10.00/10 | Extract shared logic into the lowest allowed layer; use table-driven loops |
| radon — complexity | `radon cc api/app -s -a` + threshold check in `quality.sh` | No block above 10 (zero C–F); target 0 B; average grade A | Split validation/orchestration into small functions |
| vulture — dead code | `vulture api/app --min-confidence 80` | 0 hits | Remove unused imports/variables/branches; minimal documented allowlist only for framework-called handlers |
| import-linter | `PYTHONPATH=api lint-imports --no-logo` | All contracts kept | Move shared code to `core`; respect pillar direction |

Notes:

- **Radon exit code.** `radon cc` reports but does not fail the gate by itself. Add a small
  JSON-mode check in `quality.sh` (`radon cc api/app -j`) that fails if any block has
  complexity > 10; keep the human `-s -a` output for `CODE_QUALITY.md`.
- **Vulture depth.** Keep the project gate at `--min-confidence 80`, and also review
  `vulture api/app --min-confidence 60` each phase: unused functions/classes can sit below
  the 80% threshold. Remove real dead code; triage phase-leaf exports that are only called by
  tests until the wiring phase; document any FastAPI decorator false positive narrowly.
- **Duplication scope.** pylint scans `api/app` only. Tests are not an excuse to duplicate
  production logic; extract helpers or use table-driven cases.
- **No blanket suppressions.** No `# pylint: disable`, vulture ignore file, or import-linter
  exclusion without a one-line reason documented in `CODE_QUALITY.md`.
- **Evidence.** After each phase, append a row to the gate log in `docs/CODE_QUALITY.md`:
  date, phase, test count, pylint score/R0801, radon max/average/grade counts, vulture hits
  and triage, import-linter contracts kept/broken.

### 3.1 Import-linter target contract

Replace the old `layers` contract with `forbidden` contracts rooted at `app`:

| Contract | Source | Forbidden imports |
|---|---|---|
| Core isolation | `app.core` | `app.normalization`, `app.privacy`, `app.ingestion`, `app.query_api` |
| Normalization leaf | `app.normalization` | `app.privacy`, `app.ingestion`, `app.query_api` |
| Privacy leaf | `app.privacy` | `app.normalization`, `app.ingestion`, `app.query_api` |
| Ingestion boundary | `app.ingestion` | `app.query_api` |
| Query API boundary | `app.query_api` | `app.ingestion`, `app.normalization` |
| App shell | `app.main` | `app.core`, `app.normalization`, `app.privacy`, `app.ingestion` |

`app.main` may import `app.config` and `app.query_api.router` only (plus FastAPI/stdlib).
`app.core` may use stdlib and `duckdb` only. `app.config` is top-level shared settings, not a
pillar, and may be imported by `app.main` and `app.ingestion.cli`.

## 4. Domain decisions locked before coding

### 4.1 Source files, required fields, dropped columns

Header check: missing required source column fails the whole run before any DB write.
Extra columns are ignored; they never enter the DB.

| File | Required (blank → reject) | Optional (blank → NULL / allowed) | Always dropped before persistence |
|---|---|---|---|
| `patients.csv` | `Id`, `BIRTHDATE` | `DEATHDATE`, `GENDER`, `RACE`, `ETHNICITY` | `SSN`, `DRIVERS`, `PASSPORT`, `PREFIX`, `FIRST`, `LAST`, `SUFFIX`, `MAIDEN`, `MARITAL`, `BIRTHPLACE`, `ADDRESS`, `CITY`, `STATE`, `COUNTY`, `ZIP`, `LAT`, `LON`, `HEALTHCARE_EXPENSES`, `HEALTHCARE_COVERAGE` |
| `conditions.csv` | `START`, `PATIENT`, `ENCOUNTER`, `CODE`, `DESCRIPTION` | `STOP` | — |
| `medications.csv` | `START`, `PATIENT`, `ENCOUNTER`, `CODE`, `DESCRIPTION` | `STOP`, `REASONCODE`, `REASONDESCRIPTION` | `PAYER`, `BASE_COST`, `PAYER_COVERAGE`, `DISPENSES`, `TOTALCOST` |
| `observations.csv` | `DATE`, `PATIENT`, `CODE`, `DESCRIPTION`, `VALUE` | `ENCOUNTER`; `UNITS` only when the LOINC has a canonical unit (blank allowed for non-required/text tests) | `TYPE` |

- Store blank optional values as SQL `NULL`, not empty strings.
- `row_number` in `ingest_issues` is the **1-based data-record number** (first data row = 1,
  header not counted). Row numbers are tested explicitly.
- Accepted rows: only rejected and removed rows create `ingest_issues` entries; normalizations
  are not logged per row (avoids a ~1.9M-row ledger).

### 4.2 Dates

- Accept date-only `YYYY-MM-DD` and timezone-aware ISO-8601 timestamps (`Z` or numeric offset).
  Convert timestamps to UTC and store only the UTC calendar `DATE`; time is dropped.
- Reject blank required dates, impossible dates (`2023-02-30`), non-ISO text, and naive
  timestamps. A non-blank invalid optional date (`STOP`, `DEATHDATE`) is also rejected rather
  than silently nulled.
- Age comparison uses the locked rule `birth_date <= first_metformin_date - 18 years`.
- Query API date filters accept date-only `YYYY-MM-DD`; primitive ISO date parsing shared with
  normalization lives in `core.timeutil` to keep one implementation.

### 4.3 Drugs and derived metformin flag

- Normalize every generic drug description: trim, lowercase, collapse all whitespace runs to
  one space.
- Metformin is detected by the standalone token `metformin` (regex token boundaries), e.g.
  `Metformin HCl 500 MG` and `metformin ER` match; `metforminx` does not.
- Keep RxNorm code (trimmed text). Store all normalized medications. Add a derived stored
  boolean `medications.is_metformin` computed once at ingest with `normalization.drugs`.
  `query_api` filters on this column instead of reimplementing token matching (which would
  duplicate a rule and violate the dependency contract). The PRD data model is extended by
  this one column; document it in `DESIGN.md`.

### 4.4 Lab units and values

- `normalization.units` owns a canonical unit registry keyed by LOINC code. For every
  registered code, a non-blank unit must exactly match the canonical unit; missing or wrong
  unit is rejected (`unit_mismatch`), and registered lab values must be finite numeric
  (`non_numeric_value` for blank/non-numeric/`NaN`/`Inf`).
- `4548-4` (HbA1c) is always registered with unit `%`; wrong/missing unit or non-numeric
  value rejects the row with the specific rule.
- Unknown LOINC codes (for example non-lab scores like `QALY`, `DALY`, `QOLS`) are allowed;
  numeric values become `value_num`, text values become `value_text`, blank unit is allowed.
- Mixed-unit codes found in the provided folder (for example `33914-3` reporting both
  `mL/min/{1.73_m2}` and `mL/min`, and small `[iU]/L` / `g/dL` variants) use the canonical
  unit from the registry; noncanonical variants are rejected and their counts documented in
  the ingest report and `DESIGN.md`.
- Store `value_num DOUBLE` for finite numeric values and `value_text VARCHAR` for text
  observations; never coerce invalid text into zero.

### 4.5 Duplicates, natural keys, unknown patients

- Exact duplicates are removed per source file: first occurrence is kept; each later
  occurrence is recorded in `ingest_issues` with rule `duplicate_row`, action `removed`.
- Fingerprint input is the canonical normalized row **after** PHI stripping and
  pseudonymization, so rows differing only in dropped PHI still collide, and raw identifiers
  never enter the hash input. `row_ref` for issue rows is a non-reversible hash of
  `(source_file, row_number)`.
- Documented natural keys:

| Table | Natural key (used for pre-insert dedupe) |
|---|---|
| `patients` | `patient_pseudo` |
| `conditions` | `patient_pseudo`, `encounter_pseudo`, `code`, `start_date`, `stop_date`, `description` |
| `medications` | `patient_pseudo`, `encounter_pseudo`, `rxnorm_code`, `drug_name`, `is_metformin`, `start_date`, `stop_date` |
| `observations` | `patient_pseudo`, `encounter_pseudo`, `loinc_code`, `obs_date`, `value_num`, `value_text`, `unit`, `description` |

- Known patient set: accepted patient rows are kept in an in-memory set of raw patient IDs
  while the pipeline runs, used only to reject unknown references in the other three files,
  then discarded. No pseudonym map table and no persistent raw ID. Events referencing an
  unknown or rejected patient are rejected with `unknown_patient`.
- FK `patient_pseudo -> patients(patient_pseudo)` is the DB-level guard.

### 4.6 Rule codes and per-row order

Canonical `normalization.registry.rule_codes()`:

| Rule | Action | Meaning |
|---|---|---|
| `malformed_row` | rejected | Row has missing/extra cells relative to the checked header |
| `missing_required` | rejected | Required field is blank; reason names the field, never its value |
| `invalid_date` | rejected | Required/optional date blank (required) or unparseable/impossible |
| `unit_mismatch` | rejected | Registered LOINC missing or wrong unit |
| `non_numeric_value` | rejected | Registered lab value or HbA1c not a finite number |
| `unknown_patient` | rejected | Patient reference is not an accepted patient in this ingest |
| `duplicate_row` | removed | Canonical stored row already seen in this file |

Per-row order: header/form check → required blanks → dates → drug/unit/value rules →
known-patient check → PHI strip + pseudonymize → duplicate fingerprint → batch insert.
Issues carry only rule, static reason text, action, file, row number, and hashed `row_ref`.

### 4.7 Database and concurrency design

- Schema files: `db/schema/001_ingest_and_query_audit.sql` and `002_clinical.sql`. DuckDB
  dialect: `CREATE SEQUENCE` for IDs, `DATE`, `DOUBLE`, `TIMESTAMP`, `JSON`, `CHECK`
  constraints, FK to patients. Create secondary indexes **after** bulk load.
- One small metadata table beyond the PRD minimum:
  `ingest_runs(id, ran_at, source_files JSON, totals JSON, rule_counts JSON)` stores only
  filenames and counters (no data paths, no raw values) so `/api/v1/ingest/report` can return
  last-ingest metadata.
- **Connection rules.** Sync only. `core.db` sets explicit `memory_limit` and `threads` per
  connection. API reads open a short-lived `READ_ONLY` connection per call and close it.
  Audit writes use an app-level thread lock plus a short write connection.
- **Process exclusion.** `core.db` provides an exclusive non-blocking file lock on
  `<db_path>.lock` (`fcntl.flock`, Linux target). The pipeline holds it for the whole run;
  the API holds it for process lifetime. A second pipeline, a second API worker, or a
  pipeline while the API is running fails fast with a clear safe message. This enforces one
  writer process and a single API process instead of relying on convention.
- **Atomic rebuild.** Under the lock, pipeline builds a fresh temp DuckDB file in the target
  directory, applies schema, ingests, creates indexes, writes `ingest_runs`, closes/checkpoints
  it, removes any stale target `.wal`, and atomically replaces the target (`os.replace`).
  On any failure, remove temp/WAL and leave the previous DB untouched. `--reset` is the
  explicit clean-rebuild flag; `pipeline.sh --data <dir>` defaults to safe rebuild.
- **Lifespan.** API lifespan verifies `MCDP_DB_PATH` exists and is readable via a short
  read-only connection, then closes it; requests own their connections. Never share a DuckDB
  connection across threads.
- **Mixed-mode check.** Phase 5 verifies read-only request connections plus the short audit
  write connection in one API process. If DuckDB rejects mixing modes in one process, serialize
  API DB access with a process-level lock (single worker) so read and write modes never
  overlap; document the result.
- **Operational rule.** Stop the API before running the pipeline; API single worker only, no
  auto-installed DuckDB extensions, offline core DuckDB only.

### 4.8 Query API contract and privacy

- `GET /health` → `{"status": "ok"}` (defined in `main.py`; no DB writes).
- `POST /api/v1/queries/aggregate` request:
  `{"group_by": "diagnosis"|"drug"|"lab", "filters": {...}}`; unknown keys rejected.
  - `diagnosis`: table `conditions`, group key `code`, label `description`, date `start_date`;
    filters `code`, `date_from`, `date_to`.
  - `drug`: table `medications`, group key/label `drug_name`, date `start_date`;
    filters `rxnorm_code`, `metformin_only` (boolean), `date_from`, `date_to`.
  - `lab`: table `observations`, group key `loinc_code`, label `description`, date `obs_date`;
    filters `loinc_code`, `unit`, `min_value`, `max_value`, `date_from`, `date_to`.
  - Only static whitelist SQL fragments are assembled; every filter value is a bound `?`
    parameter. No table/column/expression comes from the request.
  - Each row: `{"key": ..., "label": ..., "patient_count": COUNT(DISTINCT patient_pseudo)}`.
    Response: `{"group_by": ..., "rows": [...]}`; identical keys are never returned as
    individual records. Empty result → `{"group_by": ..., "rows": []}`.
- `GET /api/v1/queries/metformin-hba1c` → allowed `{"count": N}`; refused
  `{"error": "privacy_refusal", "reason": "count below minimum group size"}` (no count, HTTP 403).
- **k-anonymity:** default minimum group size 10 (`MCDP_MIN_GROUP_SIZE`). Any cell below the
  threshold refuses the whole query: no partial rows, no number. Count exactly 10 is allowed;
  9 and 0 are refused for the research count. Aggregate refuses if any group cell is too
  small; empty result has no cells.
- **Audit fail-closed:** every aggregate/research decision (allowed, privacy-refused, and
  whitelist validation refusal) writes a `query_audit` row before responding. If the audit
  insert fails, return an error and never return the result. `details JSON` contains only
  whitelisted metadata (`endpoint`, `group_by`, `filter_keys`, `min_group_size`) — no filter
  values, no counts, no raw identifiers or free text. Action names:
  `aggregate_query`, `metformin_hba1c_query`; results `allowed` / `denied`; causes
  `k_anonymity` / `validation`.
- **Research SQL (locked):** earliest `start_date` per patient among `is_metformin` rows;
  `patients.birth_date <= first_date - INTERVAL 18 YEAR`; exists `conditions.code = '44054006'`
  on any date; exists observation `loinc_code = '4548-4'`, `unit = '%'`, finite
  `value_num > 5.7`, `obs_date > first_date` strictly. Count = `COUNT(DISTINCT patient_pseudo)`.
  Unit/code conditions are repeated in SQL as defense in depth.
- `GET /api/v1/ingest/report` → `ingest_runs` last metadata + per-rule counts from
  `ingest_issues` + accepted totals; counts only, no row details.
- Rate limits, complementary-query suppression, rounding/noise, and manual review are written
  in `DESIGN.md` (R15); core code implements global minimum cell, audit trail, whitelist-only
  selectors, and refusal of small cells.

## 5. Phases

Each phase ends with the full quality gate from section 3 and a gate-log row in
`docs/CODE_QUALITY.md`. A phase is not done until its gate is green and its exit criteria are
met.

### Phase 0 — Baseline and quality guardrails

Goal: know where the scaffold stands and make the gate measure the target architecture.

Tasks:
1. Run `./scripts/setup-dev.sh`; run the existing quality tools and record the baseline
   failures in `docs/CODE_QUALITY.md` (old Postgres tests/config, empty pillar stubs, old
   import layers, vulture findings).
2. Add the phase gate-log section to `docs/CODE_QUALITY.md` (template stays intact).
3. Draft the new `.importlinter` contracts from section 3.1 and the radon threshold check in
   `scripts/quality.sh` (they turn green as Phase 1 lands).
4. Confirm the domain decisions in section 4 with no code changes outside quality config and
   docs.

Quality gate: baseline recorded; quality script/tool changes reviewed; no unexplained
suppressions.

Exit: baseline and target contracts agreed; Phase 1 can start.

### Phase 1 — Foundation: config, core, DuckDB schema, app shell

Domain role: shared substrate. No clinical business rules, no HTTP query logic.

Deliverables:
- `requirements.txt`: `fastapi==0.115.12`, `uvicorn==0.34.2`, `duckdb==2.0.1`; remove
  psycopg packages.
- `api/app/config.py`: frozen settings for `public_port`, `db_path` (`MCDP_DB_PATH`, default
  `data/mcdp.duckdb`), `hmac_key` (`repr=False`), `min_group_size`; validate positive values;
  no Postgres settings or DSN.
- `api/app/core/db.py`: explicit-connection-config RO helper, write transaction helper,
  exclusive process lock, schema loader, thread-safe audit-write helper boundary; missing DB
  file never auto-created by read-only helper.
- `api/app/core/errors.py`: keep `AppError`, `ValidationError`, `NotFoundError`,
  `ForbiddenError`, `PrivacyRefusalError`; add a 503-class error for unavailable/locked DB if
  needed; consistent JSON error builder.
- `api/app/core/logging.py`, `rest.py`, `timeutil.py`: keep safe logger and UTC helpers; add
  shared primitive ISO date parser for query filters; delete helpers that end up unused
  (`unix_now`, `age_seconds`, `not_implemented` if no caller) instead of leaving dead code.
- `db/schema/001_ingest_and_query_audit.sql` and `002_clinical.sql` in DuckDB dialect, plus
  `ingest_runs`; remove `db/migrations/` Postgres file. Tables match PRD data model plus
  `medications.is_metformin`; sequences and constraints; secondary indexes created by the
  pipeline after load, not in schema bulk path.
- `api/app/main.py`: app factory, settings in `app.state`, exception handler for `AppError`,
  `/health`, lifespan DB availability check + process lock acquisition.
- `api/app/query_api/router.py`: initially an empty `APIRouter()` imported by `main.py`
  (used, not dead); query routes arrive in Phase 5.
- Delete legacy `api/app/routes/`, `api/app/services/` and the empty scaffold stubs in pillars
  that are not implemented yet; keep package `__init__.py` files.
- Update `.env.example`: `MCDP_PUBLIC_PORT`, `MCDP_DB_PATH`, `MCDP_HMAC_KEY`,
  `MCDP_MIN_GROUP_SIZE`; no Postgres variables.
- Update `api/Dockerfile` / `docker-compose.yml` baseline: remove Postgres service, one API
  service, single worker explicit, `data/` volume and `MCDP_DB_PATH`; document pipeline runs
  on host before API (container permission check in Phase 6).

Tests (`api/tests/core/`, `api/tests/test_config.py`, `api/tests/test_routes.py`):
- Settings read exact `MCDP_*` env names, defaults, validation, secret hidden from `repr`.
- Temp DB schema creation creates all tables/sequences/FKs; duplicate PK and FK violations
  raise; RO connection rejects writes; write transaction rolls back on exception.
- Process lock: second holder fails; lock released on context exit.
- Missing DB path read-only helper raises clean error; no file created.
- `/health` returns 200; `AppError` handler returns expected status/JSON; no Postgres imports
  anywhere (`grep` check).

Quality gate:
- pytest: all new core/config/route tests pass.
- pylint: 0 `R0801`; no duplicate DB/error formatting helpers.
- radon: every core function ≤ 10, target ≤ 5; any B block split before exit.
- vulture: 0 at 80; 60 review clean except documented framework handlers; no `pass` stubs.
- import-linter: all six contracts kept; `core` has no pillar imports, `main` only config +
  `query_api.router`.

Exit: quality gate green; 6 tables + `ingest_runs` exist via DuckDB schema; app boots and
serves `/health` without Postgres/Docker DB.

### Phase 2 — Normalization pillar (pure clinical rules)

Domain role: deterministic, I/O-free clinical interpretation. No file/DB/HTTP access.

Deliverables (`api/app/normalization/`):
- `registry.py`: canonical rule-code tuple/constants (section 4.6), descriptions, apply order,
  `make_issue(source_file, row_number, rule, reason, action="rejected")`; reason text is
  static or names only the field, never a cell value; no `row_ref` raw data.
- `dates.py`: `parse_event_date` (date-only + aware ISO-8601 UTC conversion; rejects naive,
  impossible, non-ISO, blank); `age_on` / `is_at_least_age` using calendar-year boundary;
  `shift_date` for the later date-shifting bonus. Regular expressions/parsing kept small.
- `drugs.py`: `normalize_drug_name` (trim, lowercase, collapse whitespace); `is_metformin`
  (token boundary). No RxNorm logic here; code is kept by ingestion.
- `units.py`: canonical unit registry for LOINC codes observed in the domain; `canonical_unit`,
  `unit_accepted`, `parse_numeric` (finite only; rejects blank/non-numeric/NaN/Inf); HbA1c
  `4548-4` = `%` explicitly tested. Unknown LOINC returns `None` from canonical lookup so
  caller allows non-required/unknown tests.
- `blanks.py`: `is_blank`, `missing_required(row, required)`; required matrix is passed from
  ingestion (table-driven, one place).
- `duplicates.py`: canonical JSON-serialized `row_fingerprint` (sorted keys, SHA-256) over
  normalized stored row; `is_duplicate(seen, fp)` records and returns membership.
- `patient_ref.py`: `is_known_patient(patient_ref, known_patients)`.
- `__init__.py` exports nothing unnecessary; no unused scaffold helpers.

Tests (`api/tests/normalization/`):
- Dates: date-only, `Z`, offset crossing UTC day, naive timestamp rejected, `2023-02-30`,
  blank, text; age exactly 18, day before/after, leap-day birth; shift preserves intervals.
- Drugs: whitespace/case/tab collapse; metformin token in combination names; rejects
  `metforminx`/unrelated names; normalized name stability.
- Units: canonical lookup; HbA1c `%` accepted; missing unit, wrong unit (`mmol/mol`, `mg/dL`),
  nonnumeric, `NaN`, `Inf` rejected; unknown LOINC allowed; registered non-lab/text behaviors.
- Blanks: required matrix per file; optional blank returns no missing fields.
- Duplicates: identical canonical rows duplicate; changed value not duplicate; fingerprint
  contains no raw input.
- Patient ref: known/unknown; blank rejected upstream as required.
- Registry: stable rule-code order; issue dict has only allowed keys and no raw values.

Quality gate:
- pytest: every rule branch covered; no rule test uses real data.
- pylint: 0 `R0801`; date/drug/unit helpers stay single-home; no copy-pasted parsing blocks.
- radon: all rule functions ≤ 10, target ≤ 5; token/unit helpers grade A (no B).
- vulture: 0 at 80; 60 review triages leaf exports used only by tests now and lists them as
  pending ingestion wiring (must be empty by end of Phase 4). No dead helpers.
- import-linter: normalization imports only stdlib + `core.timeutil`; no privacy/ingestion/
  query_api imports; privacy package still has no normalization imports.

Exit: quality gate green; pure rules are independently tested and ready to wire.

### Phase 3 — Privacy pillar (pseudonyms, PHI stripping, k-anonymity, audit)

Domain role: make data safe to persist and query. Depends only on `core`.

Deliverables (`api/app/privacy/`):
- `pseudonym.py`: stable HMAC-SHA256 fake IDs from `MCDP_HMAC_KEY`; readable prefixes `PAT-`
  and `ENC-`; deterministic for same key+value; different keys differ; empty key refused;
  blank encounter handled by caller as `None`. Remove the scaffold's raw-value `lru_cache`
  (`_pseudonym_cached`) so raw identifiers are not retained in process memory; HMAC is cheap
  enough for streaming; benchmark during ingest. Remove unused `pseudonymize_fields` /
  `safe_log_form` unless a caller uses them.
- `phi.py`: per-source allowlists and drop list (section 4.1); `allowed_columns(file)`,
  `strip_phi(file, row, hmac_key)` maps raw `Id`/`PATIENT` to patient pseudo, `ENCOUNTER` to
  encounter pseudo, and returns only allowlisted fields (never raw IDs/PHI); `scan_for_phi`
  detects forbidden identifier column names against stored schema; list includes names,
  address fields, SSN, driver/passport, payer, birthplace, prefix/suffix/maiden, lat/lon, raw
  `patient_id`/`encounter_id`.
- `row_hash.py`: `row_reference(source_file, row_number)` deterministic non-reversible hash,
  no raw cell values; optional diagnostic only.
- `k_anonymity.py`: `is_count_allowed`, `enforce_min_group(counts, min_group_size)` raising
  `PrivacyRefusalError` if any cell is below threshold, `refusal_body(min_group_size)` returning
  the exact PRD refusal JSON (no count, no threshold number).
- `audit.py`: `record_query_audit(db_path, action, result, cause, details)` using core
  write-lock + short write connection; sanitizes/validates details to whitelisted metadata keys
  only; no raw request values, counts, or identifiers; surfaced failure so callers fail closed.

Tests (`api/tests/privacy/`):
- Pseudonym stability/prefix/length/key separation/empty key; no raw ID in output; blank
  encounter → None; collisions not assumed.
- PHI: every source file allowlist exact; stripped row contains no dropped columns or raw IDs;
  `scan_for_phi` catches forbidden schema names and passes stored schema; encoded/whitespace
  raw values not returned.
- Row hash deterministic, differs by file/row, no raw value.
- k-anonymity boundaries: 9 refused, 10 allowed, 0 refused for count; multi-cell with one
  small refuses all; refusal body has only `error` and `reason` and no number.
- Audit: row inserted with expected action/result/cause/details; concurrent writes from
  threads are serialized with no lost rows; details reject/omit raw params; write failure is
  propagated (fail-closed); only short write connection used.

Quality gate:
- pytest: privacy tests pass, including thread lock test.
- pylint: 0 `R0801`; no duplicated PHI list between `phi.py` and tests/app; centralize lists.
- radon: all privacy functions ≤ 10, target ≤ 5; no complex condition chains.
- vulture: 0 at 80; 60 review lists pending exports (`pseudonym`, `phi`, `row_hash`,
  `k_anonymity`, `audit`) with owning wiring phases; must be empty by Phase 5.
- import-linter: privacy imports only core; no normalization/ingestion/query_api; reverse
  isolates still hold.

Exit: quality gate green; privacy rules tested in isolation; pending list recorded in
`CODE_QUALITY.md`.

### Phase 4 — Ingestion pillar (reader, repo, pipeline, CLI, scripts)

Domain role: turn source CSVs into normalized, pseudonymized DuckDB rows and a rejection
ledger. Wires normalization + privacy.

Deliverables (`api/app/ingestion/`):
- `reader.py`: exact source filenames; `csv_path` with clear missing-file error;
  `check_columns` compares header before any DB work, naming missing columns safely (no row
  values); `iter_csv_rows` uses `csv.DictReader` with `newline=""` + `utf-8-sig`, yields
  1-based data-row number and string dict (missing cells become `""`), handles malformed rows
  as `malformed_row` issues rather than crashing the whole file where recoverable.
- `repo.py`: `load_schema` sorted schema files; batched inserts (`executemany`, e.g. 5,000-row
  batches) for patients/conditions/medications/observations; `record_issue(s)` batched;
  `record_ingest_run` (filenames/counts only); `create_indexes` after bulk load. No raw
  identifiers in SQL parameters after privacy mapping; one transaction per pipeline run.
- `pipeline.py`:
  - `prepare_database` / temp-DB setup under process lock; temp DB in target directory;
    schema application; `--reset` semantics per section 4.7; cleanup on exception.
  - `run_pipeline(data_dir, db_path, hmac_key, reset=...)`: validate all four files/headers
    first; process `patients.csv` → conditions → medications → observations; build accepted
    raw patient set in memory; per-row validate → normalize → strip/pseudonymize → dedupe →
    batch insert; reject/remove ledger rows; patients inserted before events; create indexes;
    write `ingest_runs`; commit/checkpoint/close; remove stale target WAL; atomic replace;
    return counts per rule + per-file totals for report. In-memory raw set discarded at end.
  - Never include raw cell values in exceptions/logs/issue reasons. Per-row validation
    failures are issues; structural/DB failures abort, roll back, preserve old target DB.
  - Performance: benchmark full folder; default Python `csv` streaming. If ingestion exceeds
    ~30s on the 1.9M-row folder, switch bulk load to DuckDB `read_csv` into a temp staging
    table (`all_varchar=true` explicit columns), run the same normalization rules, drop temp
    staging before commit; benchmark both and document the choice.
- `report.py`: counts by rule/file and accepted/rejected/removed totals; plain-text CLI
  report with rule names and counts only; no raw row samples.
- `cli.py`: argparse `--data <dir>` (required), `--db-path` (default `MCDP_DB_PATH`),
  `--reset`; HMAC key from `MCDP_HMAC_KEY` only (never a CLI arg); non-empty key validation;
  safe error messages; exit code 0 success / non-zero failure; `python -m app.ingestion.cli`.
- Scripts: `scripts/pipeline.sh` (`--data`, optional `--db-path`, loads `.env` if present
  without echoing secrets, sets `PYTHONPATH=api`, invokes CLI with default safe rebuild);
  `scripts/api.sh` (single uvicorn worker, `--no-access-log`, `MCDP_PUBLIC_PORT`, `.env`
  loading); update `scripts/quality.sh` path coverage. Docker/compose can be finalized in
  Phase 6.

Tests (`api/tests/ingestion/`, fixtures):
- `api/tests/fixtures/valid/`: tiny synthetic CSVs covering all four files, blanks in optional
  fields, both date formats, metformin token variants, HbA1c rows, unknown LOINC text row.
- `api/tests/fixtures/bad/`: wrong unit, missing unit, nonnumeric HbA1c, impossible date,
  unknown patient, blank required, duplicate row, naive timestamp, malformed row (plus valid
  rows so accepted data exists). No real data/IDs.
- Reader: missing file/column; row numbers exclude header; optional blanks; malformed rows.
- Pipeline: valid fixture loads all tables with pseudonyms, UTC dates, normalized drug names,
  `is_metformin`, canonical units, numeric/text split, FKs, indexes, `ingest_runs`.
- Bad fixture: every bad row appears once in `ingest_issues` with expected rule/action/file/
  row number; no raw values in issue columns; valid rows inserted; duplicates only one row
  kept; unknown patient rejected; rejected patient makes dependent events unknown.
- Idempotence/atomicity: run twice produces same logical data (no duplicate rows, clean
  ledger); induced mid-run failure leaves previous target DB unchanged and removes temp/WAL;
  concurrent pipeline/API lock test (or lock unit test from Phase 1 + CLI exit message).
- Reusability: second tiny dataset with different IDs and folder name works (R16); no
  hardcoded paths/patient IDs/answers.
- Privacy scan (pytest): query every DB table/column and assert synthetic raw IDs, names,
  addresses, SSN, payer sentinel values never appear; scan logs and `ingest_issues.reason`/
  `row_ref` for raw sentinels; schema column scan via `scan_for_phi`.
- CLI: missing `MCDP_HMAC_KEY` fails safely; report prints per-rule counts; exit codes.

Quality gate:
- pytest: all ingestion/integration/privacy-scan tests pass.
- pylint: 0 `R0801`; repeated per-file processing loops must not copy-paste validation blocks
  4+ lines — use shared helpers/tables within `ingestion`/`normalization`.
- radon: pipeline orchestration split into small functions per entity (`_ingest_patients`,
  `_ingest_conditions`, etc. or generic helper) so each ≤ 10 and target ≤ 5; no C–F.
- vulture: 0 at 80; 60 review resolves all normalization/privacy pending exports (now wired);
  remaining dead helpers removed.
- import-linter: ingestion imports only normalization, privacy, core; no query_api; core and
  leaves remain isolated.

Exit: quality gate green; `./scripts/pipeline.sh --data <fixture-dir>` works end-to-end;
full-folder benchmark attempted (timing/fallback decision noted); no pending vulture exports.

### Phase 5 — Query API pillar (aggregate, research, ingest report)

Domain role: privacy-safe aggregate answers over the pseudonymized DB. Depends on privacy
and core only.

Deliverables (`api/app/query_api/`):
- `repo.py`: short-lived read-only connections via `core.db`; `fetch_aggregate(db_path, sql,
  params)`, `fetch_count(db_path, sql, params=())`, `fetch_issue_summary(db_path)`,
  `fetch_last_ingest(db_path)`, optional query-audit refusal summary helper for bonus. Close
  connections in `finally`; no shared/global connection; return dict rows.
- `models.py`: Pydantic request/response models: `AggregateRequest` (`group_by: str`,
  `filters: dict[str, str|bool] = Field(default_factory=dict)`, extra keys forbidden),
  response/refusal models, report model. No patient-level fields.
- `aggregate.py`: static whitelist mapping per section 4.8; `validate_group_by`,
  `validate_filters` (per-dimension keys, code regex/length, date-only validation via core,
  finite numeric range, `date_from <= date_to`, `min_value <= max_value`); `build_aggregate_sql`
  returns static SQL + parameter list; identifiers never interpolated; `run_aggregate` opens
  RO read, checks counts, calls `privacy.k_anonymity.enforce_min_group`, writes audit
  (allowed/denied/validation) via `privacy.audit` fail-closed, returns rows or raises
  `PrivacyRefusalError`. No partial rows on any small cell.
- `research.py`: `build_research_sql()` implementing section 4.8 locked semantics exactly
  (CTE first metformin using `is_metformin`, age via `birth_date <= first_date - INTERVAL 18
  YEAR`, T2D code `44054006` any date, HbA1c `4548-4` unit `%` finite `> 5.7` strictly after
  first date, distinct patient count); `run_research(db_path, min_group_size)` fetches count,
  enforces k-anonymity (including 0), audits allowed/denied fail-closed, returns count or
  raises `PrivacyRefusalError` without exposing count.
- `router.py`: thin **sync (`def`)** routes (FastAPI threadpool; no async DuckDB calls):
  - `POST /api/v1/queries/aggregate`
  - `GET /api/v1/queries/metformin-hba1c`
  - `GET /api/v1/ingest/report`
  - catch `PrivacyRefusalError` → exact refusal JSON, HTTP 403; `ValidationError` → safe 422
    JSON; never return exception details containing raw input. No SQL/business logic in router.
- `main.py`: wire `query_api.router`; `/health`; lifespan read-only DB check + process lock;
  error handlers; single worker assumption enforced by lock. Update `scripts/api.sh`.
- Audit wiring: every aggregate/research decision writes `query_audit` even when denied;
  audit failure blocks response; details contain only whitelisted metadata (section 4.8).

Tests (`api/tests/query_api/`):
- Build fixture DBs by running the real pipeline on synthetic fixtures: one with ≥10 patients
  per allowed cell, one with a small cell (e.g., group of 2 or research count 9), one with 0
  research matches.
- Aggregate: valid dimensions/filters, injection-like code strings bound (no SQL injection),
  unknown keys/group_by/dimension-incompatible filters rejected, bad dates/numbers rejected,
  counts distinct, deterministic rows, empty result; any small cell refuses whole query with
  no rows/numbers.
- Research semantics: age boundary exactly 18 vs 17; first metformin earliest valid date;
  metformin token and RxNorm retained; T2D any date; HbA1c > 5.7 strict (5.7 excluded);
  same-day HbA1c excluded; later date included; multiple labs count once; missing T2D/med/lab
  excluded; wrong unit/value rows rejected at ingest and absent.
- Privacy: count 9 refused, 10 allowed, 0 refused for research; refusal body exactly PRD
  fields with no count/threshold; audit rows allowed/denied exist; validation denial audited;
  audit details contain no filter values, counts, or raw IDs; monkeypatched audit failure
  returns error and no data.
- Routes: `/health`, `/ingest/report`, aggregate, research; JSON contains no individual
  record fields or raw identifiers; route handlers are sync `def`; OpenAPI/schema has no
  patient identifier query parameters; 403 refusal body.
- DB access: RO connections reject writes; concurrent threads running read requests + audit
  writes pass and audit rows all present (or serialized fallback verified); missing DB gives
  clean 503/error not auto-create.
- Concurrency contract: second API process/lock holder fails; pipeline while API holds lock
  exits cleanly.

Quality gate:
- pytest: all query/API/privacy/CPU tests pass.
- pylint: 0 `R0801`; aggregate/research shared audit/refusal flow factored once (avoid
  copy-paste 4+ lines); no duplicated SQL constants.
- radon: SQL builders and validators are small (static maps + short functions), every block
  ≤ 10, target ≤ 5; `run_aggregate`/`run_research` no C–F.
- vulture: 0 at 80; 60 review clean — all privacy exports now used; framework-only route
  handlers triaged narrowly if vulture flags them (documented); no dead helpers.
- import-linter: query_api imports only privacy + core; no ingestion/normalization; all six
  contracts kept.

Exit: quality gate green; research endpoint returns `{"count": N}` or exact refusal; audit
rows for both paths; `/ingest/report` works; single-worker API script works.

### Phase 6 — Full-data acceptance, red team, demo, docs, bonuses

Tasks:
1. Full dataset run: `./scripts/pipeline.sh --data data/coherent-clinical-data-csv`.
   - Measure wall time and memory; if >~30s, implement/benchmark the DuckDB `read_csv`
     `all_varchar` temp-staging fallback from Phase 4 and document decision.
   - Inspect ingest report: counts per rule/file; verify all invalid rows (wrong units, bad
     dates, duplicates, unknown patients, blanks) are explained and totals reconcile
     (raw rows = accepted + rejected + removed).
   - Run research query (API or direct repo call): naive preview was 66 patients for the
     provided folder; reproduce 66 or document each rule difference in `DESIGN.md`.
   - Full-folder privacy scan: sample raw identifiers/names/addresses from source CSVs in
     memory and assert none appear in any DuckDB text column, issue reasons, logs, or API
     responses; verify DB schema against allowlist (never print raw values in logs).
2. Query-inference and red team:
   - Attempt singling/narrow filters, unknown group_by/filter keys, SQL injection strings,
     missing required fields, malformed headers, naive timestamps, duplicate rows, wrong/
     missing units, nonnumeric HbA1c, unknown patients, empty data folder, missing files.
   - Verify refusal path returns no count/rows, writes denied audit row, and `query_audit`
     stores no raw params; verify pipeline failure preserves old DB and temp cleanup.
   - Document residual risk (differencing/complementary queries) and written mitigations in
     `DESIGN.md` (R15): global minimum cell, audit trail, rate limit/budget per client,
     reject overly narrow selectors, suppress complementary small cells, rounding/noise,
     manual audit review. Do not claim rate limiting is implemented if only documented.
3. Scripts and container:
   - Finish `scripts/demo.sh`: load `.env` or safe defaults, run pipeline on provided/small
     fixture, show research answer, show bad-input pipeline rejections (bad fixture into temp
     DB), start API with trap cleanup, show privacy refusal (small fixture or narrow query),
     kill server; no hardcoded answers/paths; cleanup temp DB.
   - Verify `scripts/pipeline.sh`, `api.sh`, `demo.sh`, `quality.sh` executable; `api.sh`
     single worker; Dockerfile/compose API-only with data volume, env, healthcheck; test
     `docker compose config` and build/run if Docker available; note container UID write
     permission for `query_audit` and single-host lock limits.
4. Documentation:
   - `docs/DESIGN.md` one-page design note: rules, limits, query-inference handling, what was
     rejected and why, natural keys, natural-key dedupe, canonical unit decisions, derived
     `is_metformin`, `ingest_runs`, DuckDB concurrency/lock, research SQL, inference limits,
     bonus status.
   - `docs/CODE_QUALITY.md`: final report using the template; paste real latest metrics
     (pylint score/R0801, radon blocks/avg/distribution/remaining B, vulture hits/triage,
     import-linter contracts) and the per-phase gate log; no copied HK2026 numbers.
   - `docs/REUSE_MAP.md`: update actual reuse/changed/dropped list.
   - `docs/AI_LOG.md`: complete actual AI tool/prompt/help/verification entries for the
     build; `docs/Home.md`: link PLAN and DESIGN.
   - `README.md`: quick start, commands, endpoints, privacy/limits, no Postgres instructions;
     `.skel.json` updated to pillar layers/invariants if skel tool is used (not a quality gate).
5. Optional bonuses, only after core acceptance and final gate are green:
   - Date shifting: deterministic per-patient offset derived from pseudonym (bounded, fixed
     range), applied to birth date and all event dates across all four files; optional toggle;
     same patient/date shifts consistently; intervals and research answer unchanged; tests
     compare answer with shift off/on; run full quality gate again.
   - Self-auditing quality endpoint `/api/v1/quality/report`: per-rule ingest counts + query
     audit refusal summary (counts by action/result/cause, no raw params); tests + quality
     gate; document as own feature.
6. Final quality gate and requirement checklist (section 6).

### Phase 7 — Post-plan hardening: client rate limit + CI (added after Phase 6)

Goal: start converting documented production mitigations into code without changing the
core research answer or privacy guarantees.

Tasks:
1. **Per-client query rate limit.** Add `MCDP_RATE_LIMIT_PER_MINUTE` (default 60) to settings,
   `.env.example` and `privacy/rate_limit.py` (thread-safe sliding window, ephemeral hashed
   client key, no raw address stored/logged). Apply to aggregate and research routes;
   over-budget requests get HTTP 429 `{"error":"rate_limited","reason":"client query rate limit
   exceeded"}` and a fail-closed `query_audit` row (`result=denied`, `cause=rate_limited`,
   whitelisted endpoint/minimum metadata only). In-memory single-worker state; document limits.
2. **CI workflow.** Add `.github/workflows/quality.yml` running the full quality gate plus
   synthetic valid/bad ingestion smoke tests on Python 3.12.
3. **Docs/tests.** Unit + route tests for limiter windows/pruning/429/audit, updated DESIGN
   query-inference section (rate limit now coded; complementary suppression/rounding/noise/
   manual review remain documented only), README env/API/CI, CODE_QUALITY gate row, AI_LOG.

Quality gate: pytest (new rate-limit + config tests), pylint 0 `R0801`, radon all A (max 5),
vulture 80 clean, import-linter 6 kept.

Exit: quality gate green; rate-limit refusal path tested with no client address persisted;
CI workflow added. Remaining follow-ups: sub-30 s observation staging, complementary-query
suppression, rounding/noise, manual audit review, skel hash regeneration.

## 6. Requirement traceability and acceptance

| Requirement | Phase(s) | Proof |
|---|---|---|
| R1 pipeline one command, idempotent, transactional | 4, 6 | script run; rerun test; failure rollback test |
| R2 explicit schema, streaming/staging, no raw PHI persisted | 1, 4, 6 | reader tests; DB/log/issue privacy scans; raw ID checks |
| R3 every rejected/removed row + report per rule | 2, 4 | bad-fixture issue ledger; report test |
| R4 date rules | 2, 4 | date unit tests; normalized DB values |
| R5 drug normalization + metformin token + RxNorm | 2, 4 | drug tests; `is_metformin`; retained code |
| R6 canonical units + HbA1c strict | 2, 4 | unit/HbA1c bad fixtures; research SQL defense |
| R7 blank policy | 2, 4 | required/optional blank matrix tests |
| R8 duplicates removed/logged; unknown patient rejected | 2, 3, 4 | duplicate/unknown tests; FK check |
| R9 HMAC pseudonyms, readable prefix, no map table | 3, 4 | pseudonym tests; DB schema scan |
| R10 safe aggregate + named research endpoint | 5 | route/aggregate/research tests |
| R11 min group size refusal + no number + audit | 3, 5 | threshold tests 9/10/0; audit tests |
| R12 API never returns individual records/identifiers | 5, 6 | response/model/OpenAPI scans; red team |
| R13 bad-input fixtures + tests (≥6 cases with extras) | 2–5, 6 | fixture matrix in bad fixture dir |
| R14 demo script | 6 | `scripts/demo.sh` run |
| R15 one-page design note + AI log | 6 | `DESIGN.md`, `AI_LOG.md` |
| R16 reusable via data folder, no hardcoded data | 4, 6 | second synthetic dataset test; grep/red team |
| Quality gate (pylint/radon/vulture/import-linter) | 0–6 | per-phase gate log + final `CODE_QUALITY.md` |

Final acceptance commands:

```bash
./scripts/setup-dev.sh
./scripts/quality.sh
./scripts/pipeline.sh --data data/coherent-clinical-data-csv
./scripts/demo.sh
```

Final gate must show: all tests pass; pylint 0 R0801; radon zero C–F and target 0 B; vulture
gate clean; import-linter all contracts kept; pipeline report reconciles; research answer 66
reproduced or differences documented; refusal path has no count and writes audit; DB raw-
identifier scan clean.

## 7. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Duplicate code appears across per-file ingestion loops | Table-driven rule order and shared helpers; pylint R0801 checked every phase |
| Pipeline/research SQL builder grows complex | Static whitelist maps + small builders/validators; radon max 10 enforced in `quality.sh` |
| Dead stub helpers survive scaffold | Delete stubs in Phase 1; vulture 80 gate + 60 review every phase; pending leaf list emptied by Phase 5 |
| Vulture misses unused functions at 80% | Review at 60% and triage; remove real dead code, document narrow framework allowlist only |
| Radon CLI reports but does not fail | `quality.sh` parses JSON and fails on any complexity > 10 |
| Mixed read-only + short write connections in one process | Phase 5 test; if unsupported, serialize API DB access with process lock, document |
| Pipeline and API writing/replacing DB concurrently | Exclusive `<db_path>.lock` held by pipeline/API; atomic temp+replace; stale WAL cleanup; operational doc |
| Python CSV ingest too slow for 1.9M rows | Benchmark; fallback DuckDB `read_csv` temp staging with `all_varchar=true` + drop before commit |
| Canonical unit rejects real variants (eGFR/LFT units) | Registry decision + reported reject counts + design note rationale; never silently coerce |
| Raw identifiers leak via logs/reasons/hashes | Static reasons + field names only; `row_ref` hashed; privacy scans in tests and full-data acceptance |
| Query inference by differencing/complementary queries | Per-query k-anonymity, whitelist-only selectors, fail-closed audit; written mitigations in `DESIGN.md`; rate limits/noise explicitly documented not claimed as coded |
| Container cannot write `query_audit` volume | Verify UID/permissions in Phase 6 or document host-run API; single-host lock caveat |
