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
db/schema/                  DuckDB DDL: clinical tables + ingest/audit tables
scripts/                    pipeline.sh, api.sh, demo.sh, quality.sh, setup-dev.sh
api/tests/                  pytest suites + synthetic valid/bad fixtures
docs/                       Obsidian vault (start at docs/Home.md)
```

Dependency direction is enforced by import-linter: `core` imports no pillar; `normalization` and
`privacy` are leaves importing only `core`; `ingestion` may import `normalization`, `privacy`,
`core`; `query_api` may import `privacy`, `core`; `main` imports only `config` and
`query_api.router`. See `docs/DESIGN.md` and `docs/PLAN.md`.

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

Stop the API before running the pipeline again: the pipeline owns the DB writer lock and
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
`MCDP_RATE_LIMIT_PER_MINUTE=60`. `MCDP_HMAC_KEY` is required by the pipeline; it is never
accepted as a CLI argument or printed. For `demo.sh`, `MCDP_DEMO_PORT` overrides the demo API
port (default `18081`).

## API

All query endpoints are aggregate-only and sync `def` routes (DuckDB runs in FastAPI's
threadpool). Query decisions are written fail-closed to `query_audit` with whitelisted metadata
only (`endpoint`, `group_by`, `filter_keys`, `min_group_size`).

| Method | Path | Result |
|---|---|---|
| GET | `/health` | `{"status":"ok"}` |
| POST | `/api/v1/queries/aggregate` | `{"group_by": "...", "rows":[{"key","label","patient_count"}]}`; `group_by` ∈ `diagnosis`/`drug`/`lab`; filters whitelisted per dimension; any cell `< MCDP_MIN_GROUP_SIZE` → whole-query HTTP 403 refusal |
| GET | `/api/v1/queries/metformin-hba1c` | `{"count": N}` or HTTP 403 refusal body `{"error":"privacy_refusal","reason":"count below minimum group size"}` |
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
