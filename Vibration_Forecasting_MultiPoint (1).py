import numpy as np
import pandas as pd
import streamlit as st

from sklearn.base import clone
from sklearn.linear_model import Ridge
from sklearn.ensemble import (
    RandomForestRegressor, ExtraTreesRegressor,
    GradientBoostingRegressor, HistGradientBoostingRegressor
)
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


st.set_page_config(page_title="Multi-Point Vibration Forecast", page_icon="📈", layout="wide")
st.title("📈 MULTI-POINT VIBRATION FORECASTING")
st.write(
    "Choose **two or more measurement points** in the multi-select box. "
    "The application forecasts each selected point independently and combines "
    "all 12-month forecasts into one table."
)


# =========================================================
# 1. READ EXCEL DATA
# Excel columns: C=description, E=measurement point,
# F=unit, H=date, K=vibration value.
# =========================================================
@st.cache_data(show_spinner=False)
def load_data(file_bytes, sheet_name):
    from io import BytesIO

    raw = pd.read_excel(
        BytesIO(file_bytes), sheet_name=sheet_name,
        header=None, skiprows=2
    )
    if raw.shape[1] < 11:
        raise ValueError("Excel must contain data through column K.")

    df = pd.DataFrame({
        "Description": raw.iloc[:, 2],
        "Measurement Point": raw.iloc[:, 4],
        "Unit": raw.iloc[:, 5],
        "Raw Date": raw.iloc[:, 7],
        "Vibration": pd.to_numeric(raw.iloc[:, 10], errors="coerce")
    })

    # Support SAP YYYYMMDD dates and normal Excel/date values.
    raw_date = df["Raw Date"]
    numeric_date = pd.to_numeric(raw_date, errors="coerce")
    sap_date = pd.to_datetime(
        numeric_date.round().astype("Int64").astype(str),
        format="%Y%m%d", errors="coerce"
    )
    normal_date = pd.to_datetime(raw_date, errors="coerce", dayfirst=True)
    df["Date"] = sap_date.fillna(normal_date)

    for col in ["Description", "Measurement Point", "Unit"]:
        df[col] = df[col].astype("string").str.strip()

    df["Measurement Point"] = df["Measurement Point"].str.strip('"')
    df["Unit"] = df["Unit"].replace({"um": "µm"})

    # Build the filter separately and force every missing Boolean result
    # to False. This prevents: "boolean value of NA is ambiguous".
    valid_rows = (
        df["Description"].str.contains(
            "Vib.", case=False, na=False, regex=False
        )
        & df["Measurement Point"].notna()
        & df["Measurement Point"].fillna("").ne("")
        & df["Unit"].isin(["mm/s", "µm"])
        & df["Date"].notna()
        & df["Vibration"].notna()
    )

    # Nullable pandas string columns can produce pd.NA in Boolean masks.
    valid_rows = valid_rows.fillna(False).astype(bool)
    df = df.loc[valid_rows].copy()

    # Convert identifier columns to ordinary strings after removing blanks.
    df["Description"] = df["Description"].astype(str).str.strip()
    df["Measurement Point"] = (
        df["Measurement Point"].astype(str).str.strip().str.strip('"')
    )
    df["Unit"] = df["Unit"].astype(str).str.strip()

    df["Vibration"] = pd.to_numeric(df["Vibration"], errors="coerce")
    df = df.dropna(subset=["Date", "Vibration"])
    return df.sort_values("Date").reset_index(drop=True)


# =========================================================
# 2. MODEL FEATURES AND FIVE MODELS
# =========================================================
FEATURES = [
    "lag_1", "lag_2", "lag_3", "lag_6", "lag_12",
    "mean_3", "mean_6", "std_3", "month_sin", "month_cos", "trend"
]


