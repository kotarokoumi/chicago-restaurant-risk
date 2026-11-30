# Chicago Restaurant Risk Intelligence

**Live app → [chicago-restaurant-risk.streamlit.app](https://chicago-restaurant-risk.streamlit.app/)**

A deployed machine learning application that estimates the probability that a Chicago restaurant will **fail its next routine health inspection**, and explains the factors behind each estimate. It is built on an automated data pipeline over public City of Chicago inspection records.

![App screenshot](docs/screenshot-assessment.png)
![App screenshot](docs/screenshot-history.png)

> Estimates are statistical, based on public inspection history. They are not official ratings and do not reflect current conditions at any establishment.

---

## What it does

Search any Chicago restaurant and get:

- **Risk level** (Low / Moderate / Elevated / High) and a **calibrated probability** of failing the next routine inspection
- **Contributing factors**: what raises and lowers this restaurant's risk, using grouped SHAP explanations
- **Peer comparison**: how its risk compares with all active Chicago restaurants
- **Historical assessment**: inspections analyzed, most frequent violation category, and violation trend
- **Full inspection history** since July 2018

---

## Results

Models were selected and calibrated on 2024 data and evaluated on 2025 data. All splits are chronological.

| Model (2025 test set) | ROC AUC | PR AUC | Fail rate in top 10% | Lift |
|---|---|---|---|---|
| Constant baseline | 0.500 | 0.232 | – | 1.0× |
| History rule (prior fail rate) | 0.588 | 0.290 | 33.2% | 1.43× |
| **Logistic regression (calibrated)** | **0.635** | **0.324** | **40.0%** | **1.72×** |

**Risk bands are meaningful.** Actual 2025 fail rates by predicted band:

| Band | Restaurants | Actual fail rate |
|---|---|---|
| Low | 1,642 | 13.2% |
| Moderate | 1,702 | 21.0% |
| Elevated | 2,138 | 28.8% |
| High | 450 | **41.3%** |

High-risk restaurants fail about **3× as often** as low-risk ones. Performance is stable across years (AUC 0.650 in 2024, 0.635 in 2025, 0.646 in 2026 partial), and the model does not overfit (train/validation AUC gap: −0.008).

Inspections are inherently noisy (they depend on the day, the inspector, and conditions history can't capture), so a moderate AUC is expected. The goal is honest, calibrated, well-explained risk ranking that clearly beats simple rules.

---

## Architecture

```mermaid
flowchart LR
    A["Chicago Data Portal<br/>Socrata API"] -->|"extract.py<br/>incremental, retries"| B[("DuckDB<br/>raw layer")]
    B -->|"SQL transforms"| C[("clean.inspections<br/>clean.violations")]
    C -->|"Pandera + quality checks"| D{"Valid?"}
    D -->|"no"| X["Stop: app keeps<br/>last good data"]
    D -->|"yes"| E[("features.training_examples<br/>features.current_features")]
    E -->|"train.py"| F["Logistic regression<br/>+ isotonic calibration"]
    E -->|"export"| G["app_data parquet files"]
    F --> H["Streamlit app<br/>+ grouped SHAP"]
    G --> H
```

| Stage | What happens | Code |
|---|---|---|
| **Extract & load** | Pulls inspections from the Socrata API into DuckDB. Incremental (30-day lookback for late or corrected records), idempotent upserts, transactional, retries with exponential backoff, every run logged | `src/extract.py`, `src/load.py` |
| **Transform** | Typed columns, normalized inspection types, flags (restaurant, real outcome, duplicate), violation text parsed into 510,367 structured violations with categories | `sql/002–004`, `src/transform.py` |
| **Validate** | Hard schema checks (Pandera) stop the pipeline; soft data-quality checks are counted and logged each run | `src/validate.py` |
| **Features** | Leakage-safe historical features computed only from inspections strictly before each target date; a matching "as of today" table for the app | `sql/005–006`, `src/features.py` |
| **Model** | Baselines vs. logistic regression vs. XGBoost, tuned and selected on validation data, isotonically calibrated | `src/train.py` |
| **Explain** | Exact SHAP values (linear model), grouped into six themes | `src/explain.py` |
| **Serve** | Streamlit app reading small parquet exports | `app.py` |
| **Automate** | Weekly GitHub Actions run: pipeline → validation → commit refreshed data → app redeploys | `.github/workflows/refresh.yml` |

---

## Key decisions

**Post-July 2018 data only.** On July 1, 2018, Chicago began enforcing the 2017 FDA Food Code with a new violation checklist, so earlier violation data is not comparable.

**Target: the next *routine* inspection.** 91% of fails are followed by a re-inspection within 30 days (median: 7 days), and those re-inspections usually pass. Predicting "the next inspection of any type" would mostly capture these follow-ups, so the target is restricted to routine (Canvass) inspections. Re-inspections, complaints, and license inspections are used as history, not as targets.

**Establishments tracked by license, not name.** Chains share names across locations (Subway alone has 203 licenses), and 682 licenses appear under multiple name spellings. A new license (e.g., an ownership change) starts a fresh history, so risk reflects the current operator.

**Leakage prevention.** Every feature uses only inspections dated strictly before the target inspection, verified by hand-checking sample restaurants.

**Re-inspections hid the "last result" signal.** A "last result was a fail" feature showed no signal, because the most recent prior result was almost always the re-inspection that followed a fail. Switching to the *last routine inspection* recovered it (32.0% vs. 24.8% fail rate).

**Simplicity over a small accuracy gain.** The initial 29-feature model had counterintuitive coefficients from multicollinearity (e.g., prior complaints appeared to *lower* risk). Pruning to 14 features, one per concept, cost 0.008 validation AUC but made every explanation point in a sensible direction. A further feature was rejected under a pre-set threshold.

**Logistic regression over XGBoost.** Logistic regression matched XGBoost on validation (0.650 vs. 0.647) and is simpler and exactly explainable. Both models plateau near 0.65 AUC even on training data, so the ceiling is the information in the features, not model capacity.

**Calibration for honest percentages.** Training years had a higher fail rate (26.2%) than recent years (~23%). Isotonic calibration on 2024 data corrects this drift, and displayed probabilities are clipped to 2–95% to avoid overstating certainty.

**Grouped explanations.** SHAP contributions are summed into themes (violation history, previous outcomes, recent adverse inspection, complaints, inspection timing, establishment profile), so overlapping features net out and explanations stay stable.

**Weekly, not daily, refresh.** Each refresh commits about 2–3 MB of data. Weekly keeps repository growth manageable without meaningful staleness, since restaurants are inspected about once a year. The model is not retrained automatically: retraining is a deliberate, evaluated step.

**DuckDB over PostgreSQL.** This is an analytical workload (bulk loads, large queries, one writer), so an in-process database keeps the pipeline simple and deployable, with portable SQL if a server database is ever needed.

---

## Data

- **Source:** [City of Chicago Data Portal, Food Inspections](https://data.cityofchicago.org/d/4ijn-s7e5) (dataset `4ijn-s7e5`)
- **Scope:** 146,226 inspections since July 2018, of which 101,784 are restaurant inspections
- **Training examples:** 35,413 routine restaurant inspections with prior history (train 2018–2023: 19,621 · validate 2024: 5,983 · test 2025: 5,932 · holdout 2026: 3,877)
- **Data-quality issues found and monitored:** 722 fails and 808 Pass w/ Conditions with no recorded violations, 82 duplicate records, 364 records with missing or invalid licenses

---

## Limitations

- **Feature ceiling.** History-based features carry limited information. Both model families plateau around 0.65 AUC.
- **History grows with the calendar.** Because data starts in July 2018, count and tenure features are systematically larger in later years. Fixed lookback windows would make features comparable over time.
- **Cold start.** Restaurants with no prior completed inspection cannot be scored.
- **Calibration drift.** 2026 predictions slightly underestimate actual fail rates, so calibration should be refreshed periodically.
- **Duplicated feature logic.** Feature definitions exist in both the training SQL and the "as of today" SQL, and must be kept in sync.
- **Not causal.** Contributing factors describe what the model associates with risk, not what causes failures.

## Future work

- Fixed lookback-window features (e.g., fails in the last 3 years)
- Neighborhood and peer features (e.g., recent fail rates of nearby restaurants)
- Rolling time-based cross-validation for more robust evaluation
- Monitoring dashboard for pipeline health and prediction drift
- FastAPI service exposing predictions via a REST API
- Unit tests for parsing, feature leakage, and training–serving consistency

---

## Tech stack

| Area | Tools |
|---|---|
| Ingestion | Python, Requests, Socrata API |
| Storage & transforms | DuckDB, SQL |
| Validation | Pandera |
| Modeling | scikit-learn, XGBoost |
| Explainability | SHAP |
| App | Streamlit |
| Automation & deployment | GitHub Actions, Streamlit Community Cloud |

---

## Project structure

```
├── .github/workflows/refresh.yml   # weekly automated data refresh
├── app.py                          # Streamlit app
├── app_data/                       # small parquet exports used by the app
├── models/                         # trained model, calibrator, metrics
├── notebooks/                      # exploration, checks, evaluation, explainability (01–06)
├── sql/                            # raw tables, transforms, violation categories, features
├── src/
│   ├── extract.py                  # API client with retries
│   ├── load.py                     # incremental, idempotent loading into DuckDB
│   ├── transform.py                # runs SQL transforms
│   ├── validate.py                 # Pandera schema + data-quality checks
│   ├── features.py                 # builds feature tables, exports app data
│   ├── train.py                    # training, selection, calibration, evaluation
│   ├── explain.py                  # grouped SHAP explanations
│   └── pipeline.py                 # load → transform → validate → features
├── requirements.txt                # app + pipeline dependencies (pinned)
└── requirements-dev.txt            # + notebooks and plotting
```

---

## Running locally

```bash
python -m venv .venv
.venv\Scripts\activate              # Mac/Linux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt

python -m src.pipeline              # fetch data, transform, validate, build features
python -m src.train                 # train, evaluate, and save the model
python -m streamlit run app.py      # launch the app
```

An optional [Socrata app token](https://data.cityofchicago.org/profile/edit/developer_settings) can be set in a `.env` file as `SOCRATA_APP_TOKEN=...` to avoid API throttling.