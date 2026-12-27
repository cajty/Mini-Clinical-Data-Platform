# Mini Clinical Data Platform

Starter scaffold for the Mini Clinical Data Platform challenge.

Reusable foundation adapted from the HK 2026 project:

- small layered Python/FastAPI app (`routes -> gateway -> hot_database -> core`)
- strict env-based settings, safe logging, stable HMAC fake IDs, UTC helpers
- Postgres connection pool + SQL migrations
- row-level ingest issue ledger and query audit table (SQL seed)
- code-quality gate: pytest, pylint (duplication), radon, vulture, import-linter

This scaffold does **not** contain the clinical pipeline yet. Add the four CSV loaders,
normalization rules, rejection report, and aggregate query API next.

## Structure

```text
api/app/
  config.py              env settings, secrets hidden from repr
  main.py                FastAPI assembly
  core/                   shared helpers only used by 2+ modules
    db.py                async Postgres pool + query/transaction helpers
    errors.py            AppError + explicit cause/status response
    logging.py           safe structured logger, redacts identifiers/secrets
    pseudonym.py         stable HMAC-SHA256 fake IDs
    rest.py              HTTP response helpers
    timeutil.py          UTC clock + ISO-8601 parsing
  routes/                thin HTTP only
  services/gateway/      business rules (add normalization/query logic here)
  services/hot_database/ SQL repositories (add repos here)
api/tests/               unit/route tests
db/migrations/           numbered SQL migrations
docs/                    Obsidian vault (open docs/ as vault, start at docs/Home.md)
scripts/                 dev setup and quality gate
```

## Quick start

```bash
cp .env.example .env             # local settings only; never commit .env
./scripts/setup-dev.sh           # creates .venv with runtime + dev tools
./scripts/quality.sh             # pytest + pylint + radon + vulture + import-linter

docker compose up -d --build     # postgres + api on localhost:18080
curl -s http://localhost:18080/health
```

Run migrations automatically through the Postgres init mount in `docker-compose.yml`.
For a clean reset: `docker compose down -v && docker compose up -d --build`.

## Dev-only: codeSkeleton aid

`.skel.json` holds a lightweight structure contract (layers, invariants, file roles)
for AI coding agents. It is **not** part of `scripts/quality.sh`, runtime
requirements, or submission setup.

```bash
./scripts/skel-dev.sh            # skel check (validate + drift)
./scripts/skel-dev.sh check --no-drift
./scripts/skel-dev.sh graph      # print dependency map
./scripts/skel-generate.sh --dry-run   # preview skeleton files from .skel.json
./scripts/skel-generate.sh             # create missing skeleton files from .skel.json
```

Requires the sibling `../codeSkeleton` build; override with
`SKEL_CLI=/path/to/codeSkeleton/packages/cli/dist/index.js`.
Re-run `skel init --force --lang py --ignore "api/tests/**"` after restructuring
`api/app/` to the 4 pillars, then refill roles/layers/invariants.

## Build order for the challenge

1. Load all four CSVs into Postgres.
2. Insert every rejected/removed row in `ingest_issues` with rule + reason.
3. Normalize date, drug names, lab units, duplicates, blanks, unknown patients.
4. Pseudonymize names/addresses/IDs at ingestion; never store raw identifiers.
5. Add aggregate query routes (`GROUP BY`, `COUNT(DISTINCT patient_pseudo)`).
6. Refuse groups under 10 and log refusal in `query_audit`.
7. Add bad-input tests (wrong unit, impossible date, unknown patient, singling query).
8. Complete `README` rules report, query-inference plan, and `docs/AI_LOG.md`.

## Rules

- No real patient data. Use Coherent Data Set + synthetic test data only.
- No passwords/API keys in submission; `.env` stays untracked.
- Never log or return names, addresses, raw patient IDs or secrets.
- Refuse/suppress small counts; never expose individual records.
