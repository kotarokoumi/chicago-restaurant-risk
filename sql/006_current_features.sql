CREATE OR REPLACE TABLE features.current_features AS
WITH agg AS (
    -- Same definitions as features.training_examples, but using ALL history up to today
    SELECT
        license_id,
        COUNT(*)                                                        AS n_prior_inspections,
        COUNT(*) FILTER (WHERE is_fail)                                 AS n_prior_fails,
        COUNT(*) FILTER (WHERE result = 'Pass w/ Conditions')           AS n_prior_pass_conditions,
        COUNT(*) FILTER (WHERE inspection_type = 'Complaint')           AS n_prior_complaints,
        COUNT(*) FILTER (WHERE is_fail
                         AND inspection_date >= current_date - INTERVAL 365 DAY) AS n_fails_last_365d,
        AVG(n_violations)                                               AS avg_prior_violations,
        SUM(n_pests)                                                    AS n_prior_pest_violations,
        SUM(n_temperature)                                              AS n_prior_temperature_violations,
        SUM(n_handwashing)                                              AS n_prior_handwashing_violations,
        arg_max(result, inspection_date)
            FILTER (WHERE inspection_type = 'Canvass')                  AS last_canvass_result,
        arg_max(n_violations, inspection_date)
            FILTER (WHERE inspection_type = 'Canvass')                  AS last_canvass_n_violations,
        arg_max(risk_level, inspection_date)                            AS risk_level,
        arg_max(result, inspection_date)                                AS last_result,
        MAX(inspection_date)                                            AS last_inspection_date,
        MIN(inspection_date)                                            AS first_inspection_date
    FROM features.inspection_history
    GROUP BY license_id
),
latest_record AS (
    -- Name, address, and whether the latest record says the business closed
    SELECT
        license_id,
        arg_max(dba_name, inspection_date) AS dba_name,
        arg_max(address, inspection_date)  AS address,
        arg_max(zip, inspection_date)      AS zip,
        arg_max(result, inspection_date)   AS latest_any_result
    FROM clean.inspections
    WHERE is_restaurant AND has_valid_license AND NOT is_duplicate
    GROUP BY license_id
),
top_category AS (
    SELECT h.license_id, mode(v.category) AS top_violation_category
    FROM features.inspection_history h
    JOIN clean.violations v ON v.inspection_id = h.inspection_id
    GROUP BY h.license_id
),
canvass_ranked AS (
    SELECT license_id, n_violations,
           ROW_NUMBER() OVER (PARTITION BY license_id ORDER BY inspection_date DESC) AS rn
    FROM features.inspection_history
    WHERE inspection_type = 'Canvass'
),
trend AS (
    SELECT
        license_id,
        COUNT(*)                                     AS n_canvass,
        AVG(n_violations) FILTER (WHERE rn <= 2)     AS recent_avg_violations,
        AVG(n_violations) FILTER (WHERE rn > 2)      AS earlier_avg_violations
    FROM canvass_ranked
    GROUP BY license_id
)
SELECT
    a.license_id,
    l.dba_name,
    l.address,
    l.zip,
    l.latest_any_result,
    COALESCE(l.latest_any_result <> 'Out of Business', TRUE)           AS is_active,
    a.last_inspection_date,
    a.last_result,
    a.n_prior_inspections,
    tc.top_violation_category,
    CASE
        WHEN COALESCE(t.n_canvass, 0) < 3                               THEN 'Insufficient data'
        WHEN t.recent_avg_violations > t.earlier_avg_violations * 1.2  THEN 'Worsening'
        WHEN t.recent_avg_violations < t.earlier_avg_violations * 0.8  THEN 'Improving'
        ELSE 'Stable'
    END                                                                 AS trend,

    -- Model features (identical names and definitions to training)
    a.risk_level,
    date_diff('day', a.first_inspection_date, current_date)            AS days_since_first_inspection,
    date_diff('day', a.last_inspection_date, current_date)             AS days_since_last_inspection,
    month(current_date)                                                 AS inspection_month,
    a.n_prior_fails,
    a.n_prior_pass_conditions,
    COALESCE(CAST(a.last_canvass_result = 'Fail' AS INTEGER), 0)        AS last_canvass_fail,
    a.last_canvass_n_violations,
    a.n_fails_last_365d,
    a.avg_prior_violations,
    a.n_prior_pest_violations,
    a.n_prior_temperature_violations,
    a.n_prior_handwashing_violations,
    a.n_prior_complaints
FROM agg a
LEFT JOIN latest_record l  ON l.license_id = a.license_id
LEFT JOIN top_category tc  ON tc.license_id = a.license_id
LEFT JOIN trend t          ON t.license_id = a.license_id