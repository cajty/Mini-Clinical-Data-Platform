-- Pseudonymized clinical tables (DuckDB dialect).
-- Raw identifiers/PHI columns do not exist here; secondary indexes are created
-- by the ingestion pipeline after bulk load.

CREATE TABLE IF NOT EXISTS patients (
    patient_pseudo VARCHAR PRIMARY KEY,
    birth_date     DATE    NOT NULL,
    death_date     DATE,
    gender         VARCHAR,
    race           VARCHAR,
    ethnicity      VARCHAR
);

CREATE SEQUENCE IF NOT EXISTS conditions_condition_id_seq START 1;

CREATE TABLE IF NOT EXISTS conditions (
    condition_id     BIGINT  PRIMARY KEY DEFAULT nextval('conditions_condition_id_seq'),
    patient_pseudo   VARCHAR NOT NULL REFERENCES patients (patient_pseudo),
    encounter_pseudo VARCHAR NOT NULL,
    start_date       DATE    NOT NULL,
    stop_date        DATE,
    code             VARCHAR NOT NULL,
    description      VARCHAR NOT NULL
);

CREATE SEQUENCE IF NOT EXISTS medications_medication_id_seq START 1;

CREATE TABLE IF NOT EXISTS medications (
    medication_id    BIGINT  PRIMARY KEY DEFAULT nextval('medications_medication_id_seq'),
    patient_pseudo   VARCHAR NOT NULL REFERENCES patients (patient_pseudo),
    encounter_pseudo VARCHAR NOT NULL,
    start_date       DATE    NOT NULL,
    stop_date        DATE,
    rxnorm_code      VARCHAR NOT NULL,
    drug_name        VARCHAR NOT NULL,
    is_metformin     BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE SEQUENCE IF NOT EXISTS observations_observation_id_seq START 1;

CREATE TABLE IF NOT EXISTS observations (
    observation_id   BIGINT  PRIMARY KEY DEFAULT nextval('observations_observation_id_seq'),
    patient_pseudo   VARCHAR NOT NULL REFERENCES patients (patient_pseudo),
    encounter_pseudo VARCHAR,
    obs_date         DATE    NOT NULL,
    loinc_code       VARCHAR NOT NULL,
    description      VARCHAR NOT NULL,
    value_num        DOUBLE,
    value_text       VARCHAR,
    unit             VARCHAR,
    CHECK (value_num IS NOT NULL OR value_text IS NOT NULL)
);
