import streamlit as st
import pandas as pd
import sqlite3
import math
import re
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DB_PATH = APP_DIR / "pm_planning.db"

st.set_page_config(page_title="Annual PM Planning & Monitoring", page_icon="🛠️", layout="wide")

# ------------------------- Database -------------------------
def db():
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.execute("""
        CREATE TABLE IF NOT EXISTS pm_schedule (
            id TEXT PRIMARY KEY, plan_year INTEGER, equipment TEXT, frequency TEXT,
            occurrence INTEGER, planned_date TEXT, status TEXT DEFAULT 'Pending',
            manpower INTEGER DEFAULT 4, actual_date TEXT, work_done TEXT DEFAULT '',
            remarks TEXT DEFAULT ''
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS daily_log (
            id TEXT PRIMARY KEY, work_date TEXT, order_type TEXT, order_no TEXT,
            equipment TEXT, manpower INTEGER, gangs INTEGER, work_details TEXT,
            status TEXT, remarks TEXT
        )
    """)
    con.commit()
    return con

CON = db()

# ------------------------- Helpers -------------------------
def parse_frequency(value):
    """Return recurrence intervals in weeks. Annual frequencies are represented by 52."""
    s = str(value).upper().replace(" ", "")
    if s in ("1YR", "1YEAR", "12M", "12MONTH", "YEARLY"):
        return [52]
    matches = re.findall(r"(\d+)\s*W", s)
    if matches:
        return [int(x) for x in matches]
    raise ValueError(f"Unsupported frequency: {value}")

def working_day(d, holidays):
    while d.weekday() == 6 or d in holidays:  # Sunday = 6
        d += timedelta(days=1)
    return d

def load_schedule(year):
    return pd.read_sql_query(
        "SELECT * FROM pm_schedule WHERE plan_year=? ORDER BY planned_date, equipment",
        CON, params=(year,)
    )

def make_schedule(source, year, holidays, start_date, default_manpower):
    rows = []
    year_end = date(year, 12, 31)
    for idx, row in source.reset_index(drop=True).iterrows():
        equipment = str(row["Equipment"]).strip()
        frequency = str(row["frequency"]).strip()
        intervals = parse_frequency(frequency)
        occurrence_dates = set()
        # Stagger equipment across each recurrence cycle so all equipment does not
        # fall due on the same date. The offset is deterministic for repeatability.
        if intervals == [52]:
            span = max(1, (year_end - start_date).days + 1)
            offset_days = int((idx * span) / max(1, len(source)))
            occurrence_dates.add(start_date + timedelta(days=offset_days))
        else:
            for weeks in intervals:
                cycle_days = weeks * 7
                offset_days = int((idx % max(1, cycle_days)) * cycle_days / max(1, min(len(source), cycle_days)))
                d = start_date + timedelta(days=offset_days)
                while d <= year_end:
                    occurrence_dates.add(d)
                    d += timedelta(weeks=weeks)
        # If a weekly interval is beyond the selected year, no order is generated.
        for occ, due in enumerate(sorted(occurrence_dates), 1):
            due = working_day(due, holidays)
            if due.year == year:
                rows.append({
                    "id": str(uuid.uuid4()), "plan_year": year,
                    "equipment": equipment, "frequency": frequency,
                    "occurrence": occ, "planned_date": due.isoformat(),
                    "status": "Pending", "manpower": int(default_manpower),
                    "actual_date": "", "work_done": "", "remarks": ""
                })
    return pd.DataFrame(rows)

def save_schedule(df, year):
    CON.execute("DELETE FROM pm_schedule WHERE plan_year=?", (year,))
    if not df.empty:
        df.to_sql("pm_schedule", CON, if_exists="append", index=False)
    CON.commit()

def update_status(row):
    CON.execute("""UPDATE pm_schedule SET status=?, manpower=?, actual_date=?,
                   work_done=?, remarks=? WHERE id=?""",
                (row["status"], int(row["manpower"]), str(row.get("actual_date", "")),
                 str(row.get("work_done", "")), str(row.get("remarks", "")), row["id"]))
    CON.commit()

def next_working_day(d, holidays):
    return working_day(d + timedelta(days=1), holidays)

