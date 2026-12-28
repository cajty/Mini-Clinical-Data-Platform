---
title: Quiz — 100 questions
aliases:
  - QUIZ
  - Project quiz
tags:
  - project/mcdp
  - quiz
date: 2026-12-28
related:
  - "[[Home]]"
  - "[[DESIGN]]"
  - "[[PRODUCT_REQUIREMENTS]]"
  - "[[PLAN]]"
  - "[[CODE_QUALITY]]"
---

# 100-question project quiz

Covers the whole codebase: research rule, config, core/DB, normalization, privacy, ingestion,
schema/audit, query API, clinical agent, SQL guard/runner, WrenAI, tests and ops. Answers are
in collapsed Obsidian callouts — click to reveal.

## 1. Overview and locked research rule (Q1–Q10)

### Q1. What is the locked research question?
> [!success]- Answer
> How many patients aged 18 or over when they started metformin, with type 2 diabetes, had at
> least one HbA1c above 5.7% strictly after their first metformin date?

### Q2. What is the answer on the provided data folder?
> [!success]- Answer
> **66 patients** — matches the naive preview count.

### Q3. How is "first metformin" defined in SQL?
> [!success]- Answer
> Per patient `MIN(start_date)` over `medications` rows where `is_metformin = TRUE`
> (`query_api/research.py`).

### Q4. How is "aged 18 or over at first metformin" tested?
> [!success]- Answer
> `p.birth_date <= CAST(fm.first_date - INTERVAL 18 YEAR AS DATE)`.

### Q5. How is type 2 diabetes identified?
> [!success]- Answer
> `EXISTS` a `conditions` row with `code = '44054006'` (any date).

### Q6. What are the exact HbA1c cohort criteria? Does same-day count?
> [!success]- Answer
> `observations.loinc_code = '4548-4'`, `unit = '%'`, `value_num IS NOT NULL`,
> `value_num > 5.7`, and `obs_date > first_date`. Same-day HbA1c is **excluded** by the
> strict `>` comparison.

### Q7. What are the four source CSVs and their load order?
> [!success]- Answer
> `patients.csv`, `conditions.csv`, `medications.csv`, `observations.csv` (`SOURCE_FILES`).
> Patients load first because the other tables carry a foreign key to `patients`.

### Q8. Why were 14,680 rows rejected on the full folder?
> [!success]- Answer
> All are `unit_mismatch`: 14,640 eGFR rows with `mL/min`, 30 with `[iU]/L`, and 10 with
> `g/dL` — noncanonical units for registered LOINC codes.

### Q9. Why were 1,355 rows removed on the full folder?
> [!success]- Answer
> Exact duplicate rows: 66 medications + 1,289 observations. First occurrence kept; later ones
> removed and logged as `duplicate_row` with action `removed`.

### Q10. Full-folder totals and performance?
> [!success]- Answer
> Read **1,891,032** = accepted **1,874,997** + rejected **14,680** + removed **1,355**.
> About **41 s** wall time, **~489 MB** peak RSS, **166 MB** DuckDB file.

## 2. Config, app shell, core (Q11–Q20)

### Q11. What env var prefix is used, and what are the defaults for port, min group size, query rate, agent rate?
> [!success]- Answer
> Prefix `MCDP_`. Defaults: port `18080`, `MCDP_MIN_GROUP_SIZE=10`,
> `MCDP_RATE_LIMIT_PER_MINUTE=60`, `MCDP_AGENT_RATE_LIMIT_PER_MINUTE=10`.

### Q12. Which `Settings` fields are hidden from `repr`, and how?
> [!success]- Answer
> `hmac_key` and `wrenai_api_key` (`repr=False`). Custom `__repr__` prints `[REDACTED]` when
> each is set.

### Q13. How is `MCDP_AGENT_MODEL` validated?
> [!success]- Answer
> Empty string is allowed (disables the agent). Otherwise must be `provider:model` with
> provider in `openai`, `anthropic`, `google`, `google-gla`, `deepseek`, non-empty model
> name, no whitespace. `google-gla:` is mapped to `google:` by the agent service.

### Q14. When `MCDP_WRENAI_URL` is set, what else is validated?
> [!success]- Answer
> URL must start with `http://` or `https://`; `MCDP_WRENAI_PROJECT_ID` must parse as an
> integer ≥ 1. `MCDP_WRENAI_API_KEY` is repr-hidden.

### Q15. What does `create_app()` wire together?
> [!success]- Answer
> FastAPI app with the query API lifespan, settings in `app.state`, safe error handlers,
> query API router and agent router, `GET /health` returning `{"status":"ok"}`, static files
> mounted at `/ui` (`html=True`), and `/` redirecting to `/ui/`.

### Q16. What does the FastAPI `lifespan` do?
> [!success]- Answer
> Creates `app.state.rate_limiter` (`ClientRateLimiter`), enters `process_lock(db_path)` for
> the app lifetime, opens and closes a read-only connection to verify the DB exists, logs
> startup/stop. The lock is held until shutdown.

### Q17. Why does `DB_ACCESS_LOCK` exist, and what lock type is it?
> [!success]- Answer
> `threading.RLock`. DuckDB refuses to mix read-only and write connections with different
> configurations in one process; the lock serializes read-connection lifetimes and short
> audit-write connections. `RLock` allows the same thread to re-enter.

### Q18. What does `connect_read_only()` do when the DB file is missing, and what are its defaults?
> [!success]- Answer
> Raises `DatabaseUnavailableError` (HTTP 503) if the path is not a file; never creates a
> DB. Default config: `memory_limit="512MB"`, `threads=2`. Accepts `extra_config` overrides.

### Q19. How does `process_lock()` work and what happens on contention?
> [!success]- Answer
> Opens `<db>.lock` and takes `fcntl.flock(fd, LOCK_EX | LOCK_NB)` — non-blocking. If held
> (e.g. API running), raises `DatabaseUnavailableError` with message "database is in use;
> stop the API before running the pipeline". Unlock + close on exit.

