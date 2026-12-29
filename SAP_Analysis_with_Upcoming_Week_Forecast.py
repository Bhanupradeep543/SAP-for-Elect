import io
import re
import html
import pandas as pd
import numpy as np
import streamlit as st

from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER

from sklearn.linear_model import LinearRegression, Ridge
from sklearn.ensemble import (
    RandomForestRegressor, ExtraTreesRegressor,
    GradientBoostingRegressor, HistGradientBoostingRegressor
)
from sklearn.metrics import mean_absolute_error, mean_squared_error


st.set_page_config(page_title="NTPC SAP Notifications Analysis", page_icon="📊", layout="wide")
st.title("🏭 NTPC SAP Notifications Analysis")
st.caption("Upload SAP notification extracts from one or more plants for comparative reliability analysis.")

PATTERNS = {
    "Gland Leak": r"gland|galand|GLD",
    "Vibration": r"vibration|vib",
    "Bearing/Coupling": r"sound|bearing|brng|thrust",
    "NRV Passing": r"nrv",
    "Valve Issues": r"valve|vlv|v/v|bfv",
    "Oil Leakage": r"oil",
    "Reverse/Decoupled": r"reverse|decouple",
    "Pipe Leakage": r"pipe|line|hdr|header",
    "Overloading/Tripping": r"overload|OL|O/L|current|curren",
    "Pump Pressure": r"pr low|develop|pressure|devlp",
    "Choking": r"choke",
    "Jamming": r"jam",
}
REQUIRED_COLUMNS = ["Notif.date", "equipment", "Description", "Functional Loc."]


def defect_summary(df):
    return pd.DataFrame([
        {"Defect Category": name,
         "Count": int(df["Description"].str.contains(pattern, case=False, na=False, regex=True).sum())}
        for name, pattern in PATTERNS.items()
    ]).sort_values("Count", ascending=False).reset_index(drop=True)


def yearly_category_data(df, pattern):
    temp = df[df["Description"].str.contains(pattern, case=False, na=False, regex=True)]
    years = sorted(df["Notif.date"].dropna().dt.year.unique())
    return (temp.groupby(temp["Notif.date"].dt.year).size()
            .reindex(years, fill_value=0).rename("Count").reset_index()
            .rename(columns={"Notif.date": "Year"}))



