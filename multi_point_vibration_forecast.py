import numpy as np
import pandas as pd
import streamlit as st

from sklearn.base import clone
from sklearn.linear_model import Ridge
from sklearn.ensemble import (
    RandomForestRegressor,
    ExtraTreesRegressor,
    GradientBoostingRegressor,
    HistGradientBoostingRegressor,
)
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


# ---------------------------------------------------------
# PAGE CONFIGURATION
# ---------------------------------------------------------
st.set_page_config(page_title="Multi-Point Vibration Forecast", page_icon="📈", layout="wide")
st.title("📈 Multi-Point Vibration Forecasting")
st.caption(
    "Select multiple vibration measurement points and generate a 12-month "
    "monthly forecast for all selected points in one consolidated table."
)


# ---------------------------------------------------------
# DATA IMPORT AND CLEANING
# Excel mapping: C=description, E=measurement point,
# F=unit, H=date, K=vibration value.
# ---------------------------------------------------------
@st.cache_data(show_spinner=False)
def read_vibration_file(file_bytes: bytes, sheet_name: str) -> pd.DataFrame:
    from io import BytesIO

    raw_df = pd.read_excel(
        BytesIO(file_bytes),
        sheet_name=sheet_name,
        header=None,
        skiprows=2,
    )

    if raw_df.shape[1] < 11:
        raise ValueError(
            "Expected vibration data in Excel columns C, E, F, H and K."
        )

    df = pd.DataFrame({
        "Description": raw_df.iloc[:, 2],
        "Measurement Point": raw_df.iloc[:, 4],
        "Unit": raw_df.iloc[:, 5],
        "Raw Date": raw_df.iloc[:, 7],
        "Vibration": pd.to_numeric(raw_df.iloc[:, 10], errors="coerce"),
    })

    raw_date = df["Raw Date"]

    # SAP date format: YYYYMMDD. Also supports normal Excel/date strings.
    numeric_date = pd.to_numeric(raw_date, errors="coerce")
    sap_date = pd.to_datetime(
        numeric_date.round().astype("Int64").astype(str),
        format="%Y%m%d",
        errors="coerce",
    )
    normal_date = pd.to_datetime(raw_date, errors="coerce", dayfirst=True)
    df["Date"] = sap_date.fillna(normal_date)

    df["Description"] = df["Description"].astype("string").str.strip()
    df["Measurement Point"] = (
        df["Measurement Point"].astype("string").str.strip().str.strip('"')
    )
    df["Unit"] = (
        df["Unit"].astype("string").str.strip().replace({"um": "µm"})
    )

    df = df[
        df["Description"].str.contains(r"Vib\.", case=False, na=False)
        & df["Measurement Point"].notna()
        & df["Measurement Point"].ne("")
        & df["Unit"].isin(["mm/s", "µm"])
        & df["Date"].notna()
        & df["Vibration"].notna()
    ].copy()

    df = df.replace([np.inf, -np.inf], np.nan).dropna(subset=["Vibration"])
    return df.sort_values("Date").reset_index(drop=True)


# ---------------------------------------------------------
# FEATURE ENGINEERING
# ---------------------------------------------------------
FEATURE_COLUMNS = [
    "lag_1", "lag_2", "lag_3", "lag_6", "lag_12",
    "rolling_mean_3", "rolling_mean_6", "rolling_std_3",
    "month_sin", "month_cos", "trend",
]


def build_features(series: pd.Series) -> pd.DataFrame:
    """Each feature uses only the current/past information available at that row."""
    x = pd.DataFrame(index=series.index)

    for lag in (1, 2, 3, 6, 12):
        x[f"lag_{lag}"] = series.shift(lag)

    prior_values = series.shift(1)
    x["rolling_mean_3"] = prior_values.rolling(3).mean()
    x["rolling_mean_6"] = prior_values.rolling(6).mean()
    x["rolling_std_3"] = prior_values.rolling(3).std()

    x["month_sin"] = np.sin(2 * np.pi * series.index.month / 12)
    x["month_cos"] = np.cos(2 * np.pi * series.index.month / 12)
    x["trend"] = np.arange(len(series), dtype=float)

    return x