### Q20. How does `SafeLogger` sanitize log fields?
> [!success]- Answer
> Sensitive key names or patterns (`SENSITIVE_KEYS` / regex) become `[REDACTED]`; strings
> truncate at 256 chars with `...[truncated]`; mappings/lists are sanitized recursively;
> other objects become `<TypeName>`. Logger level INFO, own StreamHandler,
> `propagate=False`.

## 3. Normalization and ingest rules (Q21–Q30)

### Q21. List the seven rule codes in apply order.
> [!success]- Answer
> `malformed_row`, `missing_required`, `invalid_date`, `unit_mismatch`,
> `non_numeric_value`, `unknown_patient`, `duplicate_row`. Duplicate check runs last, after
> normalization/privacy.

### Q22. How are malformed rows detected, and how are row numbers counted?
> [!success]- Answer
> `iter_csv_rows`: if a row's cell count differs from the header length, the row dict gets
> `MALFORMED_ROW_KEY`; `enumerate(..., start=1)` counts data rows, header is not counted.

### Q23. How is CSV header validation done?
> [!success]- Answer
> `check_columns` verifies all required columns exist in the header; extra columns are
> allowed; missing → `ValidationError` before DB work. `_resolve_sources` checks all four
> files up front.

### Q24. What are the required columns per file?
> [!success]- Answer
> patients: `Id`, `BIRTHDATE`; conditions: `START`, `PATIENT`, `ENCOUNTER`, `CODE`,
> `DESCRIPTION`; medications: same five; observations: `DATE`, `PATIENT`, `CODE`,
> `DESCRIPTION`, `VALUE`. (`STOP`, `DEATHDATE`, `UNITS` etc. are optional.)

### Q25. How are blank fields handled?
> [!success]- Answer
> Required blank → `missing_required` reject. Optional blanks allowed (`STOP`, `DEATHDATE`,
> `REASONCODE`/`REASONDESCRIPTION`, demographics, observation `ENCOUNTER`, blank `UNITS` for
> unregistered tests). `REASONCODE`/`REASONDESCRIPTION`/`TYPE` are allowed by blank policy
> but not persisted (not in PHI allowlists).

### Q26. What date formats are accepted or rejected?
> [!success]- Answer
> `parse_event_date`: blank/not string → ValueError; no `:` → exact `YYYY-MM-DD` regex +
> `date.fromisoformat`; with `:` → aware ISO-8601 (Z accepted) converted to UTC, calendar
> `.date()` kept. Rejects naive timestamps, impossible dates, non-ISO text. Invalid
> non-blank optional dates are rejected, not nulled.

### Q27. How are drug names normalized and metformin detected?
> [!success]- Answer
> `normalize_drug_name`: trim, lowercase, collapse whitespace runs. `is_metformin` uses
> regex `(?<![a-z0-9])metformin(?![a-z0-9])` — standalone token. Result stored at ingest in
> `medications.is_metformin`.

### Q28. How does the LOINC unit registry behave?
> [!success]- Answer
> `CANONICAL_UNITS` holds **112** numeric LOINC codes. Unregistered codes accept any unit
> (text or numeric values). Registered code with missing/noncanonical unit →
> `unit_mismatch`; registered code with blank/non-finite value → `non_numeric_value`.
> HbA1c `4548-4` must be `%`.

### Q29. Which mixed-unit LOINC codes have a preferred canonical unit?
> [!success]- Answer
> `33914-3` → `mL/min/{1.73_m2}` (rejects `mL/min`); `6768-6`, `1742-6`, `1920-8` → `U/L`
> (rejects `[iU]/L`); `10834-0` → `g/L` (rejects `g/dL`). Registered codes store the
> canonical unit, not the raw unit.

### Q30. How are duplicates fingerprinted, and what are the natural keys?
> [!success]- Answer
> `row_fingerprint`: `json.dumps(row, sort_keys=True, separators=(",", ":"),
> allow_nan=False)` with dates isoformatted → SHA-256 hex; `seen` set per file. Patients
> dedupe on `patient_pseudo` only; other tables on full normalized stored row:
> conditions patient/encounter/code/start/stop/description; medications +rxnorm/drug_name/
> is_metformin; observations +loinc/obs_date/value_num/value_text/unit/description.

## 4. Privacy and pseudonymization (Q31–Q40)

### Q31. What is the pseudonym format and algorithm?
> [!success]- Answer
> `PAT-` or `ENC-` + **12 uppercase hex chars** (`TOKEN_LENGTH=12`) of an HMAC-SHA256
> hexdigest. Blank/whitespace encounter → `encounter_pseudo` returns `None`.

### Q32. What message is HMAC'd, and why include the prefix?
> [!success]- Answer
> `f"{prefix}:{value}"` after stripping. The prefix domain-separates patient and encounter
> tokens so the same raw string produces different tokens in each namespace.

### Q33. Why HMAC-SHA256 with `MCDP_HMAC_KEY` instead of plain hashing?
> [!success]- Answer
> Keyed pseudonymization resists offline guessing/re-identification. The key comes from
> env, is never a CLI argument or printed, and the pipeline refuses a blank key.

### Q34. Why is there no memoization cache of raw ID → pseudonym?
> [!success]- Answer
> Caching by raw identifier would retain PHI in process memory; `privacy/pseudonym.py`
> explicitly documents no cache.

### Q35. How does PHI stripping work?
> [!success]- Answer
> `phi._ALLOWED_COLUMNS` is a per-file allowlist; `strip_phi` copies only allowlisted
> columns present in the row. `_ID_HANDLERS` maps `Id`/`PATIENT` → `patient_pseudo` and
> `ENCOUNTER` → `encounter_pseudo`; all other columns are dropped.