def upcoming_week_forecast_all_equipment(plant_df, lookback_weeks=8):
    """
    Forecast possible notification volume for every equipment item without
    requiring equipment selection. Uses the last 8 complete calendar weeks
    as a transparent short-term baseline. Forecast is a planning indicator,
    not a prediction of confirmed failures.
    """
    valid = plant_df.dropna(subset=["Notif.date"]).copy()
    valid = valid[valid["equipment"].astype(str).str.strip().ne("")]
    if valid.empty:
        return pd.DataFrame(), pd.DataFrame(), None

    latest_date = valid["Notif.date"].max().normalize()
    # Anchor forecast to the next 7-day period after the latest data date.
    forecast_start = latest_date + pd.Timedelta(days=1)
    forecast_end = forecast_start + pd.Timedelta(days=6)

    # Build a continuous weekly series ending in the latest week represented
    # by the data, then use the recent weekly average as the baseline.
    valid["Week"] = valid["Notif.date"].dt.to_period("W-SUN").dt.start_time

    equipment_rows = []
    for equipment, group in valid.groupby("equipment"):
        weekly = group.groupby("Week").size().sort_index()
        if weekly.empty:
            continue

        full_index = pd.date_range(
            weekly.index.min(), weekly.index.max(), freq="W-MON"
        )
        weekly = weekly.reindex(full_index, fill_value=0)

        recent = weekly.tail(lookback_weeks)
        expected = float(recent.mean()) if len(recent) else 0.0
        # Round up only when expected volume is meaningfully above zero;
        # retain decimal expectation in the table for transparency.
        equipment_rows.append({
            "Equipment": str(equipment),
            "Notifications in Last 8 Weeks": int(recent.sum()),
            "Average Notifications / Week": round(expected, 2),
            "Expected Notifications Next 7 Days": round(expected, 2),
            "Forecast Basis": f"Mean of last {len(recent)} calendar weeks"
        })

    equipment_forecast = pd.DataFrame(equipment_rows)
    if not equipment_forecast.empty:
        equipment_forecast = equipment_forecast.sort_values(
            "Expected Notifications Next 7 Days", ascending=False
        ).reset_index(drop=True)

    # Category-level outlook based on all descriptions, also without equipment selection.
    category_rows = []
    for category, pattern in PATTERNS.items():
        category_data = valid[
            valid["Description"].str.contains(pattern, case=False, na=False, regex=True)
        ]
        if category_data.empty:
            expected = 0.0
            recent_total = 0
            weeks_used = 0
        else:
            weekly_cat = category_data.groupby(
                category_data["Notif.date"].dt.to_period("W-SUN").dt.start_time
            ).size().sort_index()
            full_index = pd.date_range(
                weekly_cat.index.min(), weekly_cat.index.max(), freq="W-MON"
            )
            weekly_cat = weekly_cat.reindex(full_index, fill_value=0)
            recent_cat = weekly_cat.tail(lookback_weeks)
            expected = float(recent_cat.mean()) if len(recent_cat) else 0.0
            recent_total = int(recent_cat.sum())
            weeks_used = len(recent_cat)

        category_rows.append({
            "Defect Category": category,
            "Notifications in Recent Weeks": recent_total,
            "Expected Notifications Next 7 Days": round(expected, 2),
            "Forecast Basis": f"Mean of last {weeks_used} calendar weeks"
        })

    category_forecast = pd.DataFrame(category_rows).sort_values(
        "Expected Notifications Next 7 Days", ascending=False
    ).reset_index(drop=True)

    total_expected = (
        float(equipment_forecast["Expected Notifications Next 7 Days"].sum())
        if not equipment_forecast.empty else 0.0
    )
    info = {
        "start": forecast_start,
        "end": forecast_end,
        "total": round(total_expected, 2),
        "data_through": latest_date
    }
    return equipment_forecast, category_forecast, info


def style_table(table):
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#404040")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F2F2")]),
    ]))


