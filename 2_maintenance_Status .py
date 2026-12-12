import io
import uuid
import zipfile
from datetime import date, datetime

import pandas as pd
import streamlit as st

# ------------------------------------------------------------
# Page setup
# ------------------------------------------------------------
st.set_page_config(
    page_title="Maintenance Work History | NTPC Korba",
    page_icon="🛠️",
    layout="wide",
)

st.title("🛠️ Maintenance Work Execution & History")
st.caption(
    "Record maintenance activities, report type, equipment details, materials consumed, "
    "supporting reports and photographs. Search and download historical work records."
)

# Each saved record is held in this browser session.
if "maintenance_work_records" not in st.session_state:
    st.session_state.maintenance_work_records = []

if "maintenance_form_version" not in st.session_state:
    st.session_state.maintenance_form_version = 0


# ------------------------------------------------------------
# Utility functions
# ------------------------------------------------------------
def clean_text(value):
    return str(value).strip() if value is not None else ""


def safe_filename(filename):
    """Prevent uploaded filenames from creating folders inside the ZIP."""
    return filename.replace("/", "_").replace("\\", "_")


def build_records_dataframe(records):
    """Create a table view without binary file data."""
    columns = [
        "Record ID",
        "Date",
        "Report Type",
        "Work Order Number",
        "Unit / Stage / Area",
        "Equipment Name",
        "Functional Location",
        "Works Carried Out",
        "Material Consumed",
        "Number of Report Files",
        "Number of Photographs",
        "Entered On",
    ]
    rows = []
    for record in records:
        rows.append({
            "Record ID": record["record_id"],
            "Date": record["work_date"],
            "Report Type": record["report_type"],
            "Work Order Number": record["work_order"],
            "Unit / Stage / Area": record["unit_area"],
            "Equipment Name": record["equipment"],
            "Functional Location": record.get("functional_location", ""),
            "Works Carried Out": record["work_done"],
            "Material Consumed": record["material"],
            "Number of Report Files": len(record["report_files"]),
            "Number of Photographs": len(record["images"]),
            "Entered On": record["entered_on"],
        })
    return pd.DataFrame(rows, columns=columns)


