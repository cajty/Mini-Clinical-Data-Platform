# Mini Clinical Data Platform

A local, privacy-safe clinical data platform. Built for the Dumroo Hackathon 3 challenge.

It loads four raw synthetic CSV files into one DuckDB file. It records every rejected or
removed row with a rule and reason. It answers one research question through an aggregate-only
HTTP API, with minimum-group-size refusal and an audit trail.

**Research question:**

> How many patients aged 18 or over when they started metformin, with type 2 diabetes, had
> at least one HbA1c above 5.7% after their first metformin date?

On the provided `data/coherent-clinical-data-csv` folder, the answer is **66**.

## Quick run

1. `cp .env.example .env` and edit it
   — Copies default settings file. Change `MCDP_HMAC_KEY` to any local secret.
2. `./scripts/setup-dev.sh`
   — Creates `.venv` and installs all dependencies.
3. `./scripts/pipeline.sh --data data/coherent-clinical-data-csv`
   — Reads the CSVs and builds the DuckDB database file.
4. `./scripts/api.sh`
   — Starts the API server on `127.0.0.1:18080`. `Ctrl+C` stops it.
5. Open <http://127.0.0.1:18080/ui/>
   — Opens the console UI in your browser.

---

## Quick start

You need Python 3.11 or newer, bash, curl, and `venv`. DuckDB runs inside Python, so you do not
need a database server or Docker.

1. **Set up local settings**

   ```bash
   cp .env.example .env
   ```

   Never commit `.env`.

2. **Install dependencies**

   ```bash
   ./scripts/setup-dev.sh
   ```

3. **Build the database**

   ```bash
   ./scripts/pipeline.sh --data data/coherent-clinical-data-csv
   ```

   This reads the CSVs and writes one DuckDB file.

4. **Start the API**

   ```bash
   ./scripts/api.sh
   ```

   It runs one worker on `127.0.0.1:18080`.

5. **Try it**

   ```bash
   curl -s http://127.0.0.1:18080/health
   curl -s http://127.0.0.1:18080/api/v1/queries/metformin-hba1c
   curl -s -X POST http://127.0.0.1:18080/api/v1/queries/aggregate \
     -H 'Content-Type: application/json' \
     -d '{"group_by":"diagnosis","filters":{"code":"44054006"}}'
   curl -s http://127.0.0.1:18080/api/v1/ingest/report
   curl -s http://127.0.0.1:18080/api/v1/quality/report
   ```

6. **Open the console UI**

   Go to **<http://127.0.0.1:18080/ui/>**.

   The `/` path redirects there. The UI is plain HTML, CSS and JS. It has no external
   dependencies and works in light or dark mode.

> **Important:** Stop the API before running the pipeline again. The pipeline holds the
> database writer lock and replaces the file in one atomic step.

`scripts/pipeline.sh` passes `--reset` by default. This rebuilds a temp DB safely. Using the CLI
directly needs `--reset` if the target DB already exists.

---

## Try the demo

Run the whole flow in one command. It runs the pipeline, the research answer, bad-input
rejections, and a privacy refusal.

```bash
./scripts/demo.sh
```

To use a different data folder:

```bash
./scripts/demo.sh --data <dir>
```

Optional bonus - shift all dates:

```bash
./scripts/pipeline.sh --data data/coherent-clinical-data-csv --shift-dates
```

---

## Commands

| Command | What it does |
|---|---|
| `./scripts/pipeline.sh --data <dir> [--db-path <path>] [--shift-dates]` | Build or replace the DuckDB file. Prints a report per rule. |
| `./scripts/api.sh` | Start the API with one worker. Uses `MCDP_PUBLIC_PORT`. |
| `./scripts/demo.sh [--data <dir>]` | Run pipeline, research answer, bad-input tests, and privacy refusal. |
| `./scripts/quality.sh` | Run the quality checks: pytest, pylint, radon, vulture, import-linter. |
| `./scripts/setup-dev.sh` | Create `.venv` and install locked dependencies. |

---

## Settings

Settings live in `.env`. The scripts load this file.