### Q36. What does `scan_for_phi()` flag?
> [!success]- Answer
> Column names (lowercased) in `FORBIDDEN_IDENTIFIER_COLUMNS` (names, ssn, address, city,
> zip, lat/lon, patient_id, encounter_id, mrn, email, phone, marital, payer_id,
> healthcare_expenses/coverage, …), plus any `id` spelling where lowercased is `id` but the
> original is not exact `"id"` — so exact lowercase `id` is allowed, `Id`/`ID` flagged.

### Q37. When is the schema scanned for PHI?
> [!success]- Answer
> Inside the ingest transaction after schema creation: queries
> `information_schema.columns` for schema `main`; if `scan_for_phi` returns any column →
> `ValidationError` "schema contains forbidden identifier columns"; temp DB removed.

### Q38. What is `row_ref` in `ingest_issues`?
> [!success]- Answer
> SHA-256 over compact JSON `[source_file, row_number]` — deterministic, never raw cell
> values.

### Q39. What may appear in rejection reasons, logs and API errors?
> [!success]- Answer
> Static messages or field names only (e.g. "missing required field: PATIENT", "invalid
> date field: START"). Never raw cell values, identifiers or secrets. FastAPI validation
> handler returns static `{"detail":"invalid request","cause":"validation"}`; logs go through
> the redacting logger.

### Q40. How does the optional date-shifting bonus work?
> [!success]- Answer
> `date_offset(pseudo, 1825)`: SHA-256 of `"shift:" + pseudo`, first 8 bytes big-endian, mod
> `2*limit+1`, minus limit → deterministic offset in [-1825, +1825] days. Applied per patient
> to birth/death, condition/medication start/stop and observation dates with `--shift-dates`;
> intervals and the research answer are invariant; off by default.

## 5. Ingestion pipeline (Q41–Q50)

### Q41. What is the per-row processing order?
> [!success]- Answer
> CSV shape (malformed) → required blanks → dates → drug/unit/value rules → known patient →
> PHI strip + pseudonymize → duplicate fingerprint → accept/batch insert. Date shift (if
> enabled) is applied in `_prepare_record` before duplicate fingerprinting.

### Q42. What is the batch size and how are rows inserted?
> [!success]- Answer
> `BATCH_SIZE = 5000` in pipeline and repo. `repo._insert_rows` opens a DuckDB
> `conn.appender(table, columns=fields)` per batch, calls `append_rows`, `flush`, then
> deletes the appender.

### Q43. What does the ingest transaction cover?
> [!success]- Answer
> Whole load runs under `process_lock`: `prepare_database` creates `<db>.tmp` and applies
> schema; one transaction does schema PHI scan, ingests all four files (issues flushed per
> file), `record_ingest_run`, and `create_indexes`. Failure rolls back, closes, removes temp
> files, leaves previous DB intact.

### Q44. How does the atomic swap work, and what does `--reset` do?
> [!success]- Answer
> Existing target without `reset=True` → `ValidationError` "database already exists; pass
> --reset to rebuild" (`scripts/pipeline.sh` always appends `--reset`). Finalize:
> `CHECKPOINT`, close, delete temp WAL, delete stale target WAL, `os.replace(temp, target)`.

### Q45. How are unknown patients checked, and what DB guard exists?
> [!success]- Answer
> A transient `known_patients` set of trimmed raw patient IDs is filled while preparing
> `patients.csv`; later files check membership; unknown → rejected `unknown_patient`; set is
> cleared in `finally`. DB-level FK: conditions/medications/observations `patient_pseudo`
> references `patients(patient_pseudo)`.

### Q46. Why does the query API not reimplement metformin detection?
> [!success]- Answer
> `medications.is_metformin` is computed once at ingest in `_prepare_medication`; query API
> reads the stored column and does not import `normalization` (enforced by import-linter).

### Q47. How are observation values/units handled for unregistered vs registered LOINC codes?
> [!success]- Answer
> Unregistered: unit = cleaned optional raw; `parse_numeric` (finite float else None) →
> numeric becomes `value_num`, text stays `value_text`. Registered: unit must match
> canonical (`unit_mismatch`), value must be finite numeric (`non_numeric_value`), store
> canonical unit and `value_text=None`. DB CHECK requires `value_num IS NOT NULL OR
> value_text IS NOT NULL`.

### Q48. Which secondary indexes are created after bulk load?
> [!success]- Answer
> 8 indexes: conditions(patient_pseudo, code); medications(patient_pseudo, is_metformin,
> start_date); medications(drug_name); observations(patient_pseudo, loinc_code, obs_date);
> observations(loinc_code); ingest_issues(rule, action); ingest_issues(source_file,
> row_number); query_audit(at).

### Q49. What are the per-file numbers on the provided folder?
> [!success]- Answer
> patients: 3,539 read/accepted, 0 rejected/removed; conditions: 35,874 accepted;
> medications: 371,210 read, 371,144 accepted, 66 removed; observations: 1,480,409 read,
> 1,464,440 accepted, 14,680 rejected, 1,289 removed.

### Q50. What CLI flags does the ingest pipeline accept, and what are its exit rules?
> [!success]- Answer
> `--data` (required Path), `--db-path` (default `MCDP_DB_PATH`), `--reset`, `--shift-dates`.
> HMAC key comes from `Settings.from_env()`. Exit 0 + report on stdout; errors exit 1 on
> stderr with safe messages (`pipeline failed: ...`).

## 6. Schema, audit and reports (Q51–Q60)

### Q51. What are the four clinical tables and their key constraints?
> [!success]- Answer
> `patients` (PK `patient_pseudo`, `birth_date` NOT NULL, optional death_date/gender/race/
> ethnicity); `conditions` (sequence PK `condition_id`, FK patient_pseudo, encounter_pseudo
> NOT NULL, start_date, stop_date, code, description); `medications` (+medication_id,
> rxnorm_code, drug_name, `is_metformin BOOLEAN NOT NULL DEFAULT FALSE`); `observations`
> (+observation_id, encounter_pseudo nullable, obs_date, loinc_code, description,
> `value_num DOUBLE`, value_text, unit, CHECK value_num or value_text not null).

### Q52. Which sequences exist in the schema?
> [!success]- Answer
> Six: `ingest_issues_id_seq`, `query_audit_id_seq`, `ingest_runs_id_seq`,
> `conditions_condition_id_seq`, `medications_medication_id_seq`,
> `observations_observation_id_seq`; PK columns default to `nextval(...)`.

### Q53. What are `ingest_issues` columns and allowed actions?
> [!success]- Answer
> `id`, `at TIMESTAMP DEFAULT CURRENT_TIMESTAMP`, `source_file NOT NULL`, `row_number
> INTEGER`, `rule NOT NULL`, `reason NOT NULL`, `action NOT NULL CHECK (action IN
> ('rejected','removed','normalized'))`, `row_ref VARCHAR`.

### Q54. What are `query_audit` columns and allowed results?
> [!success]- Answer
> `id`, `at TIMESTAMP`, `action NOT NULL`, `result NOT NULL CHECK (result IN
> ('allowed','denied'))`, `cause VARCHAR`, `details JSON NOT NULL DEFAULT '{}'`.

### Q55. What are `ingest_runs` columns?
> [!success]- Answer
> `id`, `ran_at TIMESTAMP`, `source_files JSON`, `totals JSON`, `rule_counts JSON`. Stores
> only filenames and counts, no paths or raw values.

### Q56. What validation and locking does `record_query_audit()` apply?
> [!success]- Answer
> Validates action `^[a-z][a-z0-9_]{1,63}$`, result allowed/denied, cause
> `^[a-z][a-z0-9_]{0,63}$`, details only keys `endpoint`, `group_by`, `filter_keys`,
> `min_group_size` (filter_keys ≤16 sorted unique validated names; min_group_size int ≥1
> non-bool; endpoint `^/[A-Za-z0-9_./-]{1,63}$`). Serializes compact sorted JSON; DB file
> must exist; under `DB_ACCESS_LOCK` opens a short write connection, inserts with
> `CAST(? AS JSON)`, closes. Write failure → `DatabaseUnavailableError`.

### Q57. Which audit action names are used?
> [!success]- Answer
> `aggregate_query`, `metformin_hba1c_query`, `agent_sql_query`, `agent_ask`.

### Q58. Which endpoints write `query_audit`, with which causes?
> [!success]- Answer
> Aggregate (`aggregate_query`) and research (`metformin_hba1c_query`): allowed, or denied
> cause `k_anonymity` / `validation` / `rate_limited`. Agent ask (`agent_ask`): allowed, or
> denied cause `rate_limited` / `agent_unavailable` / `provider_error`. Each agent SQL
> attempt (`agent_sql_query`): allowed, or denied cause `sql_rejected` / `k_anonymity` /
> `timeout` / `row_limit` / `result_too_large` / `invalid_result`. Health, reports, status
> and UI do not audit.

### Q59. What does "fail-closed" audit mean here?
> [!success]- Answer
> The decision is written to `query_audit` (via `guard_counts` / `_run_tool` / `_audit_ask`)
> before results or counts are returned; if the audit write fails, the exception propagates
> and the response fails with no data. Refusals raise `PrivacyRefusalError` after the denied
> audit row is written.

### Q60. What is the difference between `/api/v1/ingest/report` and `/api/v1/quality/report`?
> [!success]- Answer
> `ingest/report`: `last_ingest` (ran_at UTC Z, source_files, totals), `accepted_totals`
> per table, `rule_counts` per rule from `ingest_issues`. `quality/report` adds
> `query_audit` summary: total/allowed/denied, `refusals_by_cause` (denied grouped by
> COALESCE(cause,'unspecified')), `by_action` counts. Counts only, no details or values.

## 7. Query API, k-anonymity and rate limiting (Q61–Q70)

### Q61. What are the three aggregate dimensions with table, key column and label column?
> [!success]- Answer
> `diagnosis` → `conditions`, key `code`, label `MIN(description)`;
> `drug` → `medications`, key `drug_name`, label `drug_name`;
> `lab` → `observations`, key `loinc_code`, label `MIN(description)`.

### Q62. What filters are whitelisted per aggregate dimension?
> [!success]- Answer
> diagnosis: `code` (=), `date_from`/`date_to` on start_date; drug: `rxnorm_code` (=),
> `metformin_only` (= is_metformin), `date_from`/`date_to` on start_date; lab: `loinc_code`,
> `unit`, `min_value` (>=), `max_value` (<=), `date_from`/`date_to` on obs_date. Unknown key
> → ValidationError "unsupported filter key".

### Q63. What SQL shape does the aggregate builder produce?
> [!success]- Answer
> `SELECT key AS "key", MIN(label) AS "label", COUNT(DISTINCT patient_pseudo) AS
> "patient_count" FROM table [WHERE col op ? AND ...] GROUP BY key ORDER BY "patient_count"
> DESC, "key" ASC`. All values bound as `?` parameters; all identifiers come from static
> `_DIMENSIONS` mappings.

### Q64. How are filter values validated?
> [!success]- Answer
> Codes (`code`, `rxnorm_code`, `loinc_code`): stripped string matching
> `^[A-Za-z0-9._-]{1,32}$`; unit `^\S{1,32}$`; `metformin_only` strict bool; dates exact
> `YYYY-MM-DD` via `parse_iso_date`; numbers int/float/str (not bool) parsed finite float;
> cross-field checks reject `date_from > date_to` and `min_value > max_value`.

### Q65. What happens with unknown request fields and bad `group_by`/filters?
> [!success]- Answer
> `AggregateRequest` has `extra="forbid"` → custom `RequestValidationError` handler returns
> static 422 `{"detail":"invalid request","cause":"validation"}` with no input echo.
> Service-level ValidationError (e.g. "unsupported group_by", "invalid filter value") is
> audited denied cause `validation` with base details, then returned as static 422 via
> `error_response`.

### Q66. State the k-anonymity rule and edge counts for min group size 10.
> [!success]- Answer
> Allowed when `count >= min_group_size`: 10 allowed, 9 refused, 0 refused; empty result
> is allowed. Any cell below threshold refuses the **whole** query (no partial rows), HTTP
> 403 `{"error":"privacy_refusal","reason":"count below minimum group size"}` — no count
> and no threshold in the body. Threshold validation rejects bool/non-int/<1.

### Q67. What audit details are stored for an aggregate decision?
> [!success]- Answer
> `{"endpoint": "/api/v1/queries/aggregate", "group_by": <validated>, "filter_keys":
> [sorted filter key names], "min_group_size": N}`. Research stores only `endpoint` +
> `min_group_size`. No filter values, counts, identifiers or free text.

### Q68. How does the rate limiter work and how is a client keyed?
> [!success]- Answer
> `ClientRateLimiter`: per-key `deque` of monotonic timestamps, sliding window (default
> 60 s); pops events `<= now - window`; denies when `len >= limit`; guarded by threading
> lock; when tracking > 4096 clients, prunes stale keys. `client_key(host)` =
> `sha256("client:" + host.strip())[:16]`; None/blank → `"unknown"`.

### Q69. What happens on HTTP 429 and how is it audited?
> [!success]- Answer
> Aggregate and research share one limiter (`MCDP_RATE_LIMIT_PER_MINUTE`, default 60).
> Over budget → audit `denied`, cause `rate_limited`, details endpoint + min_group_size,
> then HTTP 429 `{"error":"rate_limited","reason":"client query rate limit exceeded"}`. No
> raw client address stored; limiter state is in-memory only (single worker, resets on
> restart). Agent has a separate limiter (default 10/min) with reason "client agent rate
> limit exceeded".

### Q70. What are the documented residual privacy risks and unimplemented mitigations?
> [!success]- Answer
> Residual: differencing/complementary queries (subtracting overlapping allowed queries),
> adaptive probing across clients/restarts, inference from presence/absence, and SUM/AVG on
> a k-sized group can reveal attribute info. Not implemented in this demo: complementary-
> query suppression, pre-execution narrow-selector rejection, rounding/noise, manual audit
> review. Implemented: global minimum, fail-closed audit, per-client in-memory rate limit.
> It is not differential privacy.

## 8. Clinical data agent and query skill (Q71–Q80)

### Q71. How is the agent enabled/configured, and what does the status endpoint return?
> [!success]- Answer
> `MCDP_AGENT_MODEL` must be a valid `provider:model`; empty disables the agent while the
> rest of the API runs. Provider SDKs read standard env keys (`OPENAI_API_KEY`,
> `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `DEEPSEEK_API_KEY`), never stored in Settings,
> logs or responses. `GET /api/v1/agent/status` returns `{enabled, model}` with no provider
> call.

### Q72. What are the limits on an agent ask request?
> [!success]- Answer
> `extra="forbid"`; question 1–2000 chars, stripped non-blank; history max 4 turns; each
> turn question 1–2000 and answer 1–4000 chars stripped non-blank; total question+answer
> chars across history ≤ 12,000 else "history is too large".

### Q73. How is the prompt built and the answer bounded?
> [!success]- Answer
> `build_prompt`: history as compact JSON inside `<conversation_history>` tags (treated as
> untrusted caller-supplied context), current question inside `<current_question>`.
> `_bounded_answer`: strips; empty → `AgentProviderError`; > 8000 chars truncated with
> `\n\n[Answer truncated]`.

### Q74. Which tools does the agent register and in what documented priority?
> [!success]- Answer
> `run_query_recipe` (deterministic recipes); `query_aggregate(spec)` (default structured
> builder); `query_clinical_data(sql)` (guarded raw SQL fallback, `Field(max_length=8000)`);
> `get_query_skill(topic)` (topics all/schema/rules/recipes/structured_aggregate/examples);
> `query_with_wren(question)` only when WrenAI is configured. `sequential=True` on
> query_aggregate, query_clinical_data, run_query_recipe, query_with_wren; get_query_skill
> is plain. All SQL paths end in `_run_tool`.

### Q75. What are the agent runtime and model limits?
> [!success]- Answer
> `AGENT_MAX_REQUESTS=16`, `AGENT_MAX_TOOL_CALLS=14` (`UsageLimits`),
> `AGENT_TIMEOUT_SECONDS=60` (`asyncio.timeout`), `AGENT_MAX_TOKENS=16384`,
> `retries=2`, `MAX_PRIVACY_REFUSALS=3` (further calls return `retry_limit` without
> querying; refusal text forbids guessing numbers/threshold). SQL run via
> `asyncio.to_thread(run_sql_query, ...)`.

### Q76. Describe `QueryAggregateSpec` and its constraints.
> [!success]- Answer
> `extra="forbid"`: `base` (patients default | conditions | medications | observations);
> `metric` (patient_count default | row_count | avg | sum); `value_column` optional str ≤32;
> `group_by` list ≤3 unique dims (all bases: gender/race/ethnicity/age_band; conditions
> condition_code/condition_description; medications drug_name/rxnorm_code/is_metformin;
> observations loinc_code/observation_description/unit/value_text); `filters` ≤8
> `QueryFilter{field 1–32, op eq/ne/gt/gte/lt/lte/in, value scalar or list}`; `date_bucket`
> none/year/quarter/month (not patients); `limit` 1–200 default 100. Text values 1–120
> printable chars, quotes doubled; gt/gte/lt/lte only number/date fields; IN text/number
> list 1–20 (not bool/date); date filters exact 10-char `YYYY-MM-DD`.

### Q77. How does the structured spec compile to SQL?
> [!success]- Answer
> `FROM patients p` (other base joined `JOIN patients p ON p.patient_pseudo =
> alias.patient_pseudo`); filters ANDed in WHERE; group parts = optional
> `date_trunc('<bucket>', date_col) AS period` (conditions/medications start_date,
> observations obs_date) plus dimensions; metrics: patient_count →
> `COUNT(DISTINCT p.patient_pseudo) AS patient_count`; row_count adds
> `COUNT(*) AS row_count` + patient_count; avg/sum need numeric value_column (medications
> is_metformin, observations value_num) → `SUM/AVG(col) AS metric_value` + patient_count;
> GROUP BY ordinal positions (when grouping), `ORDER BY patient_count DESC`, `LIMIT
> spec.limit`. `QuerySpecError` → tool error `{"status":"error","reason":
> "invalid_query_spec"}`.

### Q78. List the five recipes and their parameters.
> [!success]- Answer
> `patient_counts` (breakdown only); `condition_cohort` (condition_code required);
> `medication_cohort` (at least one of drug_name, rxnorm_code, metformin_only; ANDed);
> `lab_cohort` (loinc_code required; optional unit, inclusive min_value/max_value on
> value_num; always `value_num IS NOT NULL`); `first_metformin_hba1c` (locked research
> cohort). All accept `breakdown_by` none/gender/race/ethnicity/age_band. Unused params →
> "does not accept: ...". All return `COUNT(DISTINCT p.patient_pseudo) AS patient_count`,
> with `GROUP BY 1` when broken down.

### Q79. How are recipe inputs validated, and what is the age-band / research recipe SQL?
> [!success]- Answer
> Codes (condition_code, rxnorm_code, loinc_code): stripped, 1–32 chars `[A-Za-z0-9._-]`;
> unit non-empty ≤32 no spaces; drug_name lowercased/collapsed matching
> `^[a-z0-9][a-z0-9 .,()/+%-]{0,63}$`; metformin_only strict bool; min/max finite non-bool
> numbers, min ≤ max; unknown recipe lists valid names. Age band:
> `CASE date_diff('year', p.birth_date, CURRENT_DATE)` → NULL 'Unknown', <18 'Under 18',
> <40 '18-39', <65 '40-64', else '65+'. Research recipe CTEs: first_metformin via LEFT JOIN
> anti-join on same patient, is_metformin, `earlier.start_date < m.start_date`, `earlier.
> patient_pseudo IS NULL`; type2 conditions code 44054006; a1c 4548-4 `%` value_num > 5.7;
> join `a.obs_date > f.first_date`; age filter `p.birth_date <= CAST(f.first_date - INTERVAL
> 18 YEAR AS DATE)`.

### Q80. What does the ask response contain, and what is audited/logged?
> [!success]- Answer
> `{answer, queries: [{sql, status allowed|refused, reason?, columns?, rows?}]}` —
> server-captured evidence from `AgentDeps`, never derived from model claims; refused
> entries carry only a reason code and generic message. Audit: `agent_ask` allowed/denied
> (rate_limited/agent_unavailable/provider_error) and per-attempt `agent_sql_query`.
> Questions, history, SQL, result rows are not written to audit or app logs; logs only
> outcome, tool_calls, duration_ms, error_type.

## 9. Agent SQL guard and runner (Q81–Q90)

### Q81. What top-level checks does `validate_sql()` perform?
> [!success]- Answer
> Non-empty string ≤ `MAX_SQL_LENGTH` 8000; `sqlglot.parse(sql, read="duckdb")` must return
> exactly one non-None statement; root must be `exp.Select`; parse errors → `SqlRejected`
> ("SQL could not be parsed", code `invalid_sql`). Returns the output `ColumnInfo` map; all
> rules fail closed.

### Q82. What are the projection, alias and `patient_count` requirements?
> [!success]- Answer
> Every SELECT item (final, CTE, derived) must be an alias with non-empty unique lowercase
> name; wildcard `*` allowed only as the argument of `COUNT(*)`. Final projections must
> include exactly one alias `patient_count` whose expression is `COUNT(DISTINCT x)` with a
> single column resolving to base table `patients` column `patient_pseudo` (sensitive
> `patient_id`). Otherwise rejected: "output must include patient_count =
> COUNT(DISTINCT patients.patient_pseudo)".

### Q83. What are the aggregate function rules?
> [!success]- Answer
> Only `COUNT`, `SUM`, `AVG`. Aggregates allowed only in final projections / final HAVING,
> not in WHERE/GROUP/internal ORDER/CTE/derived tables. Nested aggregates banned;
> conditional `CASE`/`IF`/`FILTER` inside aggregates banned; `SUM`/`AVG` require numeric
> expressions (numeric columns value_num/is_metformin, numeric literals/NULL, arithmetic,
> CAST to numeric types, numeric part functions, numeric CASE/IF/COALESCE/NULLIF);
> `COUNT(DISTINCT ...)` takes exactly one expression; `DISTINCT` only inside COUNT;
> MIN/MAX/quantiles rejected; window functions banned structurally.

### Q84. What are the GROUP BY rules?
> [!success]- Answer
> Every non-aggregate final projection must match a GROUP BY expression in canonical form
> (columns qualified to source alias, lowercased, DuckDB SQL); every GROUP BY key must
> appear in the output (no hidden grouping); GROUP BY cannot contain aggregates; 1-based
> ordinals are resolved to projection expressions; output aliases cannot be used in GROUP
> BY; ROLLUP/CUBE/GROUPING SETS banned; CTE/derived grouping validated with same rules.

### Q85. How are pseudonym, encounter and date columns restricted?
> [!success]- Answer
> `encounter_pseudo` is never usable. `patient_pseudo`: only in the required final
> `patient_count`, as raw projection inside CTE/derived tables (internal), null-checked in
> internal WHERE (`IS NULL` anti-join), or joined only via
> `patient_pseudo = patient_pseudo`. Raw dates allowed in filters, but in output/group must
> sit inside a date bucket function; allowed coarse units only YEAR/QUARTER/MONTH — DAY/WEEK
> and fine `date_trunc` units are rejected with "date output must be at most
> month-granularity".

### Q86. Which SQL constructs/features are banned?
> [!success]- Answer
> Structural bans: Window, Subquery (in expressions), Lateral, Qualify, Parameter,
> Placeholder, SessionParameter, Bracket, Dot, Lambda, Values, Unnest, TryCast, Filter.
> SELECT args banned: distinct, qualify, lateral, into, locks, sample, hint, pivots,
> offset, operation_modifiers. Table sampling/pivots/time travel banned; schema-qualified
> tables/columns banned; FROM sources limited to the 4 base tables, CTEs, and derived
> SELECTs with alias; recursive CTEs banned; CTE names non-empty, unique, cannot shadow base
> tables or earlier CTEs, no column lists; JOINs require ON (`USING` banned); duplicate
> aliases banned; HAVING cannot use patient_count or output aliases (columns resolve only
> to source columns); final ORDER BY only output columns/aliases/ordinals; LIMIT must be a
> non-negative integer literal.

### Q87. Which scalar functions and CAST targets are allowed?
> [!success]- Answer
> Scalar functions: COALESCE, NULLIF, IFNULL, IF, CASE, LOWER, UPPER, TRIM, LTRIM, RTRIM,
> LENGTH, CHAR_LENGTH, SUBSTRING, LEFT, RIGHT, CONCAT, CONCAT_WS, REPLACE, ABS, ROUND,
> FLOOR, CEIL, CEILING, POWER, POW, SQRT, LN, LOG, EXP, CAST, CURRENT_DATE, plus date
> bucket functions YEAR, MONTH, DAY, QUARTER, WEEK, EXTRACT, DATE_PART, DATE_TRUNC,
> TIMESTAMP_TRUNC, DATEDIFF, DATE_DIFF; boolean AND/OR allowed. CAST targets: INT, INTEGER,
> BIGINT, SMALLINT, TINYINT, DOUBLE, FLOAT, DECIMAL, NUMERIC, VARCHAR, TEXT, DATE, BOOLEAN.
> Unknown function → "function X is not allowed".

### Q88. How does the runner execute validated SQL?
> [!success]- Answer
> `run_sql_query` validates first. `_execute` under `DB_ACCESS_LOCK` opens
> `connect_read_only` with `_RESTRICTED_CONFIG`: `enable_external_access=False`,
> `autoinstall_known_extensions=False`, `autoload_known_extensions=False`,
> `allow_community_extensions=False`. A `threading.Timer(5.0, conn.interrupt)` enforces
> timeout (`InterruptException` → code `timeout`); `fetchmany(MAX_ROWS+1)` = 201; connection
> closed in finally. DuckDB error → code `execution_error` (details hidden); >200 rows →
> `row_limit`; converted JSON values compact `allow_nan=False`, >64,000 bytes →
> `result_too_large`; non-finite numbers / unsupported types → `invalid_result`.

### Q89. How are returned rows k-checked, and how are audit outcomes mapped?
> [!success]- Answer
> Result must have exactly one `patient_count` column; each row's value must be an int (not
> bool) else `invalid_result`; `enforce_min_group([value], min_group_size)` per row — any
> small row refuses the whole query with code `privacy_refusal` and generic message (no
> numbers). Audit action `agent_sql_query`, details endpoint + min_group_size; `_deny`
> cause map: invalid_sql → `sql_rejected`, execution_error → `sql_rejected`, privacy_refusal
> → `k_anonymity`, else the code itself (timeout, row_limit, result_too_large,
> invalid_result). Allowed audited after conversion; `DatabaseUnavailableError` re-raised
> without a deny audit row.

### Q90. What rules apply to CTEs, derived tables, joins and patient identifiers inside them?
> [!success]- Answer
> CTEs: non-recursive, unique non-base names, SELECT bodies, no column lists, no
> aggregates inside; output privacy classes propagate (patient_pseudo stays patient_id,
> dates stay date unless bucketed). Derived tables: alias required, SELECT body, no column
> list, no aggregates. `patient_pseudo` may be projected raw internally, null-checked in
> internal WHERE, joined only via patient_pseudo equality; JOIN ON terms with patient
> columns must be that equality; other ON terms are validated as filter expressions. Safe
> pattern: `WITH cohort AS (SELECT c.patient_pseudo AS patient_pseudo FROM conditions c
> WHERE c.code='44054006') SELECT p.gender AS gender, COUNT(DISTINCT p.patient_pseudo) AS
> patient_count FROM patients p JOIN cohort c ON c.patient_pseudo = p.patient_pseudo
> GROUP BY p.gender`.

## 10. WrenAI, tests, quality gate, scripts, Docker, CI, UI (Q91–Q100)

### Q91. How does the WrenAI client build and parse requests?
> [!success]- Answer
> `WrenAIClient` dataclass (url, project_id, api_key `repr=False`). `generate_sql` strips
> question, requires 1–2000 chars; POSTs JSON `{"projectId", "question",
> "returnSqlDialect": True}` with JSON headers and `Authorization: Bearer <key>` if set;
> 30 s timeout via urllib; errors become safe `WrenAIError` messages ("rejected",
> "unavailable", "invalid response") without response bodies. Extracts first non-empty
> string from body keys `dialectSql` or `sql`; `_clean_sql` strips code fences only for
> ``` / ```sql / ```duckdb; missing SQL → "WrenAI did not return DuckDB SQL".

### Q92. What is the WrenAI trust boundary?
> [!success]- Answer
> Optional; disabled when `MCDP_WRENAI_URL` is empty. Only projectId/question/
> returnSqlDialect are sent — no rows, query results, history or audit data; WrenAI never
> executes SQL and has no DB credentials in this app; project should hold schema/semantic
> model only. Returned SQL is untrusted model text and goes through the same `sql_guard` →
> read-only runner → k-anonymity → audit via `_run_tool`. `_WRENAI_NOTE` added to prompt
> only when configured; WrenAI errors returned as `{"status":"error","reason":
> "wrenai_error"}`.

### Q93. How is `ClinicalAgentService` constructed and reused?
> [!success]- Answer
> Router lazy singleton in `app.state.agent_service` guarded by `_SERVICE_LOCK`; raises
> `AgentUnavailableError` if model is empty or construction fails. Builds a `WrenAIClient`
> when `wrenai_url` set. Service wraps Pydantic AI `Agent[AgentDeps, str]` with base
> instructions (+ WrenAI note), `ModelSettings(max_tokens=16384)`, `retries=2`, optional
> injected `model` for tests. `_normalise_model_name` maps `google-gla:` → `google:`. Agent
> rate limiter is a separate lazy singleton (`app.state.agent_rate_limiter`) guarded by
> `_LIMITER_LOCK`.

### Q94. What does the test suite look like today?
> [!success]- Answer
> pytest under `api/tests`: 210 test functions, **475 collected** (parametrization) as of
> this writing. Folders: `agent`, `core`, `ingestion`, `normalization`, `privacy`,
> `query_api`, plus top-level `test_config.py`, `test_routes.py`, `test_ui.py`, and
> synthetic fixtures `valid/` and `bad/` (bad exercises every ingest rule). Note: the
> DESIGN/README "289 tests" figure is stale vs current collection.

### Q95. Which tools does `scripts/quality.sh` run, with what thresholds?
> [!success]- Answer
> 1) `pytest -q api/tests`; 2) `pylint api/app` — `.pylintrc` `jobs=0`, `disable=all`,
> `enable=duplicate-code`, similarities ignore imports, min 4 lines; 3) `radon cc api/app`
> JSON check failing any block or closure complexity > 10; 4) `vulture api/app
> --min-confidence 80`; 5) import-linter (`PYTHONPATH=api ... --no-logo`). Uses `.venv`
> python if present; `set -euo pipefail` stops on first failure.

