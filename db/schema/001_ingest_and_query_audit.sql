-- DuckDB audit and ingest metadata tables.
-- Never store raw names, addresses, IDs, secrets or raw rejected rows here.

CREATE SEQUENCE IF NOT EXISTS ingest_issues_id_seq START 1;

CREATE TABLE IF NOT EXISTS ingest_issues (
    id          BIGINT      PRIMARY KEY DEFAULT nextval('ingest_issues_id_seq'),
    "at"        TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP,
    source_file VARCHAR     NOT NULL,
    row_number  INTEGER,
    rule        VARCHAR     NOT NULL,
    reason      VARCHAR     NOT NULL,
    action      VARCHAR     NOT NULL CHECK (action IN ('rejected', 'removed', 'normalized')),
    row_ref     VARCHAR
);

CREATE SEQUENCE IF NOT EXISTS query_audit_id_seq START 1;

CREATE TABLE IF NOT EXISTS query_audit (
    id      BIGINT    PRIMARY KEY DEFAULT nextval('query_audit_id_seq'),
    "at"    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    action  VARCHAR   NOT NULL,
    result  VARCHAR   NOT NULL CHECK (result IN ('allowed', 'denied')),
    cause   VARCHAR,
    details JSON      NOT NULL DEFAULT '{}'
);

CREATE SEQUENCE IF NOT EXISTS ingest_runs_id_seq START 1;

CREATE TABLE IF NOT EXISTS ingest_runs (
    id           BIGINT    PRIMARY KEY DEFAULT nextval('ingest_runs_id_seq'),
    ran_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    source_files JSON      NOT NULL,
    totals       JSON      NOT NULL,
    rule_counts  JSON      NOT NULL
);