def fmt_date(value):
    try:
        return pd.to_datetime(value).date()
    except Exception:
        return None

# ------------------------- Header -------------------------
st.title("🛠️ Annual PM Planning & Maintenance Monitoring")
st.caption("Equipment-wise PM calendar • Gang requirement • Daily execution • Carry-forward • Breakdown & overhaul tracking")

with st.sidebar:
    st.header("Planning configuration")
    plan_year = st.number_input("Planning year", min_value=2020, max_value=2100, value=date.today().year, step=1)
    start_date = st.date_input("PM cycle start date", value=date(int(plan_year), 1, 1))
    default_manpower = st.number_input("Default manpower required per PM order", min_value=1, max_value=100, value=4)
    gang_strength = st.number_input("Manpower available in one gang", min_value=1, max_value=50, value=4)
    orders_per_gang = st.number_input("PM orders one gang can complete per working day", min_value=1, max_value=20, value=1)
    existing_gangs = st.number_input("Existing gangs available", min_value=0, max_value=100, value=2)
    st.divider()
    st.caption("Enter up to 8 public holidays. Sundays are excluded automatically.")
    holiday_dates = []
    for i in range(1, 9):
        h = st.date_input(f"Public holiday {i}", value=None, key=f"holiday_{i}")
        if h:
            holiday_dates.append(h)
    if len(set(holiday_dates)) != len(holiday_dates):
        st.warning("Duplicate holiday dates are counted only once.")
    holidays = set(holiday_dates)
    if len(holidays) > 8:
        st.error("Maximum 8 distinct public holidays are allowed.")
    st.caption("Assumption: one PM order is one job. Gang capacity is the number of orders completed by one gang per working day.")

tab_upload, tab_plan, tab_daily, tab_log = st.tabs([
    "1. Upload & Generate Plan", "2. Annual Plan & Gang Assessment",
    "3. Daily PM Execution", "4. Breakdown / Overhaul Log"
])

# ------------------------- Upload -------------------------
with tab_upload:
    st.subheader("Upload equipment and PM frequency")
    uploaded = st.file_uploader("Upload Excel file (.xlsx)", type=["xlsx"], key="pm_upload")
    if uploaded:
        try:
            xls = pd.ExcelFile(uploaded)
            sheet = st.selectbox("Select worksheet", xls.sheet_names)
            raw = pd.read_excel(uploaded, sheet_name=sheet)
            st.write("Preview of uploaded data")
            st.dataframe(raw.head(15), use_container_width=True)
            required = {"Equipment", "frequency"}
            if not required.issubset(set(raw.columns)):
                st.error("The Excel file must contain columns named exactly: Equipment and frequency.")
            else:
                clean = raw[["Equipment", "frequency"]].dropna().copy()
                clean["Equipment"] = clean["Equipment"].astype(str).str.strip()
                clean["frequency"] = clean["frequency"].astype(str).str.strip()
                st.success(f"{len(clean)} PM entries covering {clean['Equipment'].nunique()} unique equipment names.")
                st.info("Repeated equipment rows are retained as separate PM entries, as present in the source workbook.")
                if st.button("Generate / Replace annual PM schedule", type="primary"):
                    if len(holidays) > 8:
                        st.error("Please limit public holidays to 8.")
                    elif start_date.year != int(plan_year):
                        st.error("PM cycle start date must be within the selected planning year.")
                    else:
                        try:
                            plan = make_schedule(clean, int(plan_year), holidays, start_date, default_manpower)
                            save_schedule(plan, int(plan_year))
                            st.success(f"Generated {len(plan)} PM order instances for {plan_year}.")
                        except Exception as e:
                            st.error(f"Could not generate plan: {e}")
        except Exception as e:
            st.error(f"Unable to read workbook: {e}")
    else:
        st.info("Upload the Excel workbook to generate the annual schedule. Existing saved schedules remain available in the other tabs.")