def make_excel_bytes(records):
    """Create an Excel work register; uploaded files are packaged separately in ZIP."""
    output = io.BytesIO()
    df = build_records_dataframe(records)

    with pd.ExcelWriter(output, engine="openpyxl", date_format="dd-mm-yyyy") as writer:
        df.to_excel(writer, index=False, sheet_name="Maintenance Work Log")
        ws = writer.sheets["Maintenance Work Log"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

        widths = {
            "A": 38, "B": 15, "C": 30, "D": 20, "E": 26, "F": 28,
            "G": 28, "H": 60, "I": 45, "J": 20, "K": 20, "L": 22,
        }
        for col, width in widths.items():
            ws.column_dimensions[col].width = width

        for row in ws.iter_rows(min_row=2):
            for cell in row:
                if cell.column == 2 and cell.value:
                    cell.number_format = "DD-MM-YYYY"

    output.seek(0)
    return output.getvalue()


def make_complete_zip(records):
    """Package the Excel log, supporting report files and photographs."""
    output = io.BytesIO()

    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("Maintenance_Work_Log.xlsx", make_excel_bytes(records))

        for record in records:
            record_folder = record["record_id"]

            for index, report in enumerate(record["report_files"], start=1):
                archive.writestr(
                    f"Reports/{record_folder}/{index:02d}_{safe_filename(report['name'])}",
                    report["data"],
                )

            for index, photo in enumerate(record["images"], start=1):
                archive.writestr(
                    f"Photographs/{record_folder}/{index:02d}_{safe_filename(photo['name'])}",
                    photo["data"],
                )

        readme = (
            "NTPC Maintenance Work Log Export\n"
            "---------------------------------\n"
            "Maintenance_Work_Log.xlsx contains the maintenance records.\n"
            "Supporting reports are stored under Reports/<Record ID>/.\n"
            "Photographs are stored under Photographs/<Record ID>/.\n"
            "Use the Record ID in the Excel workbook to match files to a record.\n"
        )
        archive.writestr("README.txt", readme)

    output.seek(0)
    return output.getvalue()


# ------------------------------------------------------------
# Equipment master upload
# ------------------------------------------------------------
st.header("1. Upload Equipment Master")

st.write(
    "Upload the equipment master file containing Equipment Name and Functional Location. "
    "The equipment names from this file will populate the Equipment Name dropdown "
    "in the maintenance entry form."
)

master_file = st.file_uploader(
    "Upload Equipment Name & Functional Location file",
    type=["xlsx", "xls", "csv"],
    accept_multiple_files=False,
    help="Supported formats: Excel (.xlsx/.xls) and CSV. The file must contain equipment "
         "name and functional location columns.",
    key="equipment_master_uploader",
)

equipment_master = pd.DataFrame()
equipment_to_fl = {}

if master_file is not None:
    try:
        file_bytes = master_file.getvalue()
        if master_file.name.lower().endswith(".csv"):
            equipment_master = pd.read_csv(io.BytesIO(file_bytes))
        else:
            equipment_master = pd.read_excel(io.BytesIO(file_bytes))

        if equipment_master.empty:
            st.error("The uploaded equipment master file is empty.")
        else:
            # Normalize headers for automatic identification.
            def normalize_header(value):
                return str(value).strip().lower().replace("_", " ").replace("-", " ")

            header_lookup = {
                normalize_header(column): column
                for column in equipment_master.columns
            }

            equipment_aliases = [
                "equipment name", "equipment", "equipment description",
                "equipment short text", "equipment text", "description"
            ]
            functional_location_aliases = [
                "functional location", "functional location name",
                "functional location description", "fl", "funct loc"
            ]

            detected_equipment = next(
                (header_lookup[name] for name in equipment_aliases if name in header_lookup),
                None,
            )
            detected_fl = next(
                (header_lookup[name] for name in functional_location_aliases if name in header_lookup),
                None,
            )

            st.caption("Please confirm the columns from your uploaded master file.")
            m1, m2 = st.columns(2)
            columns_available = equipment_master.columns.tolist()

            with m1:
                equipment_column = st.selectbox(
                    "Column containing Equipment Name",
                    columns_available,
                    index=columns_available.index(detected_equipment)
                    if detected_equipment in columns_available else 0,
                    key="equipment_master_equipment_column",
                )

            with m2:
                fl_default_index = (
                    columns_available.index(detected_fl)
                    if detected_fl in columns_available else
                    (1 if len(columns_available) > 1 else 0)
                )
                functional_location_column = st.selectbox(
                    "Column containing Functional Location",
                    columns_available,
                    index=fl_default_index,
                    key="equipment_master_fl_column",
                )

            if equipment_column == functional_location_column:
                st.error("Select two different columns for Equipment Name and Functional Location.")
            else:
                master_clean = equipment_master[[equipment_column, functional_location_column]].copy()
                master_clean.columns = ["Equipment Name", "Functional Location"]
                master_clean = master_clean.dropna(subset=["Equipment Name"])
                master_clean["Equipment Name"] = master_clean["Equipment Name"].astype(str).str.strip()
                master_clean["Functional Location"] = master_clean["Functional Location"].fillna("").astype(str).str.strip()
                master_clean = master_clean[master_clean["Equipment Name"] != ""]
                master_clean = master_clean.drop_duplicates(subset=["Equipment Name"], keep="first")

                equipment_to_fl = dict(zip(
                    master_clean["Equipment Name"],
                    master_clean["Functional Location"]
                ))
                equipment_master = master_clean

                st.success(
                    f"Equipment master loaded: {len(equipment_master):,} unique equipment names."
                )
                st.dataframe(
                    equipment_master,
                    use_container_width=True,
                    hide_index=True,
                )
                st.session_state["equipment_master_mapping"] = equipment_to_fl
                st.session_state["equipment_master_names"] = sorted(equipment_to_fl.keys())

    except Exception as exc:
        st.error(
            "Unable to read the equipment master file. Please check that it is a valid "
            f"Excel or CSV file. Details: {exc}"
        )

# Reuse the latest loaded master list during the current Streamlit session.
equipment_to_fl = st.session_state.get("equipment_master_mapping", {})
equipment_names = st.session_state.get("equipment_master_names", [])

if not equipment_names:
    st.warning(
        "Upload the Equipment Name & Functional Location master file to enable "
        "equipment selection from the master list. You can still use the manual entry option."
    )

# ------------------------------------------------------------
# Data entry form
# ------------------------------------------------------------
st.header("2. Maintenance Engineer Data Entry")

report_types = [
    "OH Report",
    "Protocol",
    "Standard Maintenance Procedure",
    "JSA",
    "Vibration Analysis",
]

form_version = st.session_state.maintenance_form_version

equipment_choices = ["-- Select Equipment --"] + equipment_names + ["Other / Manual Entry"]
selected_equipment = st.selectbox(
    "Equipment Name",
    equipment_choices,
    key=f"equipment_select_{form_version}",
)

if selected_equipment == "Other / Manual Entry":
    equipment = st.text_input(
        "Enter Equipment Name Manually",
        placeholder="Enter equipment name or tag number",
        key=f"manual_equipment_{form_version}",
    )
    functional_location = st.text_input(
        "Functional Location",
        placeholder="Enter functional location if available",
        key=f"manual_fl_{form_version}",
    )
elif selected_equipment == "-- Select Equipment --":
    equipment = ""
    functional_location = ""
    st.info("Select an equipment name from the uploaded master list.")
else:
    equipment = selected_equipment
    functional_location = equipment_to_fl.get(selected_equipment, "")
    st.text_input(
        "Functional Location (fetched from Equipment Master)",
        value=functional_location,
        disabled=True,
        key=f"selected_fl_{form_version}",
    )

with st.form(key=f"maintenance_entry_form_{form_version}", clear_on_submit=True):
    c1, c2 = st.columns(2)

    with c1:
        work_date = st.date_input(
            "Date of maintenance work",
            value=date.today(),
            help="Select the date on which the maintenance activity was carried out.",
        )
        report_type = st.selectbox(
            "Type of Report",
            report_types,
            help="Select the category of maintenance report being submitted.",
        )
        work_order = st.text_input(
            "Work Order Number",
            placeholder="Enter SAP PM order number",
        )
        unit_area = st.text_input(
            "Unit / Stage / Area",
            placeholder="e.g. Unit 1 / Stage II / Coal Handling Plant",
        )

    with c2:
        st.text_input(
            "Selected Equipment Name",
            value=equipment,
            disabled=True,
            key=f"equipment_display_{form_version}",
        )
        st.text_input(
            "Functional Location",
            value=functional_location,
            disabled=True,
            key=f"functional_location_display_{form_version}",
        )
        material = st.text_area(
            "Material Consumed",
            placeholder="Enter material description, quantity and unit. Example: Bearing 6318 – 1 No.; grease – 2 kg",
            height=105,
        )

    work_done = st.text_area(
        "Works Carried Out",
        placeholder=(
            "Describe the maintenance activity, observations, defects identified, "
            "corrective actions and trial results..."
        ),
        height=170,
    )

    st.markdown("#### Upload supporting report file(s)")
    uploaded_reports = st.file_uploader(
        "Upload report documents",
        type=["pdf", "doc", "docx", "xls", "xlsx", "csv", "txt", "ppt", "pptx"],
        accept_multiple_files=True,
        help="Upload inspection reports, breakdown reports, RCA reports, test reports, Excel sheets, etc.",
        key=f"report_uploader_{form_version}",
    )

    st.markdown("#### Upload work photographs")
    uploaded_photos = st.file_uploader(
        "Upload photographs",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=True,
        help="You can upload multiple photographs for one maintenance record.",
        key=f"photo_uploader_{form_version}",
    )

    if uploaded_reports:
        st.caption(f"{len(uploaded_reports)} report file(s) selected.")
        for report in uploaded_reports:
            st.write(f"📄 {report.name} ({report.size / 1024:.1f} KB)")

    if uploaded_photos:
        st.caption(f"{len(uploaded_photos)} photograph(s) selected.")
        preview_cols = st.columns(min(len(uploaded_photos), 4))
        for index, photo in enumerate(uploaded_photos):
            with preview_cols[index % len(preview_cols)]:
                st.image(photo, caption=photo.name, use_container_width=True)

    submitted = st.form_submit_button(
        "📥 Fetch Data / Save Maintenance Record",
        type="primary",
        use_container_width=True,
    )

    if submitted:
        missing_fields = []
        if not clean_text(work_order):
            missing_fields.append("Work Order Number")
        if not clean_text(unit_area):
            missing_fields.append("Unit / Stage / Area")
        if not clean_text(equipment):
            missing_fields.append("Equipment Name")
        if not clean_text(work_done):
            missing_fields.append("Works Carried Out")

        if missing_fields:
            st.error("Please complete: " + ", ".join(missing_fields))
        else:
            report_items = []
            for report in uploaded_reports or []:
                report_items.append({
                    "name": report.name,
                    "type": report.type or "application/octet-stream",
                    "data": report.getvalue(),
                })

            image_items = []
            for photo in uploaded_photos or []:
                image_items.append({
                    "name": photo.name,
                    "type": photo.type or "application/octet-stream",
                    "data": photo.getvalue(),
                })

            new_record = {
                "record_id": str(uuid.uuid4()),
                "work_date": work_date,
                "report_type": report_type,
                "work_order": clean_text(work_order),
                "unit_area": clean_text(unit_area),
                "equipment": clean_text(equipment),
                "functional_location": clean_text(functional_location),
                "work_done": clean_text(work_done),
                "material": clean_text(material),
                "report_files": report_items,
                "images": image_items,
                "entered_on": datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
            }

            # Avoid accidental duplicate submission for the same order/equipment/date.
            duplicate = any(
                r["work_date"] == new_record["work_date"]
                and r["work_order"].casefold() == new_record["work_order"].casefold()
                and r["equipment"].casefold() == new_record["equipment"].casefold()
                for r in st.session_state.maintenance_work_records
            )

            if duplicate:
                st.warning(
                    "A record already exists for this Work Order Number, Equipment Name "
                    "and Date. No duplicate record was added."
                )
            else:
                st.session_state.maintenance_work_records.append(new_record)
                st.session_state.maintenance_form_version += 1
                st.success(
                    "Maintenance record saved successfully. "
                    f"Record ID: {new_record['record_id']}"
                )
                st.rerun()


# ------------------------------------------------------------
# Search, sort and display historical work
# ------------------------------------------------------------
st.markdown("---")
st.header("3. Search & View Maintenance History")

records = st.session_state.maintenance_work_records

if not records:
    st.info(
        "No maintenance records have been saved yet. Complete the data-entry form "
        "and click 'Fetch Data / Save Maintenance Record'."
    )
else:
    all_df = build_records_dataframe(records)

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total work records", f"{len(records):,}")
    k2.metric("Equipment covered", f"{all_df['Equipment Name'].nunique():,}")
    k3.metric("Report files uploaded", f"{sum(len(r['report_files']) for r in records):,}")
    k4.metric("Photographs uploaded", f"{sum(len(r['images']) for r in records):,}")

    f1, f2, f3 = st.columns(3)

    with f1:
        equipment_options = ["All"] + sorted(all_df["Equipment Name"].dropna().unique().tolist())
        selected_equipment = st.selectbox("Filter by Equipment Name", equipment_options)

    with f2:
        report_options = ["All"] + sorted(all_df["Report Type"].dropna().unique().tolist())
        selected_report_type = st.selectbox("Filter by Report Type", report_options)

    with f3:
        unit_options = ["All"] + sorted(all_df["Unit / Stage / Area"].dropna().unique().tolist())
        selected_unit = st.selectbox("Filter by Unit / Stage / Area", unit_options)

    f4, f5 = st.columns(2)
    with f4:
        work_order_search = st.text_input("Search Work Order Number")

    with f5:
        sort_option = st.selectbox(
            "Sort records by",
            [
                "Latest date first",
                "Oldest date first",
                "Equipment A to Z",
                "Work Order Number",
                "Unit / Stage / Area",
            ],
        )

    date_values = [r["work_date"] for r in records]
    min_date = min(date_values)
    max_date = max(date_values)
    date_range = st.date_input(
        "Filter by work date",
        value=(min_date, max_date),
        min_value=min_date,
        max_value=max_date,
    )

    filtered_records = list(records)

    if selected_equipment != "All":
        filtered_records = [
            r for r in filtered_records if r["equipment"] == selected_equipment
        ]

    if selected_report_type != "All":
        filtered_records = [
            r for r in filtered_records if r["report_type"] == selected_report_type
        ]

    if selected_unit != "All":
        filtered_records = [
            r for r in filtered_records if r["unit_area"] == selected_unit
        ]

    if work_order_search.strip():
        term = work_order_search.strip().casefold()
        filtered_records = [
            r for r in filtered_records if term in r["work_order"].casefold()
        ]

    if isinstance(date_range, tuple) and len(date_range) == 2:
        start_date, end_date = date_range
        filtered_records = [
            r for r in filtered_records if start_date <= r["work_date"] <= end_date
        ]

    if sort_option == "Latest date first":
        filtered_records.sort(
            key=lambda r: (r["work_date"], r["entered_on"]), reverse=True
        )
    elif sort_option == "Oldest date first":
        filtered_records.sort(key=lambda r: (r["work_date"], r["entered_on"]))
    elif sort_option == "Equipment A to Z":
        filtered_records.sort(key=lambda r: (r["equipment"].casefold(), r["work_date"]))
    elif sort_option == "Work Order Number":
        filtered_records.sort(key=lambda r: r["work_order"].casefold())
    elif sort_option == "Unit / Stage / Area":
        filtered_records.sort(key=lambda r: (r["unit_area"].casefold(), r["work_date"]))

    st.subheader(f"Filtered records: {len(filtered_records):,}")
    filtered_df = build_records_dataframe(filtered_records)
    st.dataframe(
        filtered_df.drop(columns=["Record ID", "Entered On"]),
        use_container_width=True,
        hide_index=True,
    )

    st.markdown("### Equipment-wise work details, reports and photographs")

    if not filtered_records:
        st.warning("No records match the selected filters.")
    else:
        for record in filtered_records:
            heading = (
                f"{record['work_date'].strftime('%d-%m-%Y')} | "
                f"{record['equipment']} | {record['report_type']} | "
                f"WO: {record['work_order']}"
            )
            with st.expander(heading, expanded=False):
                d1, d2 = st.columns(2)
                with d1:
                    st.markdown(f"**Report Type:** {record['report_type']}")
                    st.markdown(f"**Work Order Number:** {record['work_order']}")
                    st.markdown(f"**Unit / Stage / Area:** {record['unit_area']}")
                    st.markdown(f"**Equipment Name:** {record['equipment']}")
                    st.markdown(
                        f"**Functional Location:** {record.get('functional_location', '') or 'Not available'}"
                    )
                with d2:
                    st.markdown(f"**Date:** {record['work_date'].strftime('%d-%m-%Y')}")
                    st.markdown(f"**Record ID:** `{record['record_id']}`")
                    st.markdown(f"**Entered On:** {record['entered_on']}")

                st.markdown("**Works Carried Out**")
                st.write(record["work_done"] or "Not entered")

                st.markdown("**Material Consumed**")
                st.write(record["material"] or "Not entered")

                st.markdown(f"**Supporting Report Files ({len(record['report_files'])})**")
                if record["report_files"]:
                    for index, report in enumerate(record["report_files"], start=1):
                        st.download_button(
                            label=f"⬇️ Download {report['name']}",
                            data=report["data"],
                            file_name=report["name"],
                            mime=report["type"],
                            key=f"report_{record['record_id']}_{index}",
                        )
                else:
                    st.caption("No supporting report files were attached.")

                st.markdown(f"**Photographs ({len(record['images'])})**")
                if record["images"]:
                    image_cols = st.columns(min(len(record["images"]), 3))
                    for index, photo in enumerate(record["images"]):
                        with image_cols[index % len(image_cols)]:
                            st.image(
                                photo["data"],
                                caption=photo["name"],
                                use_container_width=True,
                            )
                else:
                    st.caption("No photographs were attached to this record.")


# ------------------------------------------------------------
# Export
# ------------------------------------------------------------
st.markdown("---")
st.header("4. Download Maintenance Records")

if records:
    e1, e2 = st.columns(2)

    with e1:
        st.download_button(
            "📗 Download Excel Work Log",
            data=make_excel_bytes(records),
            file_name="NTPC_Maintenance_Work_Log.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )

    with e2:
        st.download_button(
            "🗂️ Download Work Log + Reports + Photographs (ZIP)",
            data=make_complete_zip(records),
            file_name="NTPC_Maintenance_Work_Log_with_Attachments.zip",
            mime="application/zip",
            type="primary",
            use_container_width=True,
        )

    st.caption(
        "The Excel file contains the work register and report metadata. "
        "The ZIP contains the Excel file plus all uploaded report documents and photographs, "
        "grouped by Record ID."
    )
else:
    st.info("Download options will appear after at least one maintenance record is saved.")


st.caption(
    "Storage note: records and uploaded files are held only in the active Streamlit session. "
    "They are not permanently saved to GitHub or a database. Download the ZIP regularly, "
    "or connect persistent storage (for example, Supabase) before deploying for multi-user use."
)