def pdf_report(plant_df, plant, forecasts=None, model_results=None):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4),
                            rightMargin=25, leftMargin=25, topMargin=25, bottomMargin=25)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("TitleStyle", parent=styles["Title"],
                                 alignment=TA_CENTER, fontSize=20, spaceAfter=15)
    heading_style = ParagraphStyle("HeadingStyle", parent=styles["Heading2"],
                                   fontSize=14, spaceBefore=10, spaceAfter=8)
    normal_style = ParagraphStyle("NormalStyle", parent=styles["BodyText"], fontSize=9, leading=13)
    safe_plant = html.escape(str(plant))
    elements = [
        Paragraph("NTPC SAP Notifications Analysis Report", title_style),
        Paragraph(f"<b>Selected Plant:</b> {safe_plant}", styles["Heading2"]),
        Paragraph(f"<b>Report Generated:</b> {pd.Timestamp.now():%d-%m-%Y %H:%M}", normal_style),
        Spacer(1, 15)
    ]

    total = len(plant_df)
    valid_dates = plant_df["Notif.date"].dropna()
    years = sorted(valid_dates.dt.year.unique())
    summary = [
        ["Parameter", "Value"], ["Plant", safe_plant],
        ["Total Notifications", total], ["Total Equipment", plant_df["equipment"].nunique()],
        ["Years Covered", len(years)],
        ["First Notification", valid_dates.min().strftime("%d-%m-%Y") if not valid_dates.empty else "N/A"],
        ["Last Notification", valid_dates.max().strftime("%d-%m-%Y") if not valid_dates.empty else "N/A"]
    ]
    elements += [Paragraph("1. Selected Plant Summary", heading_style)]
    table = Table(summary, colWidths=[220, 220]); style_table(table)
    elements += [table, Spacer(1, 15), Paragraph("2. Defect Category Summary", heading_style)]

    detail = defect_summary(plant_df)
    detail["Percentage"] = np.where(total, (detail["Count"] / total * 100).round(2), 0)
    table = Table([["Defect Category", "Count", "Percentage (%)"]] +
                  detail[["Defect Category", "Count", "Percentage"]].values.tolist(), repeatRows=1)
    style_table(table); elements += [table, PageBreak()]

    elements.append(Paragraph("3. Year-wise Trend of All Defect Categories", heading_style))
    yearly_rows = [["Defect Category"] + [str(y) for y in years]]
    for category, pattern in PATTERNS.items():
        temp = plant_df[plant_df["Description"].str.contains(pattern, case=False, na=False, regex=True)]
        yearly_rows.append([category] + [int((temp["Notif.date"].dt.year == y).sum()) for y in years])
    table = Table(yearly_rows, repeatRows=1); style_table(table)
    elements += [table, PageBreak(), Paragraph("4. Detailed Category-wise Yearly Analysis", heading_style)]

    for category, pattern in PATTERNS.items():
        temp = plant_df[plant_df["Description"].str.contains(pattern, case=False, na=False, regex=True)]
        elements.append(Paragraph(f"<b>{html.escape(category)}</b> - Total Notifications: {len(temp)}", normal_style))
        if years:
            trend = yearly_category_data(plant_df, pattern)
            table = Table([["Year", "Notifications"]] + trend.values.tolist(), colWidths=[100, 120], repeatRows=1)
            style_table(table); elements += [table, Spacer(1, 10)]
        else:
            elements.append(Paragraph("No valid notification dates available.", normal_style))
        elements.append(Spacer(1, 6))

    elements += [PageBreak(), Paragraph("5. Equipment-wise Notification Analysis", heading_style)]
    eq = plant_df["equipment"].value_counts().rename_axis("Equipment").reset_index(name="Count")
    eq["Interval (weeks)"] = np.where(eq["Count"] > 0, (520 / eq["Count"]).round().astype(int), 0)
    eq = eq.head(20)
    table = Table([["Equipment", "Count", "Interval (weeks)"]] + eq.values.tolist(), repeatRows=1)
    style_table(table); elements.append(table)

    if model_results:
        elements += [PageBreak(), Paragraph("6. Model-wise Forecast Performance", heading_style)]
        mr = pd.DataFrame(model_results)
        table = Table([mr.columns.tolist()] + mr.astype(str).values.tolist(), repeatRows=1)
        style_table(table); elements.append(table)

    if forecasts:
        elements += [Spacer(1, 15), Paragraph("7. Equipment Defect Forecast", heading_style)]
        fdf = pd.DataFrame(forecasts)
        table = Table([fdf.columns.tolist()] + fdf.astype(str).values.tolist(), repeatRows=1)
        style_table(table); elements.append(table)

    elements += [PageBreak(), Paragraph("8. Management-Level Detailed Analysis", heading_style)]
    highest = detail.iloc[0] if not detail.empty else None
    nonzero = detail[detail["Count"] > 0].sort_values("Count")
    top_eq = eq.iloc[0] if not eq.empty else None
    if highest is not None:
        elements.append(Paragraph(
            f"<b>Highest Defect Category:</b> {html.escape(str(highest['Defect Category']))} "
            f"with {int(highest['Count'])} notifications ({highest['Percentage']:.2f}% of total).", normal_style))
    if not nonzero.empty:
        lowest = nonzero.iloc[0]
        elements.append(Paragraph(
            f"<b>Lowest Occurring Defect Category:</b> {html.escape(str(lowest['Defect Category']))} "
            f"with {int(lowest['Count'])} notifications.", normal_style))
    if top_eq is not None:
        elements.append(Paragraph(
            f"<b>Highest Notification Equipment:</b> {html.escape(str(top_eq['Equipment']))} "
            f"with {int(top_eq['Count'])} notifications.", normal_style))
    elements.append(Paragraph(
        "<b>Reliability Recommendation:</b> Prioritise high-frequency defects for RCA, condition "
        "monitoring, preventive maintenance optimisation and spare planning. Repeated notifications "
        "should be assessed for permanent corrective action.", normal_style))
    doc.build(elements)
    return buffer.getvalue()