| Variable | Default | What it does |
|---|---|---|
| `MCDP_PUBLIC_PORT` | `18080` | API port |
| `MCDP_DB_PATH` | `data/mcdp.duckdb` | DuckDB file path |
| `MCDP_HMAC_KEY` | *(required)* | Secret key for pseudonyms |
| `MCDP_MIN_GROUP_SIZE` | `10` | Smallest allowed group size |
| `MCDP_RATE_LIMIT_PER_MINUTE` | `60` | Query rate limit per client |
| `MCDP_AGENT_MODEL` | *(empty)* | AI model, e.g. `openai:gpt-4.1-mini`. Empty turns the agent off. |
| `MCDP_AGENT_RATE_LIMIT_PER_MINUTE` | `10` | Agent rate limit per client |
| `MCDP_DEMO_PORT` | `18081` | Demo API port (for `demo.sh` only) |

Notes:

- `MCDP_HMAC_KEY` is required by the pipeline.
- It is never accepted as a CLI argument and never printed.
- Provider API keys use the standard names. Set only the one you use:
  `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, or `DEEPSEEK_API_KEY`.

---

## Console UI

Open `/ui/` in a browser. It is served by the API process from `api/app/static/`.
It calls the same endpoints as `curl`. It makes no external requests.

| Page | What it shows |
|---|---|
| **Overview** | Accepted totals, last ingest snapshot, audit totals, CLI command list |
| **Ask the data** | Chat with the AI agent. Shows answers, SQL attempts, result tables, refusals. |
| **Research answer** | Runs the locked research question. Shows the count, a 403 refusal, or a 429 rate limit. |
| **Aggregate explorer** | Pick a dimension, add filters, see the table with bars, see refusal states. |
| **Reports & audit** | Ingest and quality reports: totals, rule counts, audit decisions, refusals, raw JSON. |
| **Guardrails & tests** | Rate-limit tester, bad-input tests (expect HTTP 422 with no echo), guardrail reference. |

The UI is read-only, except for queries and their audit rows. Pipeline builds and date shifting
are CLI-only. The API never writes clinical data.

---

## API

All query endpoints are aggregate-only. Each one writes a fail-closed audit row to `query_audit`.
Only whitelisted metadata is stored: `endpoint`, `group_by`, `filter_keys`, `min_group_size`.

| Method | Path | Returns |
|---|---|---|
| GET | `/health` | `{"status":"ok"}` |
| POST | `/api/v1/queries/aggregate` | Grouped patient counts. Any cell below `MCDP_MIN_GROUP_SIZE` refuses the whole query with HTTP 403. |
| GET | `/api/v1/queries/metformin-hba1c` | `{"count": N}`, or HTTP 403 refusal |
| GET | `/api/v1/agent/status` | `{"enabled": bool, "model": "provider:model" \| null}`. Does not call the provider. |
| POST | `/api/v1/agent/ask` | `{"question", "history"?}` → `{"answer", "queries"}`. SQL is aggregate-only and k-checked. |
| GET | `/api/v1/ingest/report` | Last ingest metadata, accepted totals, issue counts per rule |
| GET | `/api/v1/quality/report` | Ingest counts plus audit totals: allowed, denied, refusals by cause, actions |

### Aggregate filters

`group_by` must be one of: `diagnosis`, `drug`, `lab`.

| Dimension | Allowed filters |
|---|---|
| `diagnosis` | `code`, `date_from`, `date_to` (inclusive, `YYYY-MM-DD`) |
| `drug` | `rxnorm_code`, `metformin_only` (bool), `date_from`, `date_to` |
| `lab` | `loinc_code`, `unit`, `min_value`, `max_value`, `date_from`, `date_to` |

### Responses and limits

- **Refusal (403):** returns no count, no rows, and no threshold number. The refused decision is
  audited with cause `k_anonymity`.
- **Bad request (422):** returns a static error body. It never echoes raw input values.
- **Rate limit (429):** aggregate and research share one in-memory sliding window per client.
  Over the budget, the API returns `{"error":"rate_limited","reason":"client query rate limit exceeded"}`.
  This is audited with cause `rate_limited`. The client key is an ephemeral hash; the raw address
  is never stored.

For query-inference risks and remaining mitigations, see `docs/DESIGN.md`.

---

## Clinical data agent

The agent is optional. It powers the **Ask the data** UI page and `POST /api/v1/agent/ask`.
It uses one Pydantic AI agent whose only job is answering questions from this database.

### Turn the agent on

1. Pick one model in `.env`:

   ```bash
   MCDP_AGENT_MODEL=openai:gpt-4.1-mini
   # Or: anthropic:claude-sonnet-4-5, google:gemini-2.5-flash, deepseek:deepseek-chat
   # google-gla:<model> also works as an alias for google:<model>
   OPENAI_API_KEY=...   # Set only the provider you use
   ```

2. Leave `MCDP_AGENT_MODEL` empty to keep the agent off. The rest of the API still works.

3. Set `MCDP_AGENT_RATE_LIMIT_PER_MINUTE` (default `10`) if you need a different agent limit.

Provider SDKs read their own API key. Keys are never put in settings, logs, or API responses.

### How a question runs

1. **The model gets context.** It receives the static schema, skill tools, and bounded history
   from the browser.

2. **The model picks a tool.**
   - **`query_aggregate(spec)` (default):** a structured object. It has a base table, metric,
     group-by dimensions, ANDed filters, date bucket, and limit. The backend turns it into safe
     parameterized SQL.
   - **`run_query_recipe`:** named cohorts. Use it for patient counts, condition, medication, or
     lab cohorts, and the locked first-metformin/HbA1c cohort. It supports
     `breakdown_by` of none, gender, race, ethnicity, or age band.
   - **`get_query_skill(topic)`:** returns the table catalog, SQL rules, recipes, spec guide, and
     verified examples.
   - **`query_clinical_data`:** guarded raw SQL fallback. Use it for OR logic, custom joins, or
     anti-joins.
   - **`query_with_wren(question)`:** optional. If WrenAI is configured, it proposes SQL. That
     SQL still goes through the same guard, k-anonymity check, audit, and read-only runner.

3. **The SQL guard checks the query.** `agent/sql_guard.py` parses it with sqlglot. It accepts
   only one aggregate `SELECT` over the four clinical tables. Rules:
   - Every output needs an alias and a top-level `COUNT(DISTINCT patients.patient_pseudo) AS patient_count`.
   - All non-aggregate outputs must be grouped.
   - Pseudonyms and raw dates cannot be selected or grouped. Internal CTEs may carry
     `patient_pseudo` only for cohort joins.
   - Only `COUNT`, `SUM`, and `AVG` are allowed. No `MIN`, `MAX`, quantiles, or windows.
   - Rejected: file/network functions, table functions, system tables, DDL/DML, unions,
     predicate subqueries, `OFFSET`, and schema-qualified tables.

4. **The runner executes safely.** `agent/sql_runner.py` uses a short-lived read-only DuckDB
   connection. External access and extensions are off. Row, time, and size caps apply. It uses
   the existing `DB_ACCESS_LOCK`.

5. **Privacy is checked on every row.** Every returned row is checked against
   `MCDP_MIN_GROUP_SIZE`. One small row refuses the whole query, with no count, rows, or
   threshold.

6. **Everything is audited.** Each attempt is audited fail-closed as `agent_sql_query`, with
   allowed/denied and a cause. Request-level decisions use `agent_ask`.

7. **The API returns evidence.** You get the model's answer plus server-captured evidence: SQL
   attempted, status, and allowed columns and rows. Refused attempts show a generic reason and
   no numbers. Evidence never comes from what the model claims it ran.

### Optional WrenAI fallback

Set `MCDP_WRENAI_URL` (WrenAI Cloud generate_sql endpoint), `MCDP_WRENAI_PROJECT_ID`, and
`MCDP_WRENAI_API_KEY`.

- The WrenAI project should hold only the schema or semantic model. Ideally it points at a
  schema-only DuckDB source.
- The API sends only the current question, project id, and dialect flag. It never sends rows,
  query results, history, or audit data.
- WrenAI returns proposed DuckDB SQL. It never runs it. The API runs it through
  `sql_guard` → k-anonymity → audit.
- Leave `MCDP_WRENAI_URL` empty to disable it.

### Privacy limits of the agent

- This is aggregate-only k-anonymity for group membership. It is **not** differential privacy.
- `SUM` and `AVG` on a group of at least the minimum size can still reveal information about
  group members. That is why `MIN`/`MAX` and row-returning queries are excluded.
- The model provider receives the question, bounded history, and allowed aggregate results.
  Do not enter PHI.
- Questions, history, SQL, and result rows are not written to `query_audit` or logs.
- The agent SQL tool extends rule R10's "no free SQL" rule with a parser-validated,
  aggregate-only gate.

---

## Data rules and privacy

- **Schemas:** explicit CSV schemas. Headers are checked before any DB work. Row numbers are
  1-based data rows.
- **Dates:** `YYYY-MM-DD` or aware ISO-8601 → UTC calendar `DATE`. Impossible or naive dates are
  rejected.
- **Drugs:** trim, lowercase, collapse whitespace. A standalone `metformin` token sets
  `is_metformin`. The RxNorm code is kept.
- **Units:** one canonical unit per registered numeric LOINC (112 codes). HbA1c `4548-4` must be
  `%`. Unknown or non-lab codes are allowed.
- **Duplicates and references:** exact duplicates are removed and logged. Unknown patient
  references are rejected. A DB foreign-key guard backs this up.
- **PHI:** raw names, addresses, IDs, payer IDs, and other PHI are dropped by allowlist.
- **Pseudonyms:** patient and encounter IDs become stable HMAC-SHA256 pseudonyms (`PAT-...`,
  `ENC-...`). There is no pseudonym map.
- **Issues:** every reject or removal goes in `ingest_issues` with a static reason and a hashed
  `row_ref`. No raw cell values appear in issues, logs, or API output.

**Full-folder result:** 1,891,032 rows read = 1,874,997 accepted + 14,680 rejected
(`unit_mismatch`) + 1,355 duplicates removed. About 41 s, about 489 MB peak RSS.

For the full rule matrix, natural keys, canonical-unit decisions, inference limits, and
acceptance evidence, see `docs/DESIGN.md`. For requirements and the phase plan, see
`docs/PRODUCT_REQUIREMENTS.md` and `docs/PLAN.md`.

---

## Project layout

```text
api/app/
  config.py             MCDP_* settings; secrets hidden from repr
  main.py               FastAPI app, /health, lifespan DB check, process lock
  core/                 db, errors, logging, rest, timeutil (stdlib + duckdb only)
  normalization/        pure clinical rules: dates, drugs, units, blanks, duplicates, patients
  privacy/              HMAC pseudonyms, PHI allowlist, row hash, k-anonymity, audit, date shift
  ingestion/            CSV reader, DuckDB repo, pipeline, report, CLI
  query_api/            whitelisted aggregate, research, ingest/quality reports, router
  agent/                Pydantic AI agent, query skill and recipes, guarded SQL tool
  static/               self-contained console UI (HTML/CSS/JS) served at /ui/
