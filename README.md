# Mini Clinical Data Platform

Local, privacy-safe clinical data platform for the Dumroo Hackathon 3 challenge.

Loads four raw synthetic CSVs into one pseudonymized DuckDB file, records every rejected or
removed row with a rule and reason, and answers the locked research question through an
aggregate-only HTTP API with minimum-group-size refusal and audit.

> How many patients aged 18 or over when they started metformin, with type 2 diabetes, had
> at least one HbA1c above 5.7% after their first metformin date?

On the provided `data/coherent-clinical-data-csv` folder the answer is **66**, matching the
naive preview.

## Architecture

```text
api/app/
  config.py                 MCDP_* settings; secrets hidden from repr
  main.py                   FastAPI assembly, /health, lifespan DB check + process lock
  core/                     db, errors, logging, rest, timeutil (stdlib + duckdb only)
  normalization/            pure clinical rules: dates, drugs, units, blanks, duplicates, patients
  privacy/                  HMAC pseudonyms, PHI allowlist, row hash, k-anonymity, audit, date shift
  ingestion/                CSV reader, DuckDB repo, pipeline, report, CLI
  query_api/                whitelisted aggregate, research, ingest/quality reports, router
  agent/                    Pydantic AI clinical data agent, query skill/recipes, guarded SQL tool
  static/                   self-contained console UI (HTML/CSS/JS) served at /ui/
db/schema/                  DuckDB DDL: clinical tables + ingest/audit tables
scripts/                    pipeline.sh, api.sh, demo.sh, quality.sh, setup-dev.sh
api/tests/                  pytest suites + synthetic valid/bad fixtures
docs/                       Obsidian vault (start at docs/Home.md)
```

Dependency direction is enforced by import-linter: `core` imports no pillar; `normalization` and
`privacy` are leaves importing only `core`; `ingestion` may import `normalization`, `privacy`,
`core`; `query_api` and `agent` may import `privacy`, `core`; `main` wires `config` and the
public routers. See `docs/DESIGN.md` and `docs/PLAN.md`.

## Quick start

Requirements: Python ≥3.11 (dev environment used Python 3.14; Docker image uses 3.12), bash,
curl, `venv`. DuckDB runs embedded; no database server or Docker required for local use.

```bash
cp .env.example .env                  # local settings only; never commit .env
./scripts/setup-dev.sh                # creates .venv with runtime + dev tools

./scripts/pipeline.sh --data data/coherent-clinical-data-csv
./scripts/api.sh                      # single uvicorn worker on 127.0.0.1:18080

curl -s http://127.0.0.1:18080/health
curl -s http://127.0.0.1:18080/api/v1/queries/metformin-hba1c
curl -s -X POST http://127.0.0.1:18080/api/v1/queries/aggregate \
  -H 'Content-Type: application/json' \
  -d '{"group_by":"diagnosis","filters":{"code":"44054006"}}'
curl -s http://127.0.0.1:18080/api/v1/ingest/report
curl -s http://127.0.0.1:18080/api/v1/quality/report
```

Open **<http://127.0.0.1:18080/ui/>** for the local console UI (served by the same API
process; `/` redirects there). It is dependency-free static HTML/CSS/JS and works in light or
dark theme. Stop the API before running the pipeline again: the pipeline owns the DB writer lock and
replaces the file atomically. `scripts/pipeline.sh` passes `--reset` by default (safe temp-DB
rebuild). Direct CLI use requires `--reset` if the target DB already exists. Optional bonus:

```bash
./scripts/pipeline.sh --data data/coherent-clinical-data-csv --shift-dates
```

## Commands

| Command | Purpose |
|---|---|
| `./scripts/pipeline.sh --data <dir> [--db-path <path>] [--shift-dates]` | Build/replace DuckDB file, print per-rule ingest report |
| `./scripts/api.sh` | Start API: one worker, `--no-access-log`, `MCDP_PUBLIC_PORT` |
| `./scripts/demo.sh [--data <dir>]` | Pipeline → research answer → bad-input rejections → privacy refusal |
| `./scripts/quality.sh` | pytest + pylint (duplication) + radon threshold + vulture + import-linter |
| `./scripts/setup-dev.sh` | Create `.venv` and install locked dependencies |