def load_file(uploaded, plant):
    uploaded.seek(0)
    df = (pd.read_excel(uploaded, engine="openpyxl") if uploaded.name.lower().endswith(".xlsx")
          else pd.read_csv(uploaded))
    df["Plant"] = plant
    return df


def make_features(series):
    x = pd.DataFrame(index=series.index)
    for lag in (1, 2, 3):
        x[f"lag{lag}"] = series.shift(lag)
    x["avg3"] = series.shift(1).rolling(3).mean()
    x["month_sin"] = np.sin(2 * np.pi * series.index.month / 12)
    x["month_cos"] = np.cos(2 * np.pi * series.index.month / 12)
    x["trend"] = np.arange(len(series))
    return x


def forecast_equipment(plant_df, equipment):
    dates = plant_df.loc[plant_df["equipment"] == equipment, "Notif.date"].dropna().sort_values()
    if len(dates) < 12:
        return [], None

    monthly = pd.Series(1, index=pd.DatetimeIndex(dates)).resample("MS").sum()
    monthly = monthly.asfreq("MS", fill_value=0)
    X = make_features(monthly)
    valid = X.notna().all(axis=1)
    X, y = X.loc[valid], monthly.loc[valid]
    if len(X) < 8:
        return [], None

    split = int(len(X) * 0.80)
    if split < 4 or len(X) - split < 2:
        return [], None
    X_train, X_test = X.iloc[:split], X.iloc[split:]
    y_train, y_test = y.iloc[:split], y.iloc[split:]

    models = {
        "Linear Regression": LinearRegression(),
        "Ridge Regression": Ridge(alpha=1.0),
        "Random Forest": RandomForestRegressor(n_estimators=100, max_depth=5, random_state=42, n_jobs=-1),
        "Extra Trees": ExtraTreesRegressor(n_estimators=100, max_depth=5, random_state=42, n_jobs=-1),
        "Gradient Boosting": GradientBoostingRegressor(n_estimators=100, max_depth=2, random_state=42),
        "Hist Gradient Boosting": HistGradientBoostingRegressor(max_iter=100, max_leaf_nodes=10, random_state=42)
    }

    results = []
    for name, model in models.items():
        try:
            model.fit(X_train, y_train)
            pred = np.maximum(model.predict(X_test), 0)
            mae = mean_absolute_error(y_test, pred)
            rmse = np.sqrt(mean_squared_error(y_test, pred))
            smape = np.mean(200 * np.abs(y_test.to_numpy() - pred) /
                            (np.abs(y_test.to_numpy()) + np.abs(pred) + 1e-8))
            results.append({
                "Equipment": equipment, "Model": name,
                "MAE": round(mae, 2), "RMSE": round(rmse, 2),
                "sMAPE (%)": round(smape, 2),
                "Accuracy (%)": round(max(0, 100 - smape / 2), 2)
            })
        except Exception:
            continue

    if not results:
        return [], None

    best = min(results, key=lambda row: row["MAE"])
    best_model = models[best["Model"]]
    best_model.fit(X, y)

    next_month = monthly.index[-1] + pd.offsets.MonthBegin(1)
    future = pd.DataFrame([{
        "lag1": monthly.iloc[-1], "lag2": monthly.iloc[-2],
        "lag3": monthly.iloc[-3], "avg3": monthly.iloc[-3:].mean(),
        "month_sin": np.sin(2 * np.pi * next_month.month / 12),
        "month_cos": np.cos(2 * np.pi * next_month.month / 12),
        "trend": len(monthly)
    }])
    predicted = max(0, float(best_model.predict(future)[0]))
    forecast = {
        "Equipment": equipment, "Total Defects": len(dates),
        "Best Model": best["Model"], "Forecast Accuracy (%)": best["Accuracy (%)"],
        "Next Month Defects": round(predicted, 1),
        "Estimated Next Defect": (
            (dates.max() + pd.Timedelta(days=30.44 / predicted)).strftime("%d-%m-%Y")
            if predicted > 0 else "Not estimated"
        )
    }
    return results, forecast