# ------------------------- Annual plan -------------------------
with tab_plan:
    st.subheader("Annual PM workload and gang assessment")
    plan = load_schedule(int(plan_year))
    if plan.empty:
        st.info("No schedule found for this year. Upload the Excel file and generate the schedule first.")
    else:
        plan["planned_date"] = pd.to_datetime(plan["planned_date"])
        total_orders = len(plan)
        workdays = sum(1 for d in pd.date_range(date(int(plan_year),1,1), date(int(plan_year),12,31))
                       if d.weekday() != 6 and d.date() not in holidays)
        daily = plan.groupby(plan["planned_date"].dt.date).size()
        peak_orders = int(daily.max()) if len(daily) else 0
        required_gangs = math.ceil(peak_orders / max(1, int(orders_per_gang)))
        required_manpower = required_gangs * int(gang_strength)
        avg_orders = total_orders / max(1, workdays)
        c1,c2,c3,c4 = st.columns(4)
        c1.metric("Total PM orders", total_orders)
        c2.metric("Unique equipment", plan["equipment"].nunique())
        c3.metric("Working days", workdays)
        c4.metric("Average PM orders / day", f"{avg_orders:.2f}")
        c5,c6,c7 = st.columns(3)
        c5.metric("Peak PM orders on one day", peak_orders)
        c6.metric("Required gangs", required_gangs)
        c7.metric("Required manpower", required_manpower)

        if existing_gangs >= required_gangs:
            st.success(f"Available gangs ({existing_gangs}) are sufficient for the current date-wise PM loading.")
        else:
            st.error(f"Shortfall: {required_gangs-existing_gangs} gang(s). Available: {existing_gangs}; required: {required_gangs}.")
        st.caption("Gang requirement is calculated from the peak number of PM orders falling on the same date, divided by the configured daily order capacity per gang. This is a date-wise capacity check, not a task-duration study.")

        st.markdown("#### Date-wise PM loading")
        load = daily.rename("PM orders").reset_index().rename(columns={"planned_date":"Date"})
        load["Required gangs"] = load["PM orders"].apply(lambda x: math.ceil(x/max(1,int(orders_per_gang))))
        load["Required manpower"] = load["Required gangs"] * int(gang_strength)
        st.dataframe(load, use_container_width=True, hide_index=True)
        st.markdown("#### Equipment-wise PM count")
        eq = plan.groupby(["equipment","frequency"]).size().reset_index(name="Annual PM orders")
        st.dataframe(eq.sort_values("Annual PM orders", ascending=False), use_container_width=True, hide_index=True)
        st.download_button("Download annual PM schedule (CSV)",
                           plan.to_csv(index=False).encode("utf-8"),
                           file_name=f"PM_Annual_Schedule_{plan_year}.csv", mime="text/csv")
        st.download_button("Download date-wise gang loading (CSV)",
                           load.to_csv(index=False).encode("utf-8"),
                           file_name=f"PM_Gang_Loading_{plan_year}.csv", mime="text/csv")

