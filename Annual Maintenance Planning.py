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
            status TEXT, remarks TEXT, schedule_no TEXT, quantity REAL,
            unit_cost REAL, work_cost REAL, skilled INTEGER, semi_skilled INTEGER,
            unskilled INTEGER, high_skilled INTEGER, manpower_cost REAL,
            total_cost REAL, attachments TEXT
        )
    """)
    con.execute("""CREATE TABLE IF NOT EXISTS cost_master (
        id TEXT PRIMARY KEY, schedule_no TEXT, work_type TEXT, unit TEXT, unit_cost REAL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS manpower_master (
        category TEXT PRIMARY KEY, workers INTEGER, daily_wage REAL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS boq_master (
        item_no TEXT PRIMARY KEY, description TEXT, unit TEXT, boq_qty REAL,
        basic_rate REAL, effective_rate REAL
    )""")
    # Add enhanced fields to older databases without losing existing entries.
    cols = {r[1] for r in con.execute("PRAGMA table_info(daily_log)").fetchall()}
    for name, typ in [("schedule_no","TEXT"),("quantity","REAL"),("unit_cost","REAL"),
                      ("work_cost","REAL"),("skilled","INTEGER"),("semi_skilled","INTEGER"),
                      ("unskilled","INTEGER"),("high_skilled","INTEGER"),("manpower_cost","REAL"),
                      ("total_cost","REAL"),("attachments","TEXT"),("boq_item_no","TEXT"),
                      ("high_rate","REAL"),("skilled_rate","REAL"),("semi_rate","REAL"),("unskilled_rate","REAL")]:
        if name not in cols:
            con.execute(f"ALTER TABLE daily_log ADD COLUMN {name} {typ}")
    cols = {r[1] for r in con.execute("PRAGMA table_info(pm_schedule)").fetchall()}
    for name, typ in [("schedule_no","TEXT"),("estimated_cost","REAL DEFAULT 0")]:
        if name not in cols:
            con.execute(f"ALTER TABLE pm_schedule ADD COLUMN {name} {typ}")
    con.commit()
    return con

CON = db()

def query(sql, params=()):
    """Run a read-only SQL query and return its result as a DataFrame."""
    return pd.read_sql_query(sql, CON, params=params)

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
                    "actual_date": "", "work_done": "", "remarks": "",
                    "schedule_no": f"PM-{year}-{len(rows)+1:04d}", "estimated_cost": 0.0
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
    existing_gangs = st.number_input("Existing gangs available", min_value=0, max_value=100, value=4)
    target_jobs_per_day = st.number_input("Target average PM jobs per working day", min_value=0.1, max_value=20.0, value=2.7, step=0.1)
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

tab_upload, tab_plan, tab_daily, tab_log, tab_people, tab_costs, tab_history, tab_monthly = st.tabs([
    "1. Upload & Generate Plan", "2. Annual Plan & Gang Assessment",
    "3. Daily PM Execution", "4. Maintenance Data Log",
    "5. Manpower & Cost", "6. BOQ Cost Master", "7. Equipment History", "8. Monthly PDF Report"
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
        if avg_orders <= target_jobs_per_day:
            st.success(f"Average workload {avg_orders:.2f} jobs/day is within the target of {target_jobs_per_day:.2f}. The remaining daily gang slots are identified as idle capacity.")
        else:
            st.warning(f"Average workload {avg_orders:.2f} jobs/day exceeds the target of {target_jobs_per_day:.2f}. Review PM frequency and annual capacity.")
        c5,c6,c7 = st.columns(3)
        c5.metric("Peak PM orders on one day", peak_orders)
        c6.metric("Required gangs", required_gangs)
        c7.metric("Required manpower", required_manpower)

        if existing_gangs >= required_gangs:
            st.success(f"Available gangs ({existing_gangs}) are sufficient for the current date-wise PM loading.")
        else:
            st.error(f"Shortfall: {required_gangs-existing_gangs} gang(s). Available: {existing_gangs}; required: {required_gangs}.")
        st.caption("Gang requirement is calculated from the peak number of PM orders falling on the same date, divided by the configured daily order capacity per gang. This is a date-wise capacity check, not a task-duration study.")

        st.markdown("#### Date-wise PM loading and idle gang slots")
        all_days = pd.date_range(date(int(plan_year),1,1), date(int(plan_year),12,31))
        all_days = [d.date() for d in all_days if d.weekday()!=6 and d.date() not in holidays]
        load = pd.DataFrame({"Date":all_days})
        load["PM orders"] = load["Date"].map(lambda d:int(daily.get(d,0)))
        load["Required gangs"] = load["PM orders"].apply(lambda x: math.ceil(x/max(1,int(orders_per_gang))))
        load["Available gangs"] = int(existing_gangs)
        load["Idle gang slots"] = (int(existing_gangs)*int(orders_per_gang)-load["PM orders"]).clip(lower=0)
        load["Required manpower"] = load["Required gangs"] * int(gang_strength)
        peak = int(load["PM orders"].max()) if not load.empty else 0
        st.metric("Annual average PM jobs / working day", f"{total_orders/max(1,len(all_days)):.2f}",
                  help="Compare this with the 2.7 jobs/day planning benchmark.")
        st.metric("Total idle gang slots in year", int(load["Idle gang slots"].sum()))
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
    st.subheader("Maintenance Data Log")
    st.caption("Record PM, breakdown and overhaul work, cost, manpower deployment, photographs and reports.")
    pm_rows=load_schedule(int(plan_year))
    schedule_map={f"{r.schedule_no} | {r.equipment} | {r.planned_date}":r for r in pm_rows.itertuples()} if not pm_rows.empty else {}
    boq_items=CON.execute("SELECT item_no,description,unit,boq_qty,effective_rate FROM boq_master ORDER BY CAST(item_no AS INTEGER)").fetchall()
    boq_map={f"{r[0]} | {r[1]}":r for r in boq_items}
    selected_boq_label=st.selectbox("Select contract BOQ item",["Not linked to BOQ"]+list(boq_map),key="log_boq_item")
    selected_boq=boq_map.get(selected_boq_label)
    boq_rate=float(selected_boq[4]) if selected_boq else 0.0
    boq_unit=str(selected_boq[2]) if selected_boq else "Nos"
    if selected_boq:
        st.info(f"BOQ item {selected_boq[0]} | Unit: {boq_unit} | Contract quantity: {float(selected_boq[3]):,.2f} | Default effective rate: ₹{boq_rate:,.2f}")
    with st.form("maintenance_data_log",clear_on_submit=True):
        a,b,c=st.columns(3)
        work_date=a.date_input("Work date",value=date.today())
        order_type=b.selectbox("Order type",["PM","Breakdown maintenance","Overhauling","Other"])
        order_no=c.text_input("Work order number")
        schedule_label=st.selectbox("Linked PM schedule (optional)",["Not linked"]+list(schedule_map))
        chosen=schedule_map.get(schedule_label)
        equipment=st.text_input("Equipment",value=chosen.equipment if chosen else "")
        work_type=st.text_input("Type of work")
        d,e=st.columns(2)
        qty=d.number_input("Quantity",min_value=0.0,value=1.0)
        unit=e.text_input("Unit",value=boq_unit)
        unit_cost=st.number_input("BOQ effective rate (₹) — fetched default, editable",
                                  min_value=0.0,value=float(boq_rate))
        work_cost=qty*unit_cost
        st.write(f"**Work cost: ₹{work_cost:,.2f}**")
        st.markdown("**Manpower by worker category**")
        wage={cat:(CON.execute("SELECT daily_wage FROM manpower_master WHERE category=?",(cat,)).fetchone() or (0,))[0] for cat in ["High skilled","Skilled","Semi-skilled","Unskilled"]}
        cols=st.columns(4); workers={}
        for i,cat in enumerate(["High skilled","Skilled","Semi-skilled","Unskilled"]):
            with cols[i]:
                workers[cat]=st.number_input(f"{cat} workers",0,500,0,key=f"ml_{cat}")
                st.caption(f"₹{float(wage[cat]):,.2f}/day")
        manpower_cost=sum(workers[cat]*float(wage[cat]) for cat in workers)
        st.write(f"**Manpower cost: ₹{manpower_cost:,.2f}**")
        st.metric("Total order cost",f"₹{work_cost+manpower_cost:,.2f}")
        details=st.text_area("Work carried out / observations")
        status=st.selectbox("Status",["Completed","In progress","Pending"])
        remarks=st.text_input("Remarks")
        files=st.file_uploader("Attach photographs, overhauling reports, checklists or documents",
                               accept_multiple_files=True,type=["png","jpg","jpeg","pdf","doc","docx","xls","xlsx"])
        submitted=st.form_submit_button("Save maintenance data log",type="primary")
        if submitted:
            if not order_no.strip() or not equipment.strip():
                st.error("Work order number and equipment are required.")
            else:
                attach_dir=Path(__file__).resolve().parent/"maintenance_attachments"
                attach_dir.mkdir(exist_ok=True)
                saved=[]
                for f in files or []:
                    safe=re.sub(r"[^A-Za-z0-9_.-]+","_",f.name)
                    dest=attach_dir/f"{uuid.uuid4().hex[:8]}_{safe}"
                    dest.write_bytes(f.getbuffer())
                    saved.append(str(dest.relative_to(Path(__file__).resolve().parent)))
                schedule_no=chosen.schedule_no if chosen else ""
                CON.execute("""INSERT INTO daily_log
                    (id,work_date,order_type,order_no,equipment,manpower,gangs,work_details,status,remarks,
                     schedule_no,quantity,unit_cost,work_cost,skilled,semi_skilled,unskilled,high_skilled,
                     manpower_cost,total_cost,attachments,boq_item_no,high_rate,skilled_rate,semi_rate,unskilled_rate)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (str(uuid.uuid4()),work_date.isoformat(),order_type,order_no,equipment,
                     sum(workers.values()),0,details,status,remarks,schedule_no,qty,unit_cost,work_cost,
                     workers["Skilled"],workers["Semi-skilled"],workers["Unskilled"],workers["High skilled"],
                     manpower_cost,work_cost+manpower_cost,"|".join(saved),
                     str(selected_boq[0]) if selected_boq else "",
                     float(wage["High skilled"]),float(wage["Skilled"]),
                     float(wage["Semi-skilled"]),float(wage["Unskilled"])))
                CON.commit()
                st.success("Maintenance data log saved with attachments.")

    history=pd.read_sql_query("SELECT work_date,order_type,order_no,equipment,schedule_no,quantity,unit_cost,work_cost,manpower_cost,total_cost,status,remarks FROM daily_log ORDER BY work_date DESC",CON)
    st.markdown("#### Maintenance data log register")
    st.dataframe(history,use_container_width=True,hide_index=True)
    if not history.empty:
        st.download_button("Download maintenance data log",history.to_csv(index=False).encode(),
                           "Maintenance_Data_Log.csv","text/csv")

# ---------------- Manpower and cost ----------------
with tab_people:
    st.subheader("Manpower availability and monthly wage estimate")
    st.caption("Enter deployed/available headcount and daily wage for each category.")
    payable_days = st.number_input("Payable days per month", min_value=1, max_value=31, value=26)
    cats = ["High skilled", "Skilled", "Semi-skilled", "Unskilled"]
    saved = {r[0]:(int(r[1]),float(r[2])) for r in CON.execute(
        "SELECT category,workers,daily_wage FROM manpower_master").fetchall()}
    entries=[]
    cols=st.columns(4)
    defaults={"High skilled":1000.0,"Skilled":850.0,"Semi-skilled":700.0,"Unskilled":600.0}
    for i,cat in enumerate(cats):
        n0,w0=saved.get(cat,(0,defaults[cat]))
        with cols[i]:
            st.markdown(f"**{cat}**")
            n=st.number_input("Worker count",0,1000,n0,key=f"head_{cat}")
            w=st.number_input("Wage/day (₹)",0.0,100000.0,w0,50.0,key=f"wage_{cat}")
            entries.append((cat,n,w))
    if st.button("Save manpower and wage rates",type="primary"):
        for cat,n,w in entries:
            CON.execute("INSERT OR REPLACE INTO manpower_master VALUES (?,?,?)",(cat,int(n),float(w)))
        CON.commit()
        st.success("Manpower and wage master saved.")
    daily_cost=sum(n*w for _,n,w in entries)
    x,y,z=st.columns(3)
    x.metric("Total workers",sum(n for _,n,_ in entries))
    y.metric("Daily wage cost",f"₹{daily_cost:,.2f}")
    z.metric("Estimated monthly wage cost",f"₹{daily_cost*payable_days:,.2f}")
    st.dataframe(pd.DataFrame([{"Worker category":cat,"Count":n,"Wage/day (₹)":w,
        "Daily cost (₹)":n*w,"Monthly cost (₹)":n*w*payable_days} for cat,n,w in entries]),
        use_container_width=True,hide_index=True)

# ---------------- Schedule cost master ----------------
with tab_costs:
    st.subheader("BOQ Cost Master — import contract quantities and rates")
    st.write("Upload the BOQ cost workbook. The importer reads Item No., Description, Unit, BOQ Quantity, Rate and Effective Rate.")
    boq_file=st.file_uploader("Upload BOQ cost Excel",type=["xlsx"],key="boq_upload")
    if boq_file:
        try:
            raw_boq=pd.read_excel(boq_file,header=None)
            # The supplied BOQ layout has its data from row 5, columns A, B, C, D, H and I.
            # Detect valid item rows by numeric item number and non-empty description.
            records=[]
            for _,r in raw_boq.iterrows():
                try:
                    item=float(r.iloc[0])
                    desc=str(r.iloc[1]).strip()
                    unit=str(r.iloc[2]).strip()
                    qty=float(r.iloc[3])
                    basic=float(r.iloc[7]) if pd.notna(r.iloc[7]) else 0.0
                    effective=float(r.iloc[8]) if pd.notna(r.iloc[8]) else basic
                    if not desc or desc.lower()=="nan": continue
                    item_no=str(int(item)) if item.is_integer() else str(item)
                    records.append({"Item No":item_no,"Description":desc,"Unit":unit,
                                    "BOQ Qty":qty,"Rate (₹)":basic,"Effective Rate (₹)":effective})
                except (ValueError,TypeError,AttributeError,IndexError):
                    continue
            preview=pd.DataFrame(records)
            st.dataframe(preview,use_container_width=True,hide_index=True)
            st.caption(f"Detected {len(preview)} BOQ items. Effective Rate is used as the default execution rate.")
            if st.button("Import / replace BOQ master",type="primary"):
                if preview.empty:
                    st.error("No valid BOQ item rows found.")
                else:
                    CON.execute("DELETE FROM boq_master")
                    for r in preview.to_dict("records"):
                        CON.execute("INSERT INTO boq_master VALUES (?,?,?,?,?,?)",
                            (r["Item No"],r["Description"],r["Unit"],float(r["BOQ Qty"]),
                             float(r["Rate (₹)"]),float(r["Effective Rate (₹)"])))
                    CON.commit()
                    st.success(f"Imported {len(preview)} BOQ items.")
        except Exception as e:
            st.error(f"BOQ import failed: {e}")
    boq=query("SELECT item_no AS 'Item No', description AS Description, unit AS Unit, boq_qty AS 'BOQ Qty', basic_rate AS 'Rate (₹)', effective_rate AS 'Effective Rate (₹)' FROM boq_master ORDER BY CAST(item_no AS INTEGER)")
    if not boq.empty:
        contract_value=float((boq["BOQ Qty"]*boq["Effective Rate (₹)"]).sum())
        a,b=st.columns(2)
        a.metric("Total BOQ items",len(boq))
        b.metric("Total contract value",f"₹{contract_value:,.2f}")
        st.dataframe(boq,use_container_width=True,hide_index=True)
        st.download_button("Download BOQ master",boq.to_csv(index=False).encode(),"BOQ_Master.csv","text/csv")
    else:
        st.info("Upload and import the BOQ workbook to activate item-wise costing and contract execution tracking.")

# ---------------- Equipment history ----------------
with tab_history:
    st.subheader("Equipment History")
    pmh=load_schedule(int(plan_year))
    logh=pd.read_sql_query("SELECT * FROM daily_log ORDER BY work_date DESC",CON)
    names=set()
    if not pmh.empty: names.update(pmh["equipment"].dropna().astype(str))
    if not logh.empty: names.update(logh["equipment"].dropna().astype(str))
    if not names:
        st.info("Generate a PM plan or enter maintenance data to populate equipment history.")
    else:
        eq=st.selectbox("Select equipment",sorted(names))
        ep=pmh[pmh["equipment"]==eq] if not pmh.empty else pd.DataFrame()
        el=logh[logh["equipment"]==eq] if not logh.empty else pd.DataFrame()
        a,b,c=st.columns(3)
        a.metric("PM schedule entries",len(ep))
        b.metric("Maintenance log entries",len(el))
        c.metric("Recorded cost",f"₹{el['total_cost'].fillna(0).sum():,.2f}" if not el.empty and "total_cost" in el else "₹0")
        st.markdown("#### PM history")
        if not ep.empty: st.dataframe(ep,use_container_width=True,hide_index=True)
        else: st.info("No PM entries for this equipment.")
        st.markdown("#### Maintenance data log and attachments")
        if not el.empty:
            st.dataframe(el,use_container_width=True,hide_index=True)
            for r in el.itertuples():
                with st.expander(f"{r.work_date} | {r.order_type} | {r.order_no}"):
                    st.write(getattr(r,"work_details","") or "No work description entered.")
                    attachment_text=getattr(r,"attachments","") or ""
                    for rel in str(attachment_text).split("|"):
                        if not rel: continue
                        fpath=Path(__file__).resolve().parent/rel
                        if fpath.exists():
                            if fpath.suffix.lower() in [".png",".jpg",".jpeg"]:
                                st.image(str(fpath),use_container_width=True)
                            else:
                                st.download_button(f"Download {fpath.name}",fpath.read_bytes(),
                                    file_name=fpath.name,key=f"att_{r.id}_{fpath.name}")
        else: st.info("No maintenance log entries for this equipment.")


# ---------------- Monthly BOQ / manpower / contract report ----------------
with tab_monthly:
    st.subheader("Monthly BOQ execution and cost report")
    st.caption("Report includes monthly executed quantity, cumulative quantity, pending BOQ quantity, monthly work cost, manpower wages and overall contract execution.")
    boq=query("SELECT item_no,description,unit,boq_qty,effective_rate FROM boq_master ORDER BY CAST(item_no AS INTEGER)")
    logs=query("SELECT * FROM daily_log")
    if boq.empty:
        st.warning("Import the BOQ cost workbook in the BOQ Cost Master tab first.")
    else:
        today=date.today()
        r1,r2=st.columns(2)
        report_year=r1.number_input("Report year",2020,2100,int(year),key="report_year")
        report_month=r2.selectbox("Report month",list(range(1,13)),index=today.month-1,key="report_month")
        month_start=date(int(report_year),int(report_month),1)
        month_end=(date(int(report_year)+1,1,1)-timedelta(days=1)) if int(report_month)==12 else (date(int(report_year),int(report_month)+1,1)-timedelta(days=1))
        if logs.empty:
            month_logs=pd.DataFrame()
            cumulative_logs=pd.DataFrame()
        else:
            logs["work_date"]=pd.to_datetime(logs["work_date"],errors="coerce")
            month_logs=logs[(logs["work_date"]>=pd.Timestamp(month_start))&(logs["work_date"]<=pd.Timestamp(month_end))]
            cumulative_logs=logs[logs["work_date"]<=pd.Timestamp(month_end)]
        boq_rows=[]
        for r in boq.itertuples(index=False):
            item=str(r.item_no)
            m=month_logs[month_logs.get("boq_item_no",pd.Series(dtype=str)).astype(str)==item] if not month_logs.empty else pd.DataFrame()
            c=cumulative_logs[cumulative_logs.get("boq_item_no",pd.Series(dtype=str)).astype(str)==item] if not cumulative_logs.empty else pd.DataFrame()
            month_qty=float(m["quantity"].fillna(0).sum()) if not m.empty else 0.0
            cumulative_qty=float(c["quantity"].fillna(0).sum()) if not c.empty else 0.0
            pending=max(0.0,float(r.boq_qty)-cumulative_qty)
            rate=float(r.effective_rate or 0)
            boq_rows.append({"Item No":item,"Description":r.description,"Unit":r.unit,
                "BOQ Qty":float(r.boq_qty),"Month Qty":month_qty,"Cumulative Qty":cumulative_qty,
                "Pending Qty":pending,"Rate (₹)":rate,"Month Work Cost (₹)":month_qty*rate,
                "Cumulative Work Cost (₹)":cumulative_qty*rate})
        report_df=pd.DataFrame(boq_rows)
        contract_value=float((boq["boq_qty"]*boq["effective_rate"]).sum())
        month_work_cost=float(month_logs["work_cost"].fillna(0).sum()) if not month_logs.empty else 0.0
        month_manpower_cost=float(month_logs["manpower_cost"].fillna(0).sum()) if not month_logs.empty else 0.0
        month_total_cost=float(month_logs["total_cost"].fillna(0).sum()) if not month_logs.empty else 0.0
        wage_breakdown=[]
        if not month_logs.empty:
            for cat,count_col,rate_col in [
                ("High skilled","high_skilled","high_rate"),
                ("Skilled","skilled","skilled_rate"),
                ("Semi-skilled","semi_skilled","semi_rate"),
                ("Unskilled","unskilled","unskilled_rate")]:
                if count_col in month_logs and rate_col in month_logs:
                    wage_value=(month_logs[count_col].fillna(0)*month_logs[rate_col].fillna(0)).sum()
                else:
                    wage_value=0
                wage_breakdown.append({"Category":cat,"Monthly wage cost (₹)":float(wage_value)})
        cumulative_work_cost=float(report_df["Cumulative Work Cost (₹)"].sum())
        execution_pct=(cumulative_work_cost/contract_value*100) if contract_value else 0.0
        m1,m2,m3,m4=st.columns(4)
        m1.metric("Monthly manpower wages",f"₹{month_manpower_cost:,.2f}")
        m2.metric("Monthly work cost",f"₹{month_work_cost:,.2f}")
        m3.metric("Total monthly cost",f"₹{month_total_cost:,.2f}")
        m4.metric("Contract execution",f"{execution_pct:.2f}%")
        st.markdown("#### BOQ item-wise quantity balance")
        st.dataframe(report_df,use_container_width=True,hide_index=True)
        st.markdown("#### Monthly cost summary")
        st.write(f"**Contract BOQ value:** ₹{contract_value:,.2f}")
        st.write(f"**Monthly work cost:** ₹{month_work_cost:,.2f}")
        st.write(f"**Monthly manpower wages:** ₹{month_manpower_cost:,.2f}")
        if wage_breakdown:
            st.dataframe(pd.DataFrame(wage_breakdown),use_container_width=True,hide_index=True)
        st.write(f"**Total monthly expenditure:** ₹{month_total_cost:,.2f}")
        st.write(f"**Cumulative work execution value:** ₹{cumulative_work_cost:,.2f}")
        st.write(f"**Overall contract execution:** {execution_pct:.2f}%")
        st.caption("Contract execution percentage is calculated using cumulative executed BOQ value divided by total BOQ contract value. Quantities are summed from all saved maintenance log entries linked to each BOQ item. Avoid logging the same work twice.")
        # PDF report generation with ReportLab.
        if st.button("Generate monthly BOQ and cost PDF",type="primary"):
            try:
                from reportlab.lib import colors
                from reportlab.lib.pagesizes import A4, landscape
                from reportlab.lib.styles import getSampleStyleSheet
                from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
                from reportlab.lib.units import mm
                pdf_path=APP_DIR/f"Monthly_Maintenance_Report_{report_year}_{int(report_month):02d}.pdf"
                doc=SimpleDocTemplate(str(pdf_path),pagesize=landscape(A4),rightMargin=12*mm,leftMargin=12*mm,topMargin=12*mm,bottomMargin=12*mm)
                styles=getSampleStyleSheet()
                story=[Paragraph(f"Monthly Maintenance & BOQ Execution Report — {month_start.strftime('%B %Y')}",styles["Title"]),
                       Spacer(1,5*mm)]
                summary=[
                    ["Contract BOQ Value",f"Rs. {contract_value:,.2f}","Monthly Work Cost",f"Rs. {month_work_cost:,.2f}"],
                    ["Monthly Manpower Wages",f"Rs. {month_manpower_cost:,.2f}","Total Monthly Cost",f"Rs. {month_total_cost:,.2f}"],
                    ["Cumulative Work Value",f"Rs. {cumulative_work_cost:,.2f}","Contract Execution",f"{execution_pct:.2f}%"]
                ]
                stbl=Table(summary,colWidths=[42*mm,48*mm,42*mm,48*mm])
                stbl.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.4,colors.grey),("BACKGROUND",(0,0),(0,-1),colors.whitesmoke),
                    ("BACKGROUND",(2,0),(2,-1),colors.whitesmoke),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("FONTSIZE",(0,0),(-1,-1),8),("BOTTOMPADDING",(0,0),(-1,-1),6),("TOPPADDING",(0,0),(-1,-1),6)]))
                story += [stbl,Spacer(1,4*mm),Paragraph("Monthly Manpower Wage Breakdown",styles["Heading2"])]
                wage_table=[["Worker Category","Monthly Wage Cost (Rs.)"]]
                for wr in wage_breakdown:
                    wage_table.append([wr["Category"],f'{wr["Monthly wage cost (₹)"]:,.2f}'])
                if len(wage_table)>1:
                    wtbl=Table(wage_table,colWidths=[55*mm,55*mm])
                    wtbl.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.35,colors.grey),("BACKGROUND",(0,0),(-1,0),colors.whitesmoke),("FONTSIZE",(0,0),(-1,-1),8)]))
                    story += [wtbl,Spacer(1,4*mm)]
                story += [Paragraph("BOQ Item-wise Execution and Pending Quantity",styles["Heading2"])]
                table_data=[["Item","Description","Unit","BOQ Qty","Month Qty","Cumulative Qty","Pending Qty","Rate (Rs.)","Month Cost (Rs.)"]]
                for rr in report_df.itertuples(index=False):
                    table_data.append([rr[0],str(rr[1])[:36],rr[2],f"{rr[3]:,.2f}",f"{rr[4]:,.2f}",f"{rr[5]:,.2f}",f"{rr[6]:,.2f}",f"{rr[7]:,.2f}",f"{rr[8]:,.2f}"])
                tbl=Table(table_data,repeatRows=1,colWidths=[13*mm,49*mm,13*mm,20*mm,20*mm,24*mm,22*mm,24*mm,27*mm])
                tbl.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#23415A")),("TEXTCOLOR",(0,0),(-1,0),colors.white),
                    ("GRID",(0,0),(-1,-1),0.25,colors.grey),("FONTSIZE",(0,0),(-1,-1),6.5),("VALIGN",(0,0),(-1,-1),"MIDDLE"),
                    ("ALIGN",(3,1),(-1,-1),"RIGHT"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.whitesmoke]),
                    ("TOPPADDING",(0,0),(-1,-1),3),("BOTTOMPADDING",(0,0),(-1,-1),3)]))
                story += [tbl,Spacer(1,5*mm),Paragraph("Contract Execution Summary",styles["Heading2"])]
                bottom_data=[
                    ["Total Contract BOQ Value",f"Rs. {contract_value:,.2f}"],
                    ["Cumulative Executed BOQ Value",f"Rs. {cumulative_work_cost:,.2f}"],
                    ["Overall Contract Execution",f"{execution_pct:.2f}%"],
                    ["Monthly Work Cost",f"Rs. {month_work_cost:,.2f}"],
                    ["Monthly Manpower Wages",f"Rs. {month_manpower_cost:,.2f}"],
                    ["Total Monthly Expenditure",f"Rs. {month_total_cost:,.2f}"]
                ]
                bottom_tbl=Table(bottom_data,colWidths=[75*mm,60*mm])
                bottom_tbl.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.4,colors.grey),
                    ("BACKGROUND",(0,0),(0,-1),colors.whitesmoke),("FONTSIZE",(0,0),(-1,-1),8),
                    ("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5)]))
                story += [bottom_tbl,Spacer(1,3*mm),Paragraph("Note: Pending BOQ quantity = BOQ quantity less cumulative quantity booked up to the report month end. Contract execution percentage is value-weighted.",styles["Italic"])]
                doc.build(story)
                st.success("Monthly PDF report generated.")
                st.download_button("Download monthly PDF report",pdf_path.read_bytes(),file_name=pdf_path.name,mime="application/pdf")
            except Exception as e:
                st.error(f"PDF generation failed: {e}")


st.divider()
st.caption("Data is stored in a local SQLite database (pm_planning.db) alongside this app. For multi-user deployment, use a shared database such as PostgreSQL/Supabase instead of local SQLite.")