# ------------------------- FILE UPLOAD -------------------------

uploaded_files = st.file_uploader(
    "Upload Excel/CSV files from different plants",
    type=["xlsx", "csv"], accept_multiple_files=True, key="sap_multi_plant_upload"
)
if not uploaded_files:
    st.info("Upload one or more plant-wise SAP notification extracts to begin.")
    st.markdown("**Required columns:** `Notif.date`, `equipment`, `Description`, `Functional Loc.`")
    st.stop()

st.subheader("🏭 Assign Plant Names")
plant_names = {}
for i, uploaded in enumerate(uploaded_files):
    col1, col2 = st.columns([2, 1])
    col1.write(f"📄 {uploaded.name}")
    plant_names[uploaded.name] = col2.text_input(
        "Plant name", key=f"sap_plant_{i}", placeholder="e.g. Korba"
    ).strip()

if any(not plant_names[f.name] for f in uploaded_files):
    st.warning("Enter a plant name for every uploaded file to continue.")
    st.stop()

frames, errors = [], []
for uploaded in uploaded_files:
    try:
        frames.append(load_file(uploaded, plant_names[uploaded.name]))
    except Exception as exc:
        errors.append(f"{uploaded.name}: {exc}")
for error in errors:
    st.error(error)
if not frames:
    st.stop()

data = pd.concat(frames, ignore_index=True)
missing = [col for col in REQUIRED_COLUMNS if col not in data.columns]
if missing:
    st.error(f"Missing required columns: {missing}")
    st.stop()

raw_dates = data["Notif.date"]
numeric_dates = pd.to_datetime(raw_dates.astype(str), format="%Y%m%d", errors="coerce")
data["Notif.date"] = numeric_dates.fillna(pd.to_datetime(raw_dates, errors="coerce", dayfirst=True))
for col in ["equipment", "Description", "Functional Loc."]:
    data[col] = data[col].fillna("").astype(str)

st.success(f"{len(data):,} notifications loaded from {data['Plant'].nunique()} plants.")

# ------------------------- OVERALL DASHBOARD -------------------------

st.header("📊 Overall Dashboard")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Total Notifications", f"{len(data):,}")
c2.metric("Plants", f"{data['Plant'].nunique():,}")
c3.metric("Equipment", f"{data['equipment'].nunique():,}")
c4.metric("Years", f"{data['Notif.date'].dt.year.nunique():,}")

plant_summary = (data.groupby("Plant").size().rename("Notifications")
                 .reset_index().sort_values("Notifications", ascending=False))
st.subheader("🏭 Plant-wise Notifications")
st.dataframe(plant_summary, use_container_width=True, hide_index=True)
st.bar_chart(plant_summary.set_index("Plant"))

dashboard = []
for plant in sorted(data["Plant"].unique()):
    plant_data = data[data["Plant"] == plant]
    row = {"Plant": plant, "Total": len(plant_data)}
    row.update({name: int(plant_data["Description"].str.contains(
        pattern, case=False, na=False, regex=True).sum()) for name, pattern in PATTERNS.items()})
    dashboard.append(row)
st.subheader("🔧 Plant-wise Defect Dashboard")
st.dataframe(pd.DataFrame(dashboard), use_container_width=True, hide_index=True)