def make_features(series):
    x = pd.DataFrame(index=series.index)
    for lag in [1, 2, 3, 6, 12]:
        x[f"lag_{lag}"] = series.shift(lag)

    previous = series.shift(1)
    x["mean_3"] = previous.rolling(3).mean()
    x["mean_6"] = previous.rolling(6).mean()
    x["std_3"] = previous.rolling(3).std()
    x["month_sin"] = np.sin(2 * np.pi * series.index.month / 12)
    x["month_cos"] = np.cos(2 * np.pi * series.index.month / 12)
    x["trend"] = np.arange(len(series), dtype=float)
    return x


def get_models():
    return {
        "Ridge Regression": Ridge(alpha=1.0),
        "Random Forest": RandomForestRegressor(
            n_estimators=200, max_depth=5, min_samples_leaf=2,
            random_state=42, n_jobs=-1
        ),
        "Extra Trees": ExtraTreesRegressor(
            n_estimators=200, max_depth=5, min_samples_leaf=2,
            random_state=42, n_jobs=-1
        ),
        "Gradient Boosting": GradientBoostingRegressor(
            n_estimators=150, learning_rate=0.05, max_depth=2,
            loss="huber", random_state=42
        ),
        "Hist Gradient Boosting": HistGradientBoostingRegressor(
            max_iter=150, learning_rate=0.05, max_leaf_nodes=10,
            l2_regularization=1.0, random_state=42
        )
    }


# =========================================================
# 3. FORECAST ONE POINT
# =========================================================
def forecast_one_point(point_df):
    monthly = (
        point_df.set_index("Date")["Vibration"]
        .sort_index().resample("MS").mean()
    )

    actual_months = int(monthly.notna().sum())
    if actual_months < 18:
        raise ValueError(
            f"Only {actual_months} months have actual readings; "
            "minimum recommended is 18."
        )

    monthly = monthly.interpolate(method="time", limit_direction="both")
    X = make_features(monthly)
    valid = X.notna().all(axis=1)
    X, y = X.loc[valid], monthly.loc[valid]

    if len(X) < 15:
        raise ValueError("Insufficient usable monthly observations.")

    split = int(len(X) * 0.80)
    if split < 8 or len(X) - split < 3:
        raise ValueError("Insufficient data for chronological 80:20 validation.")

    X_train, X_test = X.iloc[:split], X.iloc[split:]
    y_train, y_test = y.iloc[:split], y.iloc[split:]

    models = get_models()
    metric_rows = []
    predictions_by_model = {}

    for model_name, model in models.items():
        model.fit(X_train, y_train)
        pred = np.maximum(model.predict(X_test), 0)
        actual = y_test.to_numpy()

        mae = mean_absolute_error(actual, pred)
        rmse = np.sqrt(mean_squared_error(actual, pred))
        smape = np.mean(
            200 * np.abs(actual - pred)
            / np.maximum(np.abs(actual) + np.abs(pred), 1e-8)
        )
        r2 = r2_score(actual, pred) if len(actual) > 1 else np.nan

        metric_rows.append({
            "Model": model_name,
            "MAE": mae,
            "RMSE": rmse,
            "sMAPE (%)": smape,
            "Accuracy Score (%)": max(0, 100 - smape / 2),
            "R²": r2
        })
        predictions_by_model[model_name] = pred

    metrics = pd.DataFrame(metric_rows).sort_values("MAE")
    best_name = metrics.iloc[0]["Model"]
    best_metrics = metrics.iloc[0]

    # Refit the best model using all available observations.
    best_model = clone(models[best_name])
    best_model.fit(X, y)

    # Recursive forecast for the next 12 calendar months.
    history = monthly.astype(float).copy()
    future_dates = pd.date_range(
        history.index[-1] + pd.offsets.MonthBegin(1),
        periods=12, freq="MS"
    )
    future_values = []

    for future_date in future_dates:
        row = {
            "lag_1": history.iloc[-1],
            "lag_2": history.iloc[-2],
            "lag_3": history.iloc[-3],
            "lag_6": history.iloc[-6],
            "lag_12": history.iloc[-12],
            "mean_3": history.iloc[-3:].mean(),
            "mean_6": history.iloc[-6:].mean(),
            "std_3": history.iloc[-3:].std(),
            "month_sin": np.sin(2 * np.pi * future_date.month / 12),
            "month_cos": np.cos(2 * np.pi * future_date.month / 12),
            "trend": float(len(history))
        }
        next_value = max(
            0.0,
            float(best_model.predict(pd.DataFrame([row], columns=FEATURES))[0])
        )
        future_values.append(next_value)
        history.loc[future_date] = next_value

    forecast = pd.Series(future_values, index=future_dates)

    validation = pd.DataFrame({
        "Month": y_test.index.strftime("%b-%Y"),
        "Actual": y_test.to_numpy(),
        "Predicted": predictions_by_model[best_name]
    })

    summary = {
        "Best Model": best_name,
        "Train Months": len(X_train),
        "Test Months": len(X_test),
        "MAE": best_metrics["MAE"],
        "RMSE": best_metrics["RMSE"],
        "sMAPE (%)": best_metrics["sMAPE (%)"],
        "Accuracy Score (%)": best_metrics["Accuracy Score (%)"],
        "R²": best_metrics["R²"]
    }
    return forecast, metrics, validation, summary


