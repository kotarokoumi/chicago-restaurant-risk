CREATE SCHEMA IF NOT EXISTS clean;

CREATE OR REPLACE TABLE clean.violation_categories (
    min_number INTEGER,
    max_number INTEGER,
    category   VARCHAR
);

INSERT INTO clean.violation_categories VALUES
    (1,  2,  'Management & certification'),
    (3,  7,  'Employee health'),
    (8,  10, 'Handwashing & hygiene'),
    (11, 14, 'Food source & condition'),
    (15, 17, 'Food protection'),
    (18, 24, 'Temperature control'),
    (25, 29, 'Special requirements & chemicals'),
    (30, 31, 'Food source & condition'),
    (32, 32, 'Special requirements & chemicals'),
    (33, 36, 'Temperature control'),
    (37, 37, 'Food labeling'),
    (38, 38, 'Pests'),
    (39, 46, 'Food handling practices'),
    (47, 49, 'Equipment & surfaces'),
    (50, 56, 'Plumbing & facilities'),
    (57, 58, 'Staff training'),
    (59, 60, 'Uncorrected prior violations'),
    (61, 64, 'Administrative')