import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from src.db import get_connection

MODEL_DIR = Path("models")
PRED_FILE = Path("data/processed/predictions.parquet")
RISK_BANDS = [0.0, 0.15, 0.25, 0.40, 1.0]
BAND_LABELS = ["Low", "Moderate", "Elevated", "High"]

FEATURES = [
    # Establishment profile
    "risk_level", "days_since_first_inspection", "days_since_last_inspection", "inspection_month",
    # Previous inspection outcomes
    "n_prior_fails", "n_prior_pass_conditions",
    # Recent adverse inspection
    "last_canvass_fail", "last_canvass_n_violations", "n_fails_last_365d",
    # Violation history
    "avg_prior_violations", "n_prior_pest_violations",
    "n_prior_temperature_violations", "n_prior_handwashing_violations",
    # Complaints
    "n_prior_complaints",
]


def load_data() -> pd.DataFrame:
    con = get_connection(read_only=True)
    try:
        return con.execute("SELECT * FROM features.training_examples").df()
    finally:
        con.close()


def evaluate(y: np.ndarray, p: np.ndarray) -> dict:
    """Ranking, calibration, and practical metrics for one set of predictions."""
    top = np.argsort(-p)[: max(1, int(len(p) * 0.10))]
    base_rate = y.mean()
    return {
        "roc_auc": roc_auc_score(y, p),
        "pr_auc": average_precision_score(y, p),
        "brier": brier_score_loss(y, p),
        "log_loss": log_loss(y, np.clip(p, 1e-6, 1 - 1e-6)),
        "top10_fail_rate": y[top].mean(),
        "top10_lift": y[top].mean() / base_rate,
        "mean_predicted": p.mean(),
        "actual_fail_rate": base_rate,
    }


def to_floats(obj):
    """Make numpy numbers JSON-serializable."""
    if isinstance(obj, dict):
        return {k: to_floats(v) for k, v in obj.items()}
    if isinstance(obj, (np.floating, np.integer)):
        return float(obj)
    return obj


