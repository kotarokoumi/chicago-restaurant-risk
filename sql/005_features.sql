CREATE SCHEMA IF NOT EXISTS features;

-- Every real restaurant inspection, with its violation counts attached
CREATE OR REPLACE TABLE features.inspection_history AS
WITH v AS (
    SELECT
        inspection_id,
        COUNT(*)                                                          AS n_violations,
        COUNT(*) FILTER (WHERE is_priority)                               AS n_priority,
        COUNT(*) FILTER (WHERE is_priority_foundation)                    AS n_priority_foundation,
        COUNT(*) FILTER (WHERE category = 'Pests')                        AS n_pests,
        COUNT(*) FILTER (WHERE category = 'Temperature control')          AS n_temperature,
        COUNT(*) FILTER (WHERE category = 'Handwashing & hygiene')        AS n_handwashing,
        COUNT(*) FILTER (WHERE category = 'Uncorrected prior violations') AS n_uncorrected
    FROM clean.violations
    GROUP BY inspection_id
)
SELECT
    i.inspection_id,
    i.license_id,
    i.inspection_date,
    i.inspection_type,
    i.result,
    i.is_fail,
    i.risk_level,
    COALESCE(v.n_violations, 0)          AS n_violations,
    COALESCE(v.n_priority, 0)            AS n_priority,
    COALESCE(v.n_priority_foundation, 0) AS n_priority_foundation,
    COALESCE(v.n_pests, 0)               AS n_pests,
    COALESCE(v.n_temperature, 0)         AS n_temperature,
    COALESCE(v.n_handwashing, 0)         AS n_handwashing,
    COALESCE(v.n_uncorrected, 0)         AS n_uncorrected
FROM clean.inspections i
LEFT JOIN v ON v.inspection_id = i.inspection_id
WHERE i.is_restaurant
  AND i.has_valid_license
  AND NOT i.is_duplicate
  AND i.is_outcome;

-- One row per routine (Canvass) inspection, with features from PRIOR history only
CREATE OR REPLACE TABLE features.training_examples AS
WITH targets AS (
    SELECT inspection_id, license_id, inspection_date, risk_level, is_fail
    FROM features.inspection_history
    WHERE inspection_type = 'Canvass'
),
hist AS (
    SELECT
        t.inspection_id,
        COUNT(*)                                                       AS n_prior_inspections,
        COUNT(*) FILTER (WHERE h.inspection_type = 'Canvass')          AS n_prior_canvass,
        COUNT(*) FILTER (WHERE h.is_fail)                              AS n_prior_fails,
        COUNT(*) FILTER (WHERE h.result = 'Pass w/ Conditions')        AS n_prior_pass_conditions,
        COUNT(*) FILTER (WHERE h.inspection_type = 'Complaint')        AS n_prior_complaints,
        COUNT(*) FILTER (WHERE h.inspection_type = 'Re-Inspection')    AS n_prior_reinspections,
        COUNT(*) FILTER (WHERE h.inspection_type = 'Food Poisoning')   AS n_prior_food_poisoning,
        COUNT(*) FILTER (WHERE h.is_fail
                         AND h.inspection_date >= t.inspection_date - INTERVAL 365 DAY) AS n_fails_last_365d,
        COUNT(*) FILTER (WHERE h.inspection_type = 'Complaint'
                         AND h.inspection_date >= t.inspection_date - INTERVAL 365 DAY) AS n_complaints_last_365d,
        AVG(h.n_violations)                                            AS avg_prior_violations,
        SUM(h.n_priority)                                              AS n_prior_priority,
        SUM(h.n_priority_foundation)                                   AS n_prior_priority_foundation,
        SUM(h.n_pests)                                                 AS n_prior_pest_violations,
        SUM(h.n_temperature)                                           AS n_prior_temperature_violations,
        SUM(h.n_handwashing)                                           AS n_prior_handwashing_violations,
        SUM(h.n_uncorrected)                                           AS n_prior_uncorrected_violations,
        arg_max(h.result, h.inspection_date)                           AS last_result,
        arg_max(h.n_violations, h.inspection_date)                     AS last_n_violations,
        arg_max(h.result, h.inspection_date)
            FILTER (WHERE h.inspection_type = 'Canvass')               AS last_canvass_result,
        arg_max(h.n_violations, h.inspection_date)
            FILTER (WHERE h.inspection_type = 'Canvass')               AS last_canvass_n_violations,
        MAX(h.inspection_date)                                         AS last_inspection_date,
        MAX(h.inspection_date)                                         AS last_inspection_date,
        MIN(h.inspection_date)                                         AS first_inspection_date,
        MAX(h.inspection_date) FILTER (WHERE h.is_fail)                AS last_fail_date
    FROM targets t
    JOIN features.inspection_history h
      ON h.license_id = t.license_id
     AND h.inspection_date < t.inspection_date      -- THE LEAKAGE GUARD
    GROUP BY t.inspection_id
)
SELECT
    t.inspection_id,
    t.license_id,
    t.inspection_date,
    CASE
        WHEN year(t.inspection_date) <= 2023 THEN 'train'
        WHEN year(t.inspection_date) = 2024  THEN 'validate'
        WHEN year(t.inspection_date) = 2025  THEN 'test'
        ELSE 'holdout'
    END                                                                AS split,

    -- Context
    t.risk_level,
    month(t.inspection_date)                                           AS inspection_month,

    -- Track record
    h.n_prior_inspections,
    h.n_prior_canvass,
    h.n_prior_fails,
    h.n_prior_pass_conditions,
    h.n_prior_fails / h.n_prior_inspections                            AS prior_fail_rate,

    -- Most recent visit
    CAST(h.last_result = 'Fail' AS INTEGER)                            AS last_result_fail,
    CAST(h.last_result = 'Pass w/ Conditions' AS INTEGER)              AS last_result_pass_conditions,
    h.last_n_violations,
    COALESCE(CAST(h.last_canvass_result = 'Fail' AS INTEGER), 0)                  AS last_canvass_fail,
    COALESCE(CAST(h.last_canvass_result = 'Pass w/ Conditions' AS INTEGER), 0)    AS last_canvass_pass_conditions,
    h.last_canvass_n_violations,

    -- Timing
    date_diff('day', h.last_inspection_date, t.inspection_date)        AS days_since_last_inspection,
    date_diff('day', h.first_inspection_date, t.inspection_date)       AS days_since_first_inspection,
    date_diff('day', h.last_fail_date, t.inspection_date)              AS days_since_last_fail,
    CAST(h.n_prior_fails = 0 AS INTEGER)                               AS never_failed,

    -- Warning signs
    h.n_prior_complaints,
    h.n_prior_reinspections,
    h.n_prior_food_poisoning,
    h.n_fails_last_365d,
    h.n_complaints_last_365d,

    -- Violation history
    h.avg_prior_violations,
    h.n_prior_priority,
    h.n_prior_priority_foundation,
    h.n_prior_pest_violations,
    h.n_prior_temperature_violations,
    h.n_prior_handwashing_violations,
    h.n_prior_uncorrected_violations,

    -- Label
    CAST(t.is_fail AS INTEGER)                                         AS label
FROM targets t
JOIN hist h ON h.inspection_id = t.inspection_id