overall = defect_summary(data)
st.subheader("📈 Overall Defect Distribution")
st.dataframe(overall, use_container_width=True, hide_index=True)
st.bar_chart(overall.set_index("Defect Category"))

# ------------------------- DETAILED PLANT ANALYSIS -------------------------

st.header("🔍 Detailed Plant Analysis")
selected_plant = st.selectbox(
    "Select Plant for Detailed Analysis",
    ["-- Select Plant --"] + sorted(data["Plant"].unique().tolist())
)
if selected_plant == "-- Select Plant --":
    st.info("Select a plant to view its detailed analysis and PDF report.")
    st.stop()

plant_df = data[data["Plant"] == selected_plant].copy()
st.success(f"Detailed analysis displayed for: {selected_plant}")

# ------------------------- AUTOMATIC UPCOMING-WEEK OUTLOOK -------------------------

st.header("🗓️ Upcoming 7-Day Possible Notifications — All Equipment")
st.caption(
    "This section automatically analyses every equipment item in the selected plant. "
    "No equipment selection is required. Forecast is based on recent weekly notification frequency."
)

weekly_equipment, weekly_categories, weekly_info = upcoming_week_forecast_all_equipment(
    plant_df, lookback_weeks=8
)

if weekly_info is None:
    st.warning("No valid notification dates/equipment are available for weekly forecasting.")
else:
    st.info(
        f"Forecast window: **{weekly_info['start']:%d-%m-%Y} to "
        f"{weekly_info['end']:%d-%m-%Y}** | "
        f"Historical data considered through: **{weekly_info['data_through']:%d-%m-%Y}**"
    )
    wc1, wc2, wc3 = st.columns(3)
    wc1.metric("Expected notifications (all equipment)", f"{weekly_info['total']:.1f}")
    wc2.metric("Equipment analysed", f"{len(weekly_equipment):,}")
    wc3.metric("Defect categories analysed", f"{len(weekly_categories):,}")

    st.subheader("⚠️ Equipment with highest expected notification frequency")
    if not weekly_equipment.empty:
        st.dataframe(
            weekly_equipment.head(20),
            use_container_width=True,
            hide_index=True
        )
        st.bar_chart(
            weekly_equipment.head(15).set_index("Equipment")[
                "Expected Notifications Next 7 Days"
            ]
        )
        st.download_button(
            "Download all-equipment weekly outlook (CSV)",
            weekly_equipment.to_csv(index=False).encode("utf-8"),
            f"{selected_plant}_Upcoming_Week_All_Equipment.csv",
            "text/csv"
        )
    else:
        st.info("No equipment records are available for the weekly outlook.")

    st.subheader("🔧 Possible defect categories in the upcoming 7 days")
    st.dataframe(
        weekly_categories,
        use_container_width=True,
        hide_index=True
    )

    st.warning(
        "Interpretation: these are expected notification counts estimated from the "
        "recent 8-week average, not confirmed future SAP notifications or guaranteed "
        "equipment failures. A value such as 0.75 means an average expectation of "
        "0.75 notifications in the 7-day period. The forecast window is anchored to "
        "the latest notification date in the uploaded data; refresh the workbook to "
        "keep the outlook current."
    )
valid_plant_dates = plant_df["Notif.date"].dropna()
c1, c2, c3, c4 = st.columns(4)
c1.metric("Notifications", f"{len(plant_df):,}")
c2.metric("Equipment", f"{plant_df['equipment'].nunique():,}")
c3.metric("First Notification", valid_plant_dates.min().strftime("%d-%m-%Y") if not valid_plant_dates.empty else "N/A")
c4.metric("Last Notification", valid_plant_dates.max().strftime("%d-%m-%Y") if not valid_plant_dates.empty else "N/A")

