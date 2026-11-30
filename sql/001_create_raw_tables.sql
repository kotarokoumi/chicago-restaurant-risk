CREATE SCHEMA IF NOT EXISTS raw;

-- One row per inspection, stored exactly as received from the API
CREATE TABLE IF NOT EXISTS raw.inspections (
    inspection_id   VARCHAR PRIMARY KEY,
    dba_name        VARCHAR,
    aka_name        VARCHAR,
    license_        VARCHAR,
    facility_type   VARCHAR,
    risk            VARCHAR,
    address         VARCHAR,
    city            VARCHAR,
    state           VARCHAR,
    zip             VARCHAR,
    inspection_date VARCHAR,
    inspection_type VARCHAR,
    results         VARCHAR,
    violations      VARCHAR,
    latitude        VARCHAR,
    longitude       VARCHAR,
    _loaded_at      TIMESTAMPTZ DEFAULT current_timestamp
);

-- Log of every pipeline run (used for monitoring later)
CREATE SEQUENCE IF NOT EXISTS raw.run_id_seq;

CREATE TABLE IF NOT EXISTS raw.ingestion_runs (
    run_id          INTEGER PRIMARY KEY DEFAULT nextval('raw.run_id_seq'),
    started_at      TIMESTAMPTZ NOT NULL,
    finished_at     TIMESTAMPTZ DEFAULT current_timestamp,
    start_date      DATE,
    rows_fetched    INTEGER,
    rows_inserted   INTEGER,
    rows_updated    INTEGER,
    status          VARCHAR NOT NULL,
    error_message   VARCHAR
);