# ---------------------------------------------------------
# FIVE MACHINE-LEARNING MODELS
# ---------------------------------------------------------
def get_models():
    return {
        "Ridge Regression": Ridge(alpha=1.0),
        "Random Forest": RandomForestRegressor(
            n_estimators=200,
            max_depth=5,
            min_samples_leaf=2,
            random_state=42,
            n_jobs=-1,
        ),
        "Extra Trees": ExtraTreesRegressor(
            n_estimators=200,
            max_depth=5,
            min_samples_leaf=2,
            random_state=42,
            n_jobs=-1,
        ),
        "Gradient Boosting": GradientBoostingRegressor(
            n_estimators=150,
            learning_rate=0.05,
            max_depth=2,
            loss="huber",
            random_state=42,
        ),
        "Hist Gradient Boosting": HistGradientBoostingRegressor(
            max_iter=150,
            learning_rate=0.05,
            max_leaf_nodes=10,
            l2_regularization=1.0,
            random_state=42,
        ),
    }


# ---------------------------------------------------------
# RECURSIVE 12-MONTH FORECAST
# ---------------------------------------------------------
def recursive_forecast(model, history: pd.Series, periods: int = 12) -> pd.Series:
    values = history.astype(float).copy()

    future_dates = pd.date_range(
        start=values.index[-1] + pd.offsets.MonthBegin(1),
        periods=periods,
        freq="MS",
    )

    predictions = []

    for date in future_dates:
        row = {
            "lag_1": values.iloc[-1],
            "lag_2": values.iloc[-2],
            "lag_3": values.iloc[-3],
            "lag_6": values.iloc[-6],
            "lag_12": values.iloc[-12],
            "rolling_mean_3": values.iloc[-3:].mean(),
            "rolling_mean_6": values.iloc[-6:].mean(),
            "rolling_std_3": values.iloc[-3:].std(),
            "month_sin": np.sin(2 * np.pi * date.month / 12),
            "month_cos": np.cos(2 * np.pi * date.month / 12),
            "trend": float(len(values)),
        }

        next_value = float(model.predict(pd.DataFrame([row], columns=FEATURE_COLUMNS))[0])
        next_value = max(0.0, next_value)

        predictions.append(next_value)
        values.loc[date] = next_value

    return pd.Series(predictions, index=future_dates, name="Forecast Vibration")


# ---------------------------------------------------------
# MODEL EVALUATION AND FORECAST FOR ONE POINT
# ---------------------------------------------------------
def evaluate_and_forecast(selected_data: pd.DataFrame):
    monthly = (
        selected_data.set_index("Date")["Vibration"]
        .sort_index()
        .resample("MS")
        .mean()
    )

    actual_month_count = int(monthly.notna().sum())

    if actual_month_count < 18:
        return None, None, None, (
            f"Only {actual_month_count} months contain readings. "
            "At least 18 months with actual readings are recommended."
        )

    # Fill missing months so lag features represent consecutive months.
    monthly = monthly.interpolate(method="time", limit_direction="both")

    X = build_features(monthly)
    valid = X.notna().all(axis=1)
    X = X.loc[valid]
    y = monthly.loc[valid]

    if len(X) < 15:
        return None, None, None, "Insufficient usable monthly observations after lag creation."

    split = int(len(X) * 0.80)
    if split < 8 or len(X) - split < 3:
        return None, None, None, "Insufficient observations for a meaningful chronological 80:20 split."

    X_train, X_test = X.iloc[:split], X.iloc[split:]
    y_train, y_test = y.iloc[:split], y.iloc[split:]

    model_results = []
    test_predictions = {}
    fitted_models = get_models()

    for model_name, model in fitted_models.items():
        try:
            model.fit(X_train, y_train)
            predictions = np.maximum(model.predict(X_test), 0)
            actual = y_test.to_numpy()

            mae = mean_absolute_error(actual, predictions)
            rmse = np.sqrt(mean_squared_error(actual, predictions))
            smape = np.mean(
                200 * np.abs(actual - predictions)
                / np.maximum(np.abs(actual) + np.abs(predictions), 1e-8)
            )
            r2 = r2_score(actual, predictions) if len(actual) > 1 else np.nan

            model_results.append({
                "Model": model_name,
                "MAE": round(float(mae), 3),
                "RMSE": round(float(rmse), 3),
                "sMAPE (%)": round(float(smape), 2),
                "Model Accuracy Score (%)": round(float(max(0, 100 - smape / 2)), 2),
                "R²": round(float(r2), 3) if pd.notna(r2) else np.nan,
            })
            test_predictions[model_name] = predictions

        except Exception as exc:
            model_results.append({
                "Model": model_name,
                "MAE": np.nan,
                "RMSE": np.nan,
                "sMAPE (%)": np.nan,
                "Model Accuracy Score (%)": np.nan,
                "R²": np.nan,
                "Error": str(exc),
            })

    metrics = pd.DataFrame(model_results).dropna(subset=["MAE"])
    if metrics.empty:
        return None, None, None, "All models failed for this measurement point."

    # Select lowest-MAE model for this point, then refit on all available data.
    best_row = metrics.loc[metrics["MAE"].idxmin()]
    best_name = best_row["Model"]
    best_model = clone(fitted_models[best_name])
    best_model.fit(X, y)

    forecast_series = recursive_forecast(best_model, monthly, periods=12)

    comparison = pd.DataFrame({
        "Month": y_test.index.strftime("%b-%Y"),
        "Actual": y_test.to_numpy().round(3),
        "Predicted": np.round(test_predictions[best_name], 3),
    })

    summary = {
        "Best Model": best_name,
        "Training Months": len(X_train),
        "Testing Months": len(X_test),
        "Test MAE": best_row["MAE"],
        "Test RMSE": best_row["RMSE"],
        "sMAPE (%)": best_row["sMAPE (%)"],
        "Model Accuracy Score (%)": best_row["Model Accuracy Score (%)"],
        "R²": best_row["R²"],
    }

    return forecast_series, metrics, comparison, summary