st.subheader(f"📊 Defect Category Analysis – {selected_plant}")
detail = defect_summary(plant_df)
detail["Percentage"] = np.where(len(plant_df), (detail["Count"] / len(plant_df) * 100).round(2), 0)
st.dataframe(detail, use_container_width=True, hide_index=True)
st.bar_chart(detail.set_index("Defect Category")["Count"])

st.subheader(f"📅 Year-wise Defect Trends – {selected_plant}")
years = sorted(valid_plant_dates.dt.year.unique())
yearly_rows = [["Defect Category"] + [str(y) for y in years]]
for category, pattern in PATTERNS.items():
    temp = plant_df[plant_df["Description"].str.contains(pattern, case=False, na=False, regex=True)]
    yearly_rows.append([category] + [int((temp["Notif.date"].dt.year == y).sum()) for y in years])
st.dataframe(pd.DataFrame(yearly_rows[1:], columns=yearly_rows[0]),
             use_container_width=True, hide_index=True)

st.subheader(f"📈 Detailed Category-wise Yearly Trends – {selected_plant}")
for category, pattern in PATTERNS.items():
    temp = plant_df[plant_df["Description"].str.contains(pattern, case=False, na=False, regex=True)]
    yearly = temp.groupby(temp["Notif.date"].dt.year).size().reindex(years, fill_value=0)
    st.markdown(f"**{category}** — Total: {len(temp):,} notifications")
    if len(years):
        st.bar_chart(yearly.rename("Notifications"))
    else:
        st.info("No valid year-wise data available.")

st.subheader(f"⚙️ Equipment-wise Notifications – {selected_plant}")
eq = plant_df["equipment"].value_counts().rename_axis("Equipment").reset_index(name="Count")
eq["Interval (weeks)"] = np.where(eq["Count"] > 0, (520 / eq["Count"]).round().astype(int), 0)
st.dataframe(eq.head(20), use_container_width=True, hide_index=True)

# ------------------------- MULTI-MODEL FORECASTING -------------------------

st.subheader(f"🔮 Multi-Model Equipment Defect Forecast – {selected_plant}")
selected_eq = st.multiselect(
    "Select equipment for defect forecasting", eq["Equipment"].tolist(),
    key=f"sap_eq_forecast_{selected_plant}"
)

model_results, forecasts = [], []
for equipment in selected_eq:
    results, forecast = forecast_equipment(plant_df, equipment)
    if results:
        model_results.extend(results)
        forecasts.append(forecast)
    else:
        st.warning(f"{equipment}: Insufficient historical data for model training/testing.")

if model_results:
    performance = pd.DataFrame(model_results).sort_values(["Equipment", "MAE"])
    st.subheader("📊 Model-wise Forecast Performance (Chronological 80:20 Split)")
    st.dataframe(performance, use_container_width=True, hide_index=True)

    st.subheader("🏆 Best Model – Equipment-wise Forecast")
    st.dataframe(pd.DataFrame(forecasts), use_container_width=True, hide_index=True)
    st.caption(
        "Accuracy score = 100 − (sMAPE / 2). MAE and RMSE are error measures; lower is better. "
        "Test evaluation is one-step-ahead using actual preceding months. Forecast is the next "
        "calendar month's notification count, not a confirmed physical failure prediction."
    )
elif selected_eq:
    st.info("Insufficient data to generate forecasts.")

# ------------------------- PDF REPORT -------------------------

st.subheader(f"📄 Download Detailed {selected_plant} Report")
st.write(f"The PDF contains detailed analysis for **{selected_plant}** only.")
pdf_bytes = pdf_report(plant_df, selected_plant, forecasts, model_results)
safe_filename = re.sub(r"[^A-Za-z0-9_-]+", "_", str(selected_plant)).strip("_") or "Plant"
st.download_button(
    "⬇️ Download Plant PDF Report", data=pdf_bytes,
    file_name=f"{safe_filename}_SAP_Notification_Report.pdf",
    mime="application/pdf", type="primary"
)