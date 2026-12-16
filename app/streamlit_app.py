"""Mandi Pulse – Streamlit app.

Three views over the exported marts (app/data/*.parquet, written by scripts/export_app_data.py):
  * Kisaan (farmer): pick a mandi + crop, see better-paying mandis nearby, net of transport.
  * Analyst: below-MSP heatmap, price trends, price dispersion.
  * Data Health: capture volume, quarantine, freshness and dbt test results over time.

The app reads marts only – never raw tables.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from health_checks import MAX_CAPTURE_AGE_DAYS, capture_age, latest_test_run  # noqa: E402

DATA_DIR = Path(os.environ.get("MANDI_APP_DATA_DIR", Path(__file__).resolve().parent / "data"))
DEMO = os.environ.get("MANDI_APP_DEMO") == "1"

# Reference palette (dataviz skill): categorical slots in fixed order, blue sequential ramp.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
BLUE_RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
GOOD, CRITICAL, MUTED = "#008a17", "#d03b3b", "#9c9c9c"

st.set_page_config(page_title="Mandi Pulse", page_icon="🌾", layout="wide")


@st.cache_data(ttl=3600)
def load(name: str) -> pd.DataFrame:
    path = DATA_DIR / f"{name}.parquet"
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def style(fig: go.Figure, height: int = 380) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=30, b=10),
        plot_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        hoverlabel=dict(bgcolor="white"),
    )
    fig.update_xaxes(showgrid=False)
    fig.update_layout(bargap=0.45)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.15)", zeroline=False)
    return fig


def empty_state() -> None:
    st.info(
        "No exported data yet. Run the pipeline (`make backfill` or the Airflow DAG), then "
        "`make export` to write `app/data/*.parquet`."
    )


st.title("🌾 Mandi Pulse")
st.caption(
    "Agmarknet mandi prices, captured daily from data.gov.in, cleaned and entity-resolved. "
    "Prices are Rs per quintal."
)
if DEMO:
    st.warning("DEMO MODE: the numbers below come from SYNTHETIC test fixtures, not real data.")

health = load("mart_data_health_daily")
TODAY = datetime.now(ZoneInfo("Asia/Kolkata")).date()
capture = capture_age(health, TODAY)
if not health.empty:
    latest = capture.latest or pd.to_datetime(health["ingest_date"]).max().date()
    st.caption(
        f"Latest daily capture: **{latest}** · {health['ingest_date'].nunique():,} days of history"
    )

farmer_tab, analyst_tab, health_tab, about_tab = st.tabs(
    ["Kisaan view", "Analyst view", "Data health", "About"]
)

# ------------------------------------------------------------------------------- farmer
with farmer_tab:
    nearby = load("mart_nearby_better_price")
    if nearby.empty:
        empty_state()
    else:
        nearby["date"] = pd.to_datetime(nearby["date"]).dt.date
        c1, c2, c3, c4 = st.columns(4)
        state = c1.selectbox("State", sorted(nearby["state_name"].dropna().unique()))
        f1 = nearby[nearby["state_name"] == state]
        district = c2.selectbox("District", sorted(f1["district_name"].dropna().unique()))
        f2 = f1[f1["district_name"] == district]
        market = c3.selectbox("Your mandi", sorted(f2["market"].unique()))
        f3 = f2[f2["market"] == market]
        commodity = c4.selectbox("Crop", sorted(f3["commodity"].unique()))
        rows = f3[f3["commodity"] == commodity].sort_values("date")

        latest = rows.iloc[-1]
        k1, k2, k3 = st.columns(3)
        k1.metric(f"{market} modal price ({latest['date']})", f"Rs {latest['own_modal']:,.0f}")
        k2.metric(
            f"Best nearby: {latest['best_nearby_market']} ({latest['distance_km']:.0f} km)",
            f"Rs {latest['best_nearby_modal']:,.0f}",
        )
        gain = latest["net_gain"]
        k3.metric(
            "Net gain after transport",
            f"Rs {gain:,.0f} / qtl",
            delta="better nearby" if gain > 0 else "stay – your mandi is best",
            delta_color="normal" if gain > 0 else "off",
        )
        st.caption(
            f"Transport cost assumed at Rs {latest['transport_cost_per_qtl_km']} per quintal per "
            f"km within {int(latest['radius_km'])} km (see docs/assumptions.md). Same variety "
            f"({latest['variety']}) and grade ({latest['grade']}) only."
        )
        gap = latest["best_nearby_modal"] - latest["own_modal"]
        if gap > 0 and latest["distance_km"] > 0:
            st.caption(
                f"Break-even: the trip pays as long as moving one quintal costs less than "
                f"**Rs {gap / latest['distance_km']:,.2f} per km** (a price gap of Rs {gap:,.0f} "
                f"over {latest['distance_km']:.0f} km). Published costs for short farm trips run "
                "from about Rs 0.55 to Rs 3.6 per quintal per km."
            )

        markets = load("dim_market")
        if not markets.empty:
            cur = markets[markets["is_current"]]
            pts = cur[
                cur["market_id_canonical"].isin(
                    [latest["market_id_canonical"], latest["nearby_market_id"]]
                )
            ].copy()
            pts["role"] = pts["market_id_canonical"].map(
                {
                    latest["market_id_canonical"]: "Your mandi",
                    latest["nearby_market_id"]: "Best nearby",
                }
            )
            if len(pts) == 2 and pts["lat"].notna().all():
                fig = px.scatter_map(
                    pts,
                    lat="lat",
                    lon="lon",
                    color="role",
                    hover_name="market_name_canonical",
                    color_discrete_sequence=SERIES,
                    zoom=8,
                    size=[12, 12],
                    size_max=14,
                )
                fig.update_layout(map_style="open-street-map")
                st.plotly_chart(style(fig, 360), width="stretch")

        hist = rows[["date", "own_modal", "best_nearby_modal"]].melt(
            "date", var_name="series", value_name="modal_price"
        )
        hist["series"] = hist["series"].map(
            {"own_modal": market, "best_nearby_modal": "Best nearby mandi"}
        )
        fig = px.line(
            hist,
            x="date",
            y="modal_price",
            color="series",
            markers=True,
            color_discrete_sequence=SERIES,
            labels={"modal_price": "Rs / quintal"},
        )
        fig.update_traces(line_width=2, marker_size=8)
        st.plotly_chart(style(fig), width="stretch")
        with st.expander("Table"):
            st.dataframe(rows, width="stretch", hide_index=True)

# ------------------------------------------------------------------------------ analyst
with analyst_tab:
    msp = load("mart_below_msp")
    st.subheader("Trades below MSP")
    st.caption(
        "Share of mandi trades with modal price below the Minimum Support Price. MSP applies to "
        "Fair Average Quality produce while mandi data covers every quality, so treat this as "
        "an indicator of price stress, not proof of MSP violation."
    )
    if msp.empty:
        empty_state()
    else:
        msp["month"] = pd.to_datetime(msp["month"]).dt.strftime("%Y-%m")
        crop = st.selectbox("Crop", sorted(msp["commodity"].unique()), key="msp_crop")
        m = msp[msp["commodity"] == crop]
        pivot = m.pivot_table(index="state", columns="month", values="pct_below_msp")
        fig = go.Figure(
            go.Heatmap(
                z=pivot.values,
                x=list(pivot.columns),
                y=list(pivot.index),
                colorscale=[[i / (len(BLUE_RAMP) - 1), c] for i, c in enumerate(BLUE_RAMP)],
                zmin=0,
                zmax=100,
                xgap=2,
                ygap=2,
                colorbar=dict(title="% below MSP"),
                hovertemplate="%{y} · %{x}<br>%{z:.1f}% of trades below MSP<extra></extra>",
            )
        )
        fig.update_xaxes(type="category")
        st.plotly_chart(style(fig, 120 + 28 * len(pivot)), width="stretch")
        with st.expander("Table"):
            st.dataframe(m.sort_values(["month", "state"]), width="stretch", hide_index=True)

    st.subheader("Price trend")
    trend = load("price_trend")
    if not trend.empty:
        c1, c2 = st.columns(2)
        crop = c1.selectbox("Crop", sorted(trend["commodity"].unique()), key="trend_crop")
        states = sorted(trend[trend["commodity"] == crop]["state"].unique())
        chosen = c2.multiselect("States (up to 4)", states, default=states[:3], max_selections=4)
        t = trend[(trend["commodity"] == crop) & trend["state"].isin(chosen)]
        # colour follows the state (fixed order of all states), not its position in the selection
        cmap = {s: SERIES[i % len(SERIES)] for i, s in enumerate(states)}
        fig = px.line(
            t.sort_values("date"),
            x="date",
            y="median_modal_price",
            color="state",
            color_discrete_map=cmap,
            labels={"median_modal_price": "median Rs / quintal"},
        )
        fig.update_traces(line_width=2)
        st.plotly_chart(style(fig), width="stretch")

    st.subheader("Price dispersion")
    disp = load("mart_price_dispersion")
    if not disp.empty:
        st.caption(
            "Coefficient of variation of modal prices across mandis of one state on one day. "
            "Higher = mandis are less integrated (bigger gaps a farmer could exploit)."
        )
        latest_day = disp["date"].max()
        d = disp[disp["date"] == latest_day].sort_values("cv_of_modal_price")
        d["label"] = d["commodity"] + " · " + d["state"]
        fig = px.bar(
            d,
            x="cv_of_modal_price",
            y="label",
            orientation="h",
            color_discrete_sequence=SERIES[:1],
            hover_data=["n_markets", "min_modal_price", "max_modal_price"],
            labels={"cv_of_modal_price": "CV of modal price", "label": ""},
        )
        st.plotly_chart(style(fig, 120 + 26 * len(d)), width="stretch")

# ------------------------------------------------------------------------------- health
with health_tab:
    if health.empty:
        empty_state()
    else:
        h = health.sort_values("ingest_date").copy()
        h["ingest_date"] = pd.to_datetime(h["ingest_date"])
        last = h.iloc[-1]
        if capture.stale and not DEMO:
            since = (
                f"No daily capture since {capture.latest} ({capture.age_days} days)."
                if capture.latest
                else "No daily capture has been loaded yet."
            )
            st.error(
                f"{since} The API keeps no history, so each missed day is lost. Capture has "
                "to run from an Indian IP address: check the scheduled task on the capture "
                "machine and its `data/capture.log` (docs/capture_from_india.md)."
            )
        k = st.columns(4)
        k[0].metric(
            "Days since daily capture",
            "–" if capture.age_days is None else capture.age_days,
            help=f"Today ({TODAY}, IST) minus the newest daily capture; "
            f"more than {MAX_CAPTURE_AGE_DAYS} means the capture has stopped",
        )
        k[1].metric(
            "Quarantined (latest)",
            f"{int(last['rows_quarantined']):,}",
            help="Rows failing a hard rule; kept in quarantine_prices, never deleted",
        )
        lag = last["freshness_lag_days"]
        k[2].metric(
            "Freshness lag",
            "–" if pd.isna(lag) else f"{int(lag)} days",
            help="Capture date minus newest arrival date in the capture",
        )
        tests = load("dbt_test_results")
        run = latest_test_run(tests)
        k[3].metric(
            "dbt tests failed (latest run)",
            "–" if run is None else run.failed,
            help=None
            if run is None
            else f"Run on {run.run_date}: {run.passed} passed, {run.warned} warned, "
            f"{run.failed} failed or errored, of {run.total}",
        )

        h["source_label"] = (
            h["source"]
            .map({"agmarknet": "daily capture", "backfill_variety": "historical backfill"})
            .fillna(h["source"])
        )
        fig = px.bar(
            h,
            x="ingest_date",
            y="rows_ingested",
            color="source_label",
            color_discrete_sequence=SERIES[:2],
            labels={"rows_ingested": "rows captured", "ingest_date": "", "source_label": ""},
        )
        st.plotly_chart(style(fig, 300), width="stretch")

        fig = px.line(
            h,
            x="ingest_date",
            y="pct_quarantined",
            markers=True,
            color_discrete_sequence=SERIES[1:2],
            labels={"pct_quarantined": "% quarantined", "ingest_date": ""},
        )
        fig.update_traces(line_width=2, marker_size=8)
        st.plotly_chart(style(fig, 260), width="stretch")

        if not tests.empty:
            tests = tests.copy()
            tests["run_date"] = pd.to_datetime(tests["run_date"]).dt.strftime("%Y-%m-%d")
            agg = tests.groupby(["run_date", "status"]).size().reset_index(name="n")
            fig = px.bar(
                agg,
                x="run_date",
                y="n",
                color="status",
                color_discrete_map={
                    "pass": GOOD,
                    "warn": "#f2a600",
                    "fail": CRITICAL,
                    "error": CRITICAL,
                },
                labels={"n": "dbt tests", "run_date": ""},
            )
            fig.update_xaxes(type="category")
            st.plotly_chart(style(fig, 260), width="stretch")
        with st.expander("Table"):
            st.dataframe(h, width="stretch", hide_index=True)

# -------------------------------------------------------------------------------- about
with about_tab:
    st.markdown(
        """
**What this is.** The data.gov.in *Current Daily Price* API only serves the current window,
so a scheduled job on a machine in India captures it every day (the API refuses foreign IP
addresses) and this project builds the history the API does not keep; almost three years
before the first capture were backfilled from the historical resource. A dbt + DuckDB
warehouse cleans it, an entity-resolution step merges spelling variants of the same mandi,
and the marts behind this app answer three questions:
where nearby could a farmer sell for more, how often do crops trade below MSP, and how
healthy is the data.

**Sources & attribution.** Agmarknet / Directorate of Marketing & Inspection via
[data.gov.in](https://data.gov.in) (Government Open Data License – India). Map tiles and
geocoding © OpenStreetMap contributors. MSP from CACP / PIB releases.
"""
    )
