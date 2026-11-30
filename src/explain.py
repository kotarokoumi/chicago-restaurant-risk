from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import shap

DEFAULT_ARTIFACT = Path("models/model.joblib")
MIN_CONTRIBUTION = 0.02   # ignore tiny effects (in log-odds) so the app only lists meaningful factors

FEATURE_GROUPS = {
    "avg_prior_violations": "Violation history",
    "n_prior_pest_violations": "Violation history",
    "n_prior_temperature_violations": "Violation history",
    "n_prior_handwashing_violations": "Violation history",
    "n_prior_fails": "Previous inspection outcomes",
    "n_prior_pass_conditions": "Previous inspection outcomes",
    "last_canvass_fail": "Recent adverse inspection",
    "last_canvass_n_violations": "Recent adverse inspection",
    "n_fails_last_365d": "Recent adverse inspection",
    "n_prior_complaints": "Complaint history",
    "days_since_last_inspection": "Inspection timing",
    "inspection_month": "Inspection timing",
    "risk_level": "Establishment profile",
    "days_since_first_inspection": "Establishment profile",
}

# (text when the group raises risk, text when it lowers risk)
FACTOR_TEXT = {
    "Violation history": ("Multiple historical violations", "Few historical violations"),
    "Previous inspection outcomes": ("Previous inspection outcomes", "Strong past inspection record"),
    "Recent adverse inspection": ("Recent adverse inspection", "Clean recent inspection"),
    "Complaint history": ("Complaint history", "Few or no complaints"),
    "Inspection timing": ("Long time since last inspection", "Recently inspected"),
    "Establishment profile": ("Establishment risk profile", "Established, lower-risk profile"),
}


class RiskExplainer:
    """Loads the trained model and explains its predictions with grouped SHAP values."""

    def __init__(self, artifact_path=DEFAULT_ARTIFACT):
        art = joblib.load(artifact_path)
        self.model = art["model"]
        self.calibrator = art["calibrator"]
        self.features = art["features"]
        self.bands = art["risk_bands"]
        self.band_labels = art["band_labels"]
        background = art["background"][self.features].astype(float)

        self.is_linear = not hasattr(self.model, "feature_importances_")
        if self.is_linear:
            self.prep = self.model[:-1]   # imputer + scaler
            self.explainer = shap.LinearExplainer(self.model[-1], self.prep.transform(background))
        else:
            self.prep = None
            self.explainer = shap.TreeExplainer(self.model, background)

    def _prepare(self, X: pd.DataFrame):
        X = X[self.features].astype(float)
        return self.prep.transform(X) if self.prep is not None else X

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        """Calibrated fail probability."""
        raw = self.model.predict_proba(X[self.features].astype(float))[:, 1]
        return np.clip(self.calibrator.predict(raw), 0.02, 0.95)

    def band(self, p) -> np.ndarray:
        return pd.cut(np.atleast_1d(p), self.bands, labels=self.band_labels,
                      include_lowest=True).astype(str)

    def shap_values(self, X: pd.DataFrame) -> pd.DataFrame:
        """Per-feature contributions, in log-odds, relative to the background sample."""
        sv = self.explainer.shap_values(self._prepare(X))
        return pd.DataFrame(np.asarray(sv), columns=self.features, index=X.index)

    def grouped_shap(self, X: pd.DataFrame) -> pd.DataFrame:
        """Contributions summed into themes."""
        sv = self.shap_values(X)
        return sv.T.groupby(lambda f: FEATURE_GROUPS.get(f, "Other")).sum().T

    def explain_one(self, row: pd.DataFrame, top_n: int = 4) -> dict:
        """Probability, risk band, and the main factors for a single restaurant (one-row DataFrame)."""
        p = float(self.predict(row)[0])
        grouped = self.grouped_shap(row).iloc[0]

        factors = []
        for group, value in grouped.items():
            if abs(value) < MIN_CONTRIBUTION:
                continue
            raises_text, lowers_text = FACTOR_TEXT.get(group, (group, group))
            factors.append({
                "group": group,
                "contribution": float(value),
                "direction": "raises" if value > 0 else "lowers",
                "text": raises_text if value > 0 else lowers_text,
            })

        increasing = sorted([f for f in factors if f["direction"] == "raises"],
                            key=lambda f: -f["contribution"])[:top_n]
        decreasing = sorted([f for f in factors if f["direction"] == "lowers"],
                            key=lambda f: f["contribution"])[:top_n]

        return {"probability": p, "band": self.band(p)[0],
                "increasing": increasing, "decreasing": decreasing}