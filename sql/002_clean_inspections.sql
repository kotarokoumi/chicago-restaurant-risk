CREATE SCHEMA IF NOT EXISTS clean;

CREATE OR REPLACE TABLE clean.inspections AS
WITH typed AS (
    SELECT
        CAST(inspection_id AS BIGINT)                              AS inspection_id,
        TRY_CAST(license_ AS BIGINT)                               AS license_id,
        UPPER(TRIM(dba_name))                                      AS dba_name,
        UPPER(TRIM(aka_name))                                      AS aka_name,
        TRIM(facility_type)                                        AS facility_type,
        TRY_CAST(regexp_extract(risk, 'Risk (\d)', 1) AS INTEGER)  AS risk_level,
        UPPER(TRIM(address))                                       AS address,
        LEFT(TRIM(zip), 5)                                         AS zip,
        CAST(TRY_CAST(inspection_date AS TIMESTAMP) AS DATE)       AS inspection_date,
        TRIM(inspection_type)                                      AS inspection_type_raw,
        TRIM(results)                                              AS result,
        NULLIF(TRIM(violations), '')                               AS violations,
        TRY_CAST(latitude AS DOUBLE)                               AS latitude,
        TRY_CAST(longitude AS DOUBLE)                              AS longitude
    FROM raw.inspections
),
labeled AS (
    SELECT
        *,
        CASE
            WHEN LOWER(inspection_type_raw) LIKE '%re-insp%'
              OR LOWER(inspection_type_raw) LIKE '%reinsp%'    THEN 'Re-Inspection'
            WHEN LOWER(inspection_type_raw) LIKE 'canvas%'     THEN 'Canvass'
            WHEN LOWER(inspection_type_raw) LIKE '%complaint%' THEN 'Complaint'
            WHEN LOWER(inspection_type_raw) LIKE '%poison%'    THEN 'Food Poisoning'
            WHEN LOWER(inspection_type_raw) LIKE 'license%'    THEN 'License'
            WHEN LOWER(inspection_type_raw) = 'non-inspection' THEN 'Non-Inspection'
            ELSE 'Other'
        END                                                        AS inspection_type,
        COALESCE(facility_type = 'Restaurant', FALSE)              AS is_restaurant,
        COALESCE(result IN ('Pass', 'Pass w/ Conditions', 'Fail'), FALSE) AS is_outcome,
        COALESCE(result = 'Fail', FALSE)                           AS is_fail,
        COALESCE(license_id > 0, FALSE)                            AS has_valid_license,
        violations IS NOT NULL                                     AS has_violations
    FROM typed
)
SELECT
    *,
    has_valid_license AND ROW_NUMBER() OVER (
        PARTITION BY license_id, inspection_date, inspection_type, result
        ORDER BY inspection_id
) > 1                                                              AS is_duplicate
FROM labeled