def main():
    df = load_data()
    X = {s: df.loc[df["split"] == s, FEATURES].astype(float) for s in ["train", "validate", "test", "holdout"]}
    y = {s: df.loc[df["split"] == s, "label"].to_numpy() for s in X}
    history_rule = {s: df.loc[df["split"] == s, "prior_fail_rate"].fillna(0).to_numpy() for s in X}
    print("Examples per split:", {s: len(y[s]) for s in y})

    # ---------- Baselines ----------
    train_rate = y["train"].mean()
    baselines = {
        "baseline_constant": lambda s: np.full(len(y[s]), train_rate),
        "baseline_history_rule": lambda s: history_rule[s],
    }

    # ---------- Logistic regression (try 4 different C-values, keep the best on validate) ----------
    best_lr, best_lr_auc = None, -1
    for C in [0.01, 0.1, 1.0, 10.0]:
        candidate = make_pipeline(
            SimpleImputer(strategy="median"),
            StandardScaler(),
            LogisticRegression(C=C, max_iter=2000),
        )
        candidate.fit(X["train"], y["train"])
        auc = roc_auc_score(y["validate"], candidate.predict_proba(X["validate"])[:, 1])
        print(f"Logistic regression C={C}: validate AUC={auc:.4f}")
        if auc > best_lr_auc:
            best_lr, best_lr_auc = candidate, auc
    logreg = best_lr

    # ---------- XGBoost (try 3 depths, keep the best on validate) ----------
    best_xgb, best_auc, best_depth = None, -1, None
    for depth in [3, 4, 6]:
        model = XGBClassifier(
            n_estimators=2000, learning_rate=0.03, max_depth=depth,
            subsample=0.8, colsample_bytree=0.8, min_child_weight=5,
            eval_metric="logloss", early_stopping_rounds=100,
            random_state=42, n_jobs=-1,
        )
        model.fit(X["train"], y["train"], eval_set=[(X["validate"], y["validate"])], verbose=False)
        auc = roc_auc_score(y["validate"], model.predict_proba(X["validate"])[:, 1])
        print(f"XGBoost depth={depth}: validate AUC={auc:.4f}, trees used={model.best_iteration + 1}")
        if auc > best_auc:
            best_xgb, best_auc, best_depth = model, auc, depth

    models = {"logistic_regression": logreg, f"xgboost_depth{best_depth}": best_xgb}

    print("\n=== Overfitting check: train vs. validate AUC ===")
    for name, m in models.items():
        train_auc = roc_auc_score(y["train"], m.predict_proba(X["train"])[:, 1])
        val_auc = roc_auc_score(y["validate"], m.predict_proba(X["validate"])[:, 1])
        print(f"{name:<22} train={train_auc:.3f}  validate={val_auc:.3f}  gap={train_auc - val_auc:+.3f}")
    
    # ---------- Evaluate everything on validate and test ----------
    results = {}
    for split in ["validate", "test", "holdout"]:
        results[split] = {name: evaluate(y[split], fn(split)) for name, fn in baselines.items()}
        for name, model in models.items():
            results[split][name] = evaluate(y[split], model.predict_proba(X[split])[:, 1])

    print("\n=== VALIDATE (used for model selection) ===")
    print(pd.DataFrame(results["validate"]).T.round(3).to_string())

    # ---------- Select a model using VALIDATE only ----------
    lr_auc = results["validate"]["logistic_regression"]["roc_auc"]
    xgb_name = f"xgboost_depth{best_depth}"
    xgb_auc = results["validate"][xgb_name]["roc_auc"]
    selected = xgb_name if xgb_auc - lr_auc >= 0.005 else "logistic_regression"
    model = models[selected]
    print(f"\nSelected model: {selected} (validate AUC: LR={lr_auc:.4f}, XGB={xgb_auc:.4f})")

    # ---------- Calibrate on VALIDATE ----------
    p_val_raw = model.predict_proba(X["validate"])[:, 1]
    calibrator = IsotonicRegression(out_of_bounds="clip").fit(p_val_raw, y["validate"])

    for split in ["test", "holdout"]:
        p_raw = model.predict_proba(X[split])[:, 1]
        results[split][f"{selected}_calibrated"] = evaluate(y[split], calibrator.predict(p_raw))

    print("\n=== TEST (final score) ===")
    print(pd.DataFrame(results["test"]).T.round(3).to_string())
    print("\n=== HOLDOUT (2026, partial year) ===")
    print(pd.DataFrame(results["holdout"]).T.round(3).to_string())

    # ---------- Risk bands on TEST ----------
    p_test = calibrator.predict(model.predict_proba(X["test"])[:, 1])
    bands = pd.cut(p_test, RISK_BANDS, labels=BAND_LABELS, include_lowest=True)
    band_table = (pd.DataFrame({"band": bands, "failed": y["test"]})
                  .groupby("band", observed=False)
                  .agg(restaurants=("failed", "size"), actual_fail_rate=("failed", "mean")))
    print("\n=== Risk bands on TEST (calibrated) ===")
    print(band_table.round(3).to_string())

    # ---------- Save artifacts ----------
    MODEL_DIR.mkdir(exist_ok=True)
    PRED_FILE.parent.mkdir(parents=True, exist_ok=True)

    joblib.dump({
        "model": model,
        "calibrator": calibrator,
        "features": FEATURES,
        "model_name": selected,
        "risk_bands": RISK_BANDS,
        "band_labels": BAND_LABELS,
        "background": X["train"].sample(500, random_state=42),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }, MODEL_DIR / "model.joblib")

    with open(MODEL_DIR / "metrics.json", "w") as f:
        json.dump(to_floats({
            "selected_model": selected,
            "xgboost_best_depth": best_depth,
            "results": results,
            "risk_bands_test": band_table.reset_index().to_dict(orient="records"),
        }), f, indent=2, default=str)

    preds = []
    for split in ["validate", "test", "holdout"]:
        part = df.loc[df["split"] == split, ["inspection_id", "license_id", "inspection_date", "split", "label"]].copy()
        part["p_raw"] = model.predict_proba(X[split])[:, 1]
        part["p_calibrated"] = calibrator.predict(part["p_raw"])
        part["p_history_rule"] = history_rule[split]
        preds.append(part)
    pd.concat(preds).to_parquet(PRED_FILE, index=False)

    print(f"\nSaved {MODEL_DIR / 'model.joblib'}, {MODEL_DIR / 'metrics.json'}, {PRED_FILE}")


if __name__ == "__main__":
    main()