# =========================================================
# 4. STREAMLIT INTERFACE
# =========================================================
uploaded_file = st.file_uploader("Upload vibration Excel workbook", type=["xlsx"])
if uploaded_file is None:
    st.info("Upload the Excel workbook to continue.")
    st.stop()

try:
    excel_file = pd.ExcelFile(uploaded_file)
    sheet = st.selectbox("Select worksheet", excel_file.sheet_names)
    data = load_data(uploaded_file.getvalue(), sheet)

    if data.empty:
        st.error(
            "No valid vibration records found. Verify the description, point, "
            "unit, date and vibration columns."
        )
        st.stop()

    st.success(
        f"{len(data):,} readings loaded | "
        f"{data['Measurement Point'].nunique()} unique measurement points found."
    )

    # Keep each measurement point and its unit as a separate selectable series.
    point_unit = (
        data[["Measurement Point", "Unit"]]
        .drop_duplicates()
        .sort_values(["Measurement Point", "Unit"])
    )
    choices = [
        (str(row["Measurement Point"]), str(row["Unit"]))
        for _, row in point_unit.iterrows()
    ]

    # Labels are unique even if the same point name exists in two units.
    labels = [f"{point}  |  Unit: {unit}" for point, unit in choices]
    label_to_pair = dict(zip(labels, choices))

    st.subheader("STEP 1 — SELECT MULTIPLE MEASUREMENT POINTS")
    st.info("This is a MULTI-SELECT control. Click the field and choose several measurement points; selected points remain in the field as tags.")
    selected_labels = st.multiselect(
        "Measurement points (multiple selection enabled)",
        options=labels,
        default=[],
        placeholder="Click here and select multiple points...",
        key="multi_vibration_points"
    )

    selected_pairs = [label_to_pair[label] for label in selected_labels]
    st.write(f"**Selected: {len(selected_pairs)} measurement point(s)**")

    if not selected_pairs:
        st.warning("Select at least one measurement point. You can select multiple items.")
        st.stop()

    # Filter data for ALL selected points in one operation.
    selected_key_df = pd.DataFrame(
        selected_pairs, columns=["Measurement Point", "Unit"]
    ).drop_duplicates()
    selected_data = data.merge(
        selected_key_df,
        on=["Measurement Point", "Unit"],
        how="inner"
    ).copy()

    st.subheader("STEP 2 — CONFIRM SELECTED POINTS")
    st.dataframe(
        pd.DataFrame(selected_pairs, columns=["Measurement Point", "Unit"]),
        use_container_width=True,
        hide_index=True
    )

    # Historical series for every selected point.
    historical = {}
    for point, unit in selected_pairs:
        one = selected_data[
            (selected_data["Measurement Point"] == point)
            & (selected_data["Unit"] == unit)
        ]
        historical[f"{point} ({unit})"] = (
            one.set_index("Date")["Vibration"].sort_index().resample("MS").mean()
        )

    st.subheader("Historical monthly vibration – all selected points")
    st.line_chart(pd.DataFrame(historical))

    if st.button(
        f"Forecast all {len(selected_pairs)} selected point(s) for 12 months",
        type="primary",
        use_container_width=True
    ):
        forecast_table = {}
        summary_rows = []
        metric_tables = []
        validation_tables = []
        failed = []

        progress = st.progress(0)
        status = st.empty()

        for number, (point, unit) in enumerate(selected_pairs, start=1):
            point_label = f"{point} ({unit})"
            status.write(
                f"Processing point {number} of {len(selected_pairs)}: **{point_label}**"
            )

            one = selected_data[
                (selected_data["Measurement Point"] == point)
                & (selected_data["Unit"] == unit)
            ]

            try:
                forecast, metrics, validation, summary = forecast_one_point(one)

                # Each point becomes one column in the final consolidated table.
                forecast_table[point_label] = forecast

                summary_rows.append({
                    "Measurement Point": point_label,
                    **summary
                })

                metrics = metrics.copy()
                metrics.insert(0, "Measurement Point", point_label)
                metric_tables.append(metrics)

                validation.insert(0, "Measurement Point", point_label)
                validation_tables.append(validation)

            except Exception as error:
                failed.append({
                    "Measurement Point": point_label,
                    "Reason": str(error)
                })

            progress.progress(number / len(selected_pairs))

        status.write("Forecast processing completed.")

        if forecast_table:
            # Exactly 12 rows (months), one forecast column per successful point.
            combined = pd.DataFrame(forecast_table)
            combined.index.name = "Forecast Month"
            combined = combined.reset_index()
            combined["Forecast Month"] = combined["Forecast Month"].dt.strftime("%b-%Y")
            combined.insert(0, "Month No.", range(1, 13))
            value_columns = combined.columns[2:]
            combined[value_columns] = combined[value_columns].round(3)

            st.subheader("STEP 3 — CONSOLIDATED 12-MONTH FORECAST — ALL SELECTED POINTS")
            st.dataframe(
                combined,
                use_container_width=True,
                hide_index=True,
                height=460
            )

            st.download_button(
                "Download combined forecast CSV",
                combined.to_csv(index=False).encode("utf-8"),
                "All_Selected_Points_12_Month_Forecast.csv",
                "text/csv",
                use_container_width=True
            )

            st.subheader("Best model and accuracy – point-wise")
            st.dataframe(
                pd.DataFrame(summary_rows).round(3),
                use_container_width=True,
                hide_index=True
            )

            st.subheader("Performance of all five models – point-wise")
            all_metrics = pd.concat(metric_tables, ignore_index=True)
            st.dataframe(
                all_metrics.round(3),
                use_container_width=True,
                hide_index=True
            )

            st.download_button(
                "Download all model metrics CSV",
                all_metrics.to_csv(index=False).encode("utf-8"),
                "All_Selected_Points_Model_Metrics.csv",
                "text/csv"
            )

            st.subheader("Forecast trend – all selected points")
            st.line_chart(combined.set_index("Forecast Month")[value_columns])

            if validation_tables:
                st.subheader("Actual vs predicted – test data")
                st.dataframe(
                    pd.concat(validation_tables, ignore_index=True).round(3),
                    use_container_width=True,
                    hide_index=True
                )

        else:
            st.error("None of the selected points had sufficient data for forecasting.")

        if failed:
            st.warning("Some selected points could not be forecast.")
            st.dataframe(pd.DataFrame(failed), use_container_width=True, hide_index=True)

        st.info(
            "Each point is forecast independently. The model with the lowest MAE "
            "on its chronological 80:20 test split is selected for that point. "
            "Forecasts are monthly average vibration values. The accuracy score "
            "is derived from sMAPE and is not classification accuracy. Apply "
            "approved equipment-specific vibration limits separately."
        )

except Exception as exc:
    st.error(f"Unable to process workbook: {exc}")