db/schema/              DuckDB DDL: clinical tables + ingest/audit tables
scripts/                pipeline.sh, api.sh, demo.sh, quality.sh, setup-dev.sh
api/tests/              pytest suites + synthetic valid/bad fixtures
docs/                   Obsidian vault (start at docs/Home.md)
```

Imports flow one way. `core` imports no pillar. `normalization` and `privacy` are leaves and
import only `core`. `ingestion` may import `normalization`, `privacy`, and `core`. `query_api`
and `agent` may import `privacy` and `core`. `main` wires `config` and the public routers.
import-linter enforces these rules. See `docs/DESIGN.md` and `docs/PLAN.md`.

---

## Testing and code quality

```bash
./scripts/setup-dev.sh
./scripts/quality.sh
```

`quality.sh` runs:

- **pytest** — tests
- **pylint** — duplication check (`.pylintrc`, `duplicate-code`)
- **radon** — cyclomatic complexity (max ≤ 10 enforced, target 0 B)
- **vulture** — dead code (gate at confidence 80, phase review at 60)
- **import-linter** — forbidden import contracts (`.importlinter`)

Latest metrics and per-phase history are in `docs/CODE_QUALITY.md`. CI runs the same gate plus
synthetic valid/bad ingestion smoke tests on Python 3.12. See
`.github/workflows/quality.yml`.

---

## Docker (API only)

Docker is optional. The container is API-only and mounts `./data` at `/srv/data`.

1. Build the DB on the host first:

   ```bash
   ./scripts/pipeline.sh --data data/coherent-clinical-data-csv
   ```

2. Start the container:

   ```bash
   MCDP_UID=$(id -u) MCDP_GID=$(id -g) docker compose up -d --build
   ```

3. Check it:

   ```bash
   curl -s http://localhost:18080/health
   ```

The API needs write access to `data/` for `<db>.lock` and the short `query_audit` write/WAL.
The compose file defaults to UID/GID `10001`. Either:

- set `MCDP_UID` and `MCDP_GID` to your host IDs (as above), or
- run `chown -R 10001:10001 data/`.

Run one API process or worker only. The file lock is single-host and not a distributed lock.
Local `.env` files are not baked into the image.

---

## Notes

- No real patient data. Only the synthetic Coherent Data Set and synthetic test fixtures.
- `.env` and `data/` are gitignored. The large `*.zip` archive is ignored too.
- `scripts/skel-*.sh` and `.skel.json` are optional dev-only scaffold metadata. They are not
  part of the runtime or the quality gate.