### Q96. Which import-linter contracts exist?
> [!success]- Answer
> Seven in `.importlinter`: `core-isolation` (core imports no pillar);
> `normalization-leaf` and `privacy-leaf` (only core); `ingestion-boundary` (no query_api/
> agent); `query-api-boundary` (no ingestion/normalization/agent); `agent-boundary` (no
> normalization/ingestion/query_api); `app-shell` (app.main forbidden core/normalization/
> privacy/ingestion, `allow_indirect_imports=true`). DESIGN.md says "6 kept" — the file
> currently defines 7.

### Q97. What does each script in `scripts/` do?
> [!success]- Answer
> `setup-dev.sh`: creates `.venv`, installs `requirements.txt` + `requirements-dev.txt`.
> `pipeline.sh`: loads `.env`, runs `python -m app.ingestion.cli "$@" --reset` with
> `PYTHONPATH=api`. `api.sh`: loads `.env`, runs uvicorn `app.main:app` on 127.0.0.1 port
> `MCDP_PUBLIC_PORT` (default 18080), 1 worker, `--no-access-log`. `demo.sh`: 4 steps
> (full pipeline → research answer via API → bad fixture rejections → small fixture privacy
> refusal) using temp DBs, demo port `MCDP_DEMO_PORT` default 18081, cleanup trap, default
> HMAC key "demo-only-local-key". `quality.sh`: quality gate. `skel-*.sh`: optional
> dev-only scaffold helpers, not in runtime or gate.

