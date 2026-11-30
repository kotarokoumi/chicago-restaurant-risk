CREATE OR REPLACE TABLE clean.violations AS
WITH split AS (
    SELECT
        inspection_id,
        UNNEST(string_split(violations, '|')) AS violation_raw
    FROM clean.inspections
    WHERE has_violations
),
parsed AS (
    SELECT
        inspection_id,
        TRY_CAST(regexp_extract(TRIM(violation_raw), '^(\d+)\.', 1) AS INTEGER) AS violation_number,
        NULLIF(TRIM(regexp_extract(TRIM(violation_raw), '(?s)^\d+\.\s*(.*?)\s*(?:- Comments:|$)', 1)), '') AS violation_description,
        NULLIF(TRIM(regexp_extract(TRIM(violation_raw), '(?s)- Comments:\s*(.*)$', 1)), '') AS comments
    FROM split
    WHERE TRIM(violation_raw) <> ''
)
SELECT
    p.*,
    COALESCE(UPPER(p.comments) LIKE '%PRIORITY VIOLATION%', FALSE)            AS is_priority,
    COALESCE(UPPER(p.comments) LIKE '%PRIORITY FOUNDATION VIOLATION%', FALSE) AS is_priority_foundation,
    c.category
FROM parsed p
LEFT JOIN clean.violation_categories c
    ON p.violation_number BETWEEN c.min_number AND c.max_number