Useful env vars (`.env` is loaded by the scripts): `MCDP_PUBLIC_PORT=18080`,
`MCDP_DB_PATH=data/mcdp.duckdb`, `MCDP_HMAC_KEY=<local secret>`, `MCDP_MIN_GROUP_SIZE=10`,
`MCDP_RATE_LIMIT_PER_MINUTE=60`, `MCDP_AGENT_MODEL=<provider:model>` (empty disables the agent),
`MCDP_AGENT_RATE_LIMIT_PER_MINUTE=10`. Provider keys use the standard SDK names
(`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `DEEPSEEK_API_KEY`). `MCDP_HMAC_KEY`
is required by the pipeline; it is never accepted as a CLI argument or printed. For `demo.sh`,
`MCDP_DEMO_PORT` overrides the demo API port (default `18081`).

## Console UI

The UI at `/ui/` is served from `api/app/static/` by `app.main` and calls the same API endpoints
as `curl` (no CDN, fonts, or external requests; the Docker image already copies
`api/app/static/`). Pages:

- **Overview** — accepted table totals, last ingest snapshot, query-audit totals, CLI command
  reference (including `--shift-dates` and the quality gate).
- **Ask the data** — chat with the configured clinical data agent; shows the answer, each SQL
  attempt, allowed result tables and safe refusals. Follow-ups use the last four turns kept in
  the browser tab only.
- **Research answer** — runs `/api/v1/queries/metformin-hba1c` and renders the cohort count,
  HTTP 403 privacy refusal, or HTTP 429 rate limit with raw JSON.
- **Aggregate explorer** — dimension picker (`diagnosis` / `drug` / `lab`), whitelisted filter
  inputs, request preview, sample presets, result table with relative bars, refusal states.
- **Reports & audit** — loads `/api/v1/ingest/report` and `/api/v1/quality/report`: last ingest
  metadata, accepted totals, ingest rule counts, audit totals, refusals by cause, decisions per
  action, raw JSON.
- **Guardrails & tests** — rate-limit tester (sequential research requests until HTTP 429),
  unsupported `group_by` and injection-like filter tests expecting static HTTP 422 with no input
  echo, and a guardrail reference.

The UI is read-only except for queries and their `query_audit` rows. Pipeline builds and date
shifting remain CLI operations (`scripts/pipeline.sh`), since the API never writes the clinical
database.

## API

All query endpoints are aggregate-only and sync `def` routes (DuckDB runs in FastAPI's
threadpool). Query decisions are written fail-closed to `query_audit` with whitelisted metadata
only (`endpoint`, `group_by`, `filter_keys`, `min_group_size`).

| Method | Path | Result |
|---|---|---|
| GET | `/health` | `{"status":"ok"}` |
| POST | `/api/v1/queries/aggregate` | `{"group_by": "...", "rows":[{"key","label","patient_count"}]}`; `group_by` ∈ `diagnosis`/`drug`/`lab`; filters whitelisted per dimension; any cell `< MCDP_MIN_GROUP_SIZE` → whole-query HTTP 403 refusal |
| GET | `/api/v1/queries/metformin-hba1c` | `{"count": N}` or HTTP 403 refusal body `{"error":"privacy_refusal","reason":"count below minimum group size"}` |
| GET | `/api/v1/agent/status` | `{"enabled": bool, "model": "provider:model" \| null}`; no provider call |
| POST | `/api/v1/agent/ask` | `{"question", "history"?}` → `{"answer", "queries"}`; agent SQL is aggregate-only and k-checked |
| GET | `/api/v1/ingest/report` | Last ingest metadata, accepted table totals, issue counts per rule |
| GET | `/api/v1/quality/report` | Bonus: ingest rule counts + query-audit allowed/denied totals, refusals by cause, counts per action |

Aggregate filters:

- `diagnosis`: `code`, `date_from`, `date_to` (inclusive `YYYY-MM-DD`)
- `drug`: `rxnorm_code`, `metformin_only` (bool), `date_from`, `date_to`
- `lab`: `loinc_code`, `unit`, `min_value`, `max_value`, `date_from`, `date_to`

A refusal contains no count, no rows and no threshold number; the refused decision is audited
with cause `k_anonymity`. Request validation errors return a static 422 body and never echo raw
input values. Aggregate and research endpoints share an in-memory per-client sliding-window
budget (`MCDP_RATE_LIMIT_PER_MINUTE`, default 60 in a single API worker); over-budget requests
return HTTP 429 `{"error":"rate_limited","reason":"client query rate limit exceeded"}` and are
audited with cause `rate_limited` (client key is an ephemeral hash; no raw address stored).
See `docs/DESIGN.md` for query-inference risks and the remaining documented mitigations.

## Clinical data agent

The optional `/ui/` **Ask the data** page and `POST /api/v1/agent/ask` endpoint use a single
Pydantic AI agent whose only role is answering questions from this database. Select one model
in `.env` (provider SDKs read their own API key; keys are never put in `Settings`, logs or API
responses):

```bash
MCDP_AGENT_MODEL=openai:gpt-4.1-mini
# or anthropic:claude-sonnet-4-5, google:gemini-2.5-flash, deepseek:deepseek-chat
# google-gla:<model> is accepted as an alias for google:<model>
OPENAI_API_KEY=...        # set only the provider you use
```

Empty `MCDP_AGENT_MODEL` leaves the agent disabled while the rest of the API runs. Configure
`MCDP_AGENT_RATE_LIMIT_PER_MINUTE` (default 10) separately from query traffic.

How a question runs:

1. The model receives a static schema, query-skill tools and bounded conversation history from
   the browser. Its **default** tool is `query_aggregate(spec)`: a structured object (base
   table, metric, group-by dimensions, ANDed filters, date bucket, limit) compiled to
   parameter-safe SQL by the backend. Named cohorts use `run_query_recipe` (patient counts,
   condition/medication/lab cohorts, locked first-metformin/HbA1c cohort, with `breakdown_by`
   none/gender/race/ethnicity/age_band). `get_query_skill(topic)` returns the table catalog, SQL
   rules, recipes, structured-spec guide and verified examples. Guarded raw SQL through
   `query_clinical_data` is the fallback for OR logic, custom joins or anti-joins. If WrenAI is
   configured, `query_with_wren(question)` can generate fallback SQL; that SQL still runs through
   the same guard, k-anonymity check, audit and read-only runner.
2. `agent/sql_guard.py` parses the SQL (sqlglot) and accepts only one aggregate `SELECT` over
   the four clinical tables. Every output needs an alias and a top-level
   `COUNT(DISTINCT patients.patient_pseudo) AS patient_count`. All non-aggregate outputs must be
   grouped. Pseudonyms and raw dates cannot be selected or grouped; internal CTEs may carry
   `patient_pseudo` only for cohort joins. Allowed aggregates are `COUNT`, `SUM`, `AVG` (no
   `MIN`/`MAX`, quantiles or windows). File/network functions, table functions, system tables,
   DDL/DML, unions, predicate subqueries, `OFFSET` and schema-qualified tables are rejected.
3. `agent/sql_runner.py` runs accepted SQL on a short-lived read-only DuckDB connection with
   external access and extensions disabled, row/time/size caps, and the existing `DB_ACCESS_LOCK`.
   Every returned row is checked against `MCDP_MIN_GROUP_SIZE`; one small row refuses the whole
   query with no count, rows or threshold. Every attempt is audited fail-closed as
   `agent_sql_query` (allowed/denied plus a cause). Request-level decisions use `agent_ask`.
4. The API returns the model's answer plus server-captured evidence: SQL attempted, status, and
   allowed columns/rows. Refused attempts contain a generic reason and no numbers. Evidence is
   never derived from what the model claims it ran.

Optional WrenAI SQL fallback: set `MCDP_WRENAI_URL` (WrenAI Cloud generate_sql endpoint),
`MCDP_WRENAI_PROJECT_ID` and `MCDP_WRENAI_API_KEY`. The WrenAI project should contain only the
schema/semantic model, ideally against a schema-only DuckDB source. The API sends only the
current question, project id and dialect flag; it never sends rows, query results, history or
audit data to WrenAI. WrenAI returns proposed DuckDB SQL and never executes it; the API then
runs it through `sql_guard` → k-anonymity → audit. Leave `MCDP_WRENAI_URL` empty to disable.

Privacy limits: this is aggregate-only k-anonymity for group membership, not differential
privacy. `SUM`/`AVG` on a group of at least the configured minimum can still reveal information
about group members, which is why `MIN`/`MAX` and row-returning queries are excluded. The model
provider receives the question, bounded history and allowed aggregate results; do not enter PHI.
Questions, history, SQL and result rows are not written to `query_audit` or application logs.
The agent SQL tool intentionally extends R10's "no free SQL" rule with a parser-validated
aggregate-only gate.

## Rules and privacy (summary)

- Explicit CSV schemas; header check before DB work; 1-based data-row numbers.
- Dates: `YYYY-MM-DD` or aware ISO-8601 → UTC calendar `DATE`; impossible/naive dates rejected.
- Drugs: trim/lowercase/collapse whitespace; standalone `metformin` token → derived
  `is_metformin`; RxNorm code kept.
- Units: canonical unit per registered numeric LOINC (112 codes; HbA1c `4548-4` must be `%`);
  unknown/non-lab codes allowed.
- Exactly duplicates removed and logged; unknown-patient references rejected; FK guard in DB.
- Raw names, addresses, IDs, payer IDs and other PHI are dropped by allowlist; patient and
  encounter IDs are stable HMAC-SHA256 pseudonyms (`PAT-...`, `ENC-...`); no pseudonym map.
- Every reject/removal is in `ingest_issues` with a static reason and hashed `row_ref`; no raw
  cell values in issues, logs, or API output.
- Full provided-folder result: 1,891,032 read = 1,874,997 accepted + 14,680 rejected
  (`unit_mismatch`) + 1,355 removed duplicates; ~41 s, ~489 MB peak RSS.

Full rule matrix, natural keys, canonical-unit decisions, inference limits and acceptance
evidence are in `docs/DESIGN.md`. See `docs/PRODUCT_REQUIREMENTS.md` for requirements and
`docs/PLAN.md` for the phase plan.

## Quality gate

```bash
./scripts/setup-dev.sh
./scripts/quality.sh
```

Runs pytest, pylint (`.pylintrc`: `duplicate-code`), radon cyclomatic complexity (max ≤ 10
enforced; target 0 B), vulture (gate at confidence 80; phase review at 60), and import-linter
(`.importlinter` forbidden contracts). Latest metrics and per-phase history: `docs/CODE_QUALITY.md`.
CI workflow `.github/workflows/quality.yml` runs the same gate plus synthetic valid/bad
ingestion smoke tests on Python 3.12.

## Docker (API only)

Docker is optional; the API container is API-only and mounts `./data` at `/srv/data`.

```bash
./scripts/pipeline.sh --data data/coherent-clinical-data-csv   # on the host first
MCDP_UID=$(id -u) MCDP_GID=$(id -g) docker compose up -d --build
curl -s http://localhost:18080/health
```

The API needs write access to `data/` for `<db>.lock` and the short `query_audit` write/WAL.
The compose file defaults to UID/GID `10001`; either set `MCDP_UID`/`MCDP_GID` to your host IDs
for the bind mount (as above) or `chown -R 10001:10001 data/`. Run one API process/worker only;
the file lock is single-host and not a distributed lock. Local `.env` files are not baked into
the image.

## Notes

- No real patient data; only the synthetic Coherent Data Set and synthetic test fixtures.
- `.env` and `data/` are gitignored; the large `*.zip` archive is ignored.
- `scripts/skel-*.sh` / `.skel.json` are optional dev-only scaffold metadata, not part of the
  runtime or quality gate; `.skel.json` layers/invariants were updated to the pillar layout.
