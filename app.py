import pandas as pd
import streamlit as st

from src.explain import RiskExplainer

st.set_page_config(page_title="Chicago Restaurant Risk Intelligence", page_icon="🍽️", layout="centered")


@st.cache_resource
def load_explainer():
    return RiskExplainer("models/model.joblib")


@st.cache_data
def load_data():
    current = pd.read_parquet("app_data/current_features.parquet")
    history = pd.read_parquet("app_data/inspection_history.parquet")

    current = (current
            .sort_values(["is_active", "last_inspection_date"], ascending=[False, False])
            .drop_duplicates(subset=["dba_name", "address"], keep="first")
            .reset_index(drop=True))
    current["p"] = load_explainer().predict(current)

    label = current["dba_name"].str.title() + " — " + current["address"].str.title()
    dupes = label.duplicated(keep=False)
    label[dupes] = label[dupes] + " (license " + current.loc[dupes, "license_id"].astype(str) + ")"
    current["label"] = label
    return current, history

def stat(column, label, value):
    column.markdown(
        f"""
        <div style="font-size: 1rem;">{label}</div>
        <div style="font-size: 1.5rem; font-weight: 600; line-height: 1.3;">{value}</div>
        """,
        unsafe_allow_html=True,
    )

explainer = load_explainer()
current, history = load_data()
active_p = current.loc[current["is_active"], "p"]

# ---------- Header and search ----------
st.title("Chicago Restaurant Risk Intelligence")
st.write("Assess historical inspection patterns and estimated future risk.")

choice = st.selectbox(
    "Search restaurant",
    options=sorted(current["label"]),
    index=None,
    placeholder="Search by restaurant name or address...",
)

if choice is None:
    st.info("Select an establishment to generate an assessment.")
    st.caption(f"Data through {current['last_inspection_date'].max():%B %d, %Y}. "
               "Only restaurants with at least one completed inspection since July 2018 are included.")
    st.stop()

row = current.loc[current["label"] == choice].head(1)
r = row.iloc[0]
e = explainer.explain_one(row)

if not r["is_active"]:
    st.warning("The most recent record for this license is **Out of Business**. "
               "This estimate may no longer be relevant.")

# ---------- Risk assessment ----------
st.divider()
st.subheader("Risk assessment")
c1, c2 = st.columns(2)
c1.metric("Risk level", e["band"])
c2.metric("Estimated risk", f"{e['probability']:.0%}")
st.caption("Estimated probability of failing the next routine inspection")

percentile = (active_p < e["probability"]).mean()
st.write(f"Higher estimated risk than **{percentile:.0%}** of active Chicago restaurants.")

# ---------- Contributing factors ----------
st.subheader("Primary contributing factors")
up, down = st.columns(2)

up.markdown("**Raising risk**")
for f in e["increasing"] or [{"text": "No major risk-increasing factors"}]:
    up.markdown(f"- {f['text']}")

down.markdown("**Lowering risk**")
for f in e["decreasing"] or [{"text": "No major risk-lowering factors"}]:
    down.markdown(f"- {f['text']}")

# ---------- Historical assessment ----------
st.subheader("Historical assessment")
h1, h2, h3 = st.columns(3)
stat(h1, "Inspection records analyzed", int(r["n_prior_inspections"]))
stat(h2, "Most frequent violation category",
     r["top_violation_category"] if pd.notna(r["top_violation_category"]) else "None recorded")
stat(h3, "Historical trend", r["trend"])

st.caption(f"Most recent inspection: {r['last_result']} on {r['last_inspection_date']:%B %d, %Y}")

st.subheader("Inspection history")
h = (history[history["license_id"] == r["license_id"]]
     .sort_values("inspection_date", ascending=False)
     .rename(columns={"inspection_date": "Date", "inspection_type": "Type",
                      "result": "Result", "n_violations": "Violations"}))
st.dataframe(h[["Date", "Type", "Result", "Violations"]], hide_index=True)

# ---------- Footer ----------
st.divider()
st.caption(
    "Estimates are based on public City of Chicago inspection records and a statistical model. "
    "They are not official ratings and do not reflect current conditions at any establishment. "
    f"Data through {current['last_inspection_date'].max():%B %d, %Y}."
)