# ---------------------------------------------------------
# STREAMLIT USER INTERFACE
# ---------------------------------------------------------
uploaded = st.file_uploader(
    "Upload vibration Excel workbook",
    type=["xlsx"],
)

if uploaded is None:
    st.info("Upload the vibration workbook to start the analysis.")
    st.stop()

try:
    file_bytes = uploaded.getvalue()
    excel = pd.ExcelFile(uploaded)
    sheet_name = st.selectbox("Select worksheet", excel.sheet_names)

    data = read_vibration_file(file_bytes, sheet_name)

    if data.empty:
        st.error("No valid vibration readings found. Check the worksheet and column layout.")
        st.stop()

    st.success(
        f"Loaded {len(data):,} valid readings across "
        f"{data['Date'].nunique()} inspection dates."
    )
    st.caption(
        "Excel mapping: C = description, E = measurement point, "
        "F = unit, H = date, K = vibration value."
    )

    # Build unique point-unit choices. This avoids mixing mm/s and µm.
    point_unit_df = (
        data[["Measurement Point", "Unit"]]
        .drop_duplicates()
        .sort_values(["Measurement Point", "Unit"])
    )

    point_unit_options = [
        (row["Measurement Point"], row["Unit"])
        for _, row in point_unit_df.iterrows()
    ]

    option_labels = {
        f"{point} ({unit})": (point, unit)
        for point, unit in point_unit_options
    }

    selected_labels = st.multiselect(
        "Select multiple measurement points",
        options=list(option_labels.keys()),
        default=[],
        help="You can select one or several measurement points. Each point is forecast independently.",
    )

    selected_pairs = [option_labels[label] for label in selected_labels]

    if selected_pairs:
        selected_data_all = data[
            data.apply(
                lambda row: (row["Measurement Point"], row["Unit"]) in selected_pairs,
                axis=1,
            )
        ]

        st.subheader("Selected measurement points – historical data")
        history_columns = {}

        for point, unit in selected_pairs:
            point_data = selected_data_all[
                (selected_data_all["Measurement Point"] == point)
                & (selected_data_all["Unit"] == unit)
            ]
            monthly_history = (
                point_data.set_index("Date")["Vibration"]
                .sort_index()
                .resample("MS")
                .mean()
            )
            history_columns[f"{point} ({unit})"] = monthly_history

        historical_table = pd.DataFrame(history_columns)
        st.line_chart(historical_table)

        run_forecast = st.button(
            "Generate 12-month forecast for all selected points",
            type="primary",
            use_container_width=True,
        )

        if run_forecast:
            forecast_columns = {}
            summary_rows = []
            model_metric_tables = []
            comparison_tables = []
            failed_points = []

            progress = st.progress(0, text="Starting forecasts...")
            total = len(selected_pairs)

            for index, (point, unit) in enumerate(selected_pairs, start=1):
                label = f"{point} ({unit})"
                point_data = selected_data_all[
                    (selected_data_all["Measurement Point"] == point)
                    & (selected_data_all["Unit"] == unit)
                ]

                progress.progress(
                    int((index - 1) / total * 100),
                    text=f"Forecasting {label} ({index}/{total})...",
                )

                forecast_series, metrics, comparison, summary = evaluate_and_forecast(point_data)

                if summary is None:
                    failed_points.append({"Measurement Point": label, "Reason": comparison})
                    continue

                # Use the same future month index for all successful points.
                forecast_columns[label] = forecast_series

                summary_rows.append({
                    "Measurement Point": label,
                    **summary,
                })

                point_metrics = metrics.copy()
                point_metrics.insert(0, "Measurement Point", label)
                model_metric_tables.append(point_metrics)

                comparison.insert(0, "Measurement Point", label)
                comparison_tables.append(comparison)

            progress.progress(100, text="Forecast processing completed.")

            if forecast_columns:
                # One consolidated table: rows = forecast months,
                # columns = each selected measurement point.
                combined_forecast = pd.DataFrame(forecast_columns)
                combined_forecast.index.name = "Forecast Date"
                combined_forecast = combined_forecast.reset_index()
                combined_forecast["Forecast Date"] = (
                    combined_forecast["Forecast Date"].dt.strftime("%b-%Y")
                )
                combined_forecast.insert(
                    0, "Forecast Month No.", range(1, len(combined_forecast) + 1)
                )
                numeric_cols = combined_forecast.select_dtypes(include="number").columns
                combined_forecast[numeric_cols] = combined_forecast[numeric_cols].round(3)

                st.subheader("📅 Consolidated 12-month vibration forecast")
                st.dataframe(
                    combined_forecast,
                    use_container_width=True,
                    hide_index=True,
                )

                st.download_button(
                    "Download consolidated 12-month forecast (CSV)",
                    combined_forecast.to_csv(index=False).encode("utf-8"),
                    "Multi_Point_12_Month_Vibration_Forecast.csv",
                    "text/csv",
                    use_container_width=True,
                )

                st.subheader("Best model and validation summary – each point")
                summary_df = pd.DataFrame(summary_rows)
                st.dataframe(summary_df, use_container_width=True, hide_index=True)

                st.subheader("Five-model performance – all selected points")
                all_metrics = pd.concat(model_metric_tables, ignore_index=True)
                st.dataframe(all_metrics, use_container_width=True, hide_index=True)

                st.download_button(
                    "Download model performance (CSV)",
                    all_metrics.to_csv(index=False).encode("utf-8"),
                    "Multi_Point_Model_Performance.csv",
                    "text/csv",
                )

                st.subheader("Forecast trend – all successful points")
                chart_df = combined_forecast.set_index("Forecast Date")
                chart_cols = [
                    col for col in chart_df.columns
                    if col != "Forecast Month No."
                ]
                st.line_chart(chart_df[chart_cols])

                if comparison_tables:
                    st.subheader("Actual vs predicted – 20% test period")
                    all_comparisons = pd.concat(comparison_tables, ignore_index=True)
                    st.dataframe(
                        all_comparisons,
                        use_container_width=True,
                        hide_index=True,
                    )

                st.info(
                    "Each measurement point is modelled independently. The best model is "
                    "selected separately for each point using the lowest test MAE from a "
                    "chronological 80:20 split. Forecast values represent monthly average "
                    "vibration, not maximum instantaneous vibration. Months without readings "
                    "are time-interpolated. The accuracy score is an sMAPE-derived comparison "
                    "score, not conventional classification accuracy. Apply approved plant "
                    "alarm/trip limits separately."
                )

            else:
                st.warning("No selected measurement point had enough usable history to forecast.")

            if failed_points:
                st.subheader("Points not forecasted")
                st.dataframe(
                    pd.DataFrame(failed_points),
                    use_container_width=True,
                    hide_index=True,
                )

    else:
        st.info("Select one or more measurement points to view historical trends and forecast.")

except Exception as exc:
    st.error(f"Unable to process workbook: {exc}")