### Q98. How is the Docker setup configured?
> [!success]- Answer
> `api/Dockerfile`: `python:3.12-slim`, env `PYTHONDONTWRITEBYTECODE=1`,
> `PYTHONUNBUFFERED=1`, `PIP_DISABLE_PIP_VERSION_CHECK=1`, WORKDIR `/srv`, copies
> requirements + `api/app/` → `/srv/app`, creates system user `appuser` uid 10001, exposes
> 8080, CMD uvicorn `app.main:app --host 0.0.0.0 --port 8080 --workers 1 --no-access-log`.
> `docker-compose.yml`: api service build from repo root, user
> `${MCDP_UID:-10001}:${MCDP_GID:-10001}`, env MCDP_* + provider keys, port
> `${MCDP_PUBLIC_PORT:-18080}:8080`, volume `./data:/srv/data`, healthcheck urllib `/health`
> every 5 s (timeout 3, retries 12), `restart: unless-stopped`. API only — pipeline runs on
> host first; API needs write access to `data/` for `.lock` and `query_audit` WAL; `.env`
> is not baked in.

### Q99. What does the GitHub Actions workflow do?
> [!success]- Answer
> `.github/workflows/quality.yml` (`name: quality`) triggers on `push` and `pull_request`;
> ubuntu-latest, Python 3.12; installs `requirements.txt` + `requirements-dev.txt`; runs
> `./scripts/quality.sh`; then ingestion CLI smoke tests:
> `MCDP_HMAC_KEY=ci-only-key ./scripts/pipeline.sh --data api/tests/fixtures/valid --db-path
> /tmp/ci-valid.duckdb` and the same for `fixtures/bad` → `/tmp/ci-bad.duckdb`.

### Q100. What are the facts about the static console UI?
> [!success]- Answer
> Dependency-free static HTML/CSS/JS in `api/app/static/`, served at `/ui/` by
> `main.py` (`StaticFiles`, `html=True`); no CDN, fonts or external requests; light/dark
> themes; pages: Overview, Ask the data, Research answer, Aggregate explorer, Reports &
> audit, Guardrails & tests. Read-only except queries and their `query_audit` rows;
> pipeline/date shifting stay CLI. Ask page keeps last 4 turns in the browser tab only and
> renders model data through DOM text nodes (no `innerHTML`); guardrails page tests rate
> limit 429, unsupported `group_by` 422 and injection-like filter 422 with no input echo.