# ------------------------- Daily execution -------------------------
with tab_daily:
    st.subheader("Daily PM order completion and carry-forward")
    plan = load_schedule(int(plan_year))
    if plan.empty:
        st.info("Generate an annual PM schedule first.")
    else:
        filter_date = st.date_input("Show orders planned up to / on date", value=date.today(), key="daily_filter")
        show_all = st.checkbox("Show all PM orders for the selected year", value=False)
        if show_all:
            view = plan.copy()
        else:
            view = plan[plan["planned_date"] <= filter_date.isoformat()].copy()
        st.caption("Change status to Completed or Not completed. Add actual manpower and work details, then save. Pending / not-completed jobs can be carried forward.")
        if not view.empty:
            editable = view[["id","planned_date","equipment","frequency","occurrence","status","manpower","actual_date","work_done","remarks"]].copy()
            edited = st.data_editor(
                editable, use_container_width=True, hide_index=True,
                disabled=["id","planned_date","equipment","frequency","occurrence"],
                column_config={
                    "status": st.column_config.SelectboxColumn("Status", options=["Pending","Completed","Not completed"], required=True),
                    "manpower": st.column_config.NumberColumn("Manpower used / required", min_value=1, max_value=200, step=1),
                    "actual_date": st.column_config.TextColumn("Actual completion date (YYYY-MM-DD)"),
                    "work_done": st.column_config.TextColumn("Daily work carried out", width="large"),
                    "remarks": st.column_config.TextColumn("Remarks", width="medium")
                }, key="pm_editor"
            )
            if st.button("Save PM execution updates", type="primary"):
                for _, r in edited.iterrows():
                    update_status(r)
                st.success("PM execution records saved.")
                st.rerun()
        else:
            st.info("No PM orders found for this date filter.")

        st.markdown("#### Carry forward incomplete PM orders")
        st.warning("Carry-forward moves every 'Not completed' order to the next available working date after its current planned date. It does not delete the original order or create a duplicate.")
        if st.button("Carry forward all not-completed PM orders"):
            pending = plan[plan["status"] == "Not completed"].copy()
            if pending.empty:
                st.info("No not-completed PM orders to carry forward.")
            else:
                pending = pending.sort_values(["planned_date","equipment"])
                # Carry-forward sequentially across working days, respecting configured gang capacity.
                daily_used = {}
                for _, r in pending.iterrows():
                    d = fmt_date(r["planned_date"])
                    d = next_working_day(d, holidays)
                    while daily_used.get(d,0) >= int(existing_gangs)*int(orders_per_gang) and existing_gangs > 0:
                        d = next_working_day(d, holidays)
                    if existing_gangs == 0:
                        st.error("No existing gangs are entered. Increase existing gangs before carrying forward.")
                        break
                    daily_used[d] = daily_used.get(d,0)+1
                    CON.execute("UPDATE pm_schedule SET planned_date=?, status='Pending' WHERE id=?",
                                (d.isoformat(), r["id"]))
                CON.commit()
                st.success(f"Carried forward {len(pending)} not-completed PM order(s) to the next available working dates.")
                st.rerun()

        st.markdown("#### PM execution summary")
        fresh = load_schedule(int(plan_year))
        counts = fresh["status"].value_counts().to_dict()
        a,b,c = st.columns(3)
        a.metric("Completed", counts.get("Completed",0))
        b.metric("Not completed", counts.get("Not completed",0))
        c.metric("Pending", counts.get("Pending",0))

# ------------------------- Breakdown / overhaul -------------------------
with tab_log:
    st.subheader("Record breakdown maintenance and overhauling orders")
    with st.form("maintenance_log_form", clear_on_submit=True):
        d1,d2,d3 = st.columns(3)
        work_date = d1.date_input("Work date", value=date.today())
        order_type = d2.selectbox("Order type", ["Breakdown maintenance", "Overhauling", "Other"])
        order_no = d3.text_input("Work order number")
        d4,d5,d6 = st.columns(3)
        equipment = d4.text_input("Equipment")
        manpower = d5.number_input("Manpower deployed", min_value=0, max_value=500, value=4)
        gangs = d6.number_input("Gangs deployed", min_value=0, max_value=100, value=1)
        work_details = st.text_area("Work carried out / scope")
        status = st.selectbox("Status", ["Completed", "In progress", "Pending"])
        remarks = st.text_input("Remarks")
        submitted = st.form_submit_button("Save maintenance work order", type="primary")
        if submitted:
            if not order_no.strip() or not equipment.strip():
                st.error("Enter at least the work order number and equipment.")
            else:
                CON.execute("""INSERT INTO daily_log VALUES (?,?,?,?,?,?,?,?,?,?)""",
                            (str(uuid.uuid4()), work_date.isoformat(), order_type, order_no,
                             equipment, int(manpower), int(gangs), work_details, status, remarks))
                CON.commit()
                st.success("Maintenance work order saved.")

    st.markdown("#### Breakdown / overhaul history")
    logs = pd.read_sql_query("SELECT * FROM daily_log ORDER BY work_date DESC", CON)
    if logs.empty:
        st.info("No breakdown or overhaul entries recorded yet.")
    else:
        st.dataframe(logs, use_container_width=True, hide_index=True)
        st.download_button("Download maintenance work log (CSV)", logs.to_csv(index=False).encode("utf-8"),
                           file_name="Breakdown_Overhaul_Work_Log.csv", mime="text/csv")

st.divider()
st.caption("Data is stored in a local SQLite database (pm_planning.db) alongside this app. For multi-user deployment, use a shared database such as PostgreSQL/Supabase instead of local SQLite.")
