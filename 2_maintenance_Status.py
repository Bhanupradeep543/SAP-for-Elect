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
    "Record maintenance activities, materials consumed and photographs. "
    "Search historical work by date, work order, unit, area or equipment."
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


def build_records_dataframe(records):
    """Create a table view without binary image data."""
    columns = [
        "Record ID",
        "Date",
        "Work Order Number",
        "Unit / Stage / Area",
        "Equipment",
        "Works Carried Out",
        "Material Consumed",
        "Number of Images",
        "Entered On",
    ]
    rows = []
    for record in records:
        rows.append({
            "Record ID": record["record_id"],
            "Date": record["work_date"],
            "Work Order Number": record["work_order"],
            "Unit / Stage / Area": record["unit_area"],
            "Equipment": record["equipment"],
            "Works Carried Out": record["work_done"],
            "Material Consumed": record["material"],
            "Number of Images": len(record["images"]),
            "Entered On": record["entered_on"],
        })
    return pd.DataFrame(rows, columns=columns)


def make_excel_bytes(records):
    """Create an Excel work register; images are included in the ZIP package separately."""
    output = io.BytesIO()
    df = build_records_dataframe(records)
    with pd.ExcelWriter(output, engine="openpyxl", date_format="dd-mm-yyyy") as writer:
        df.to_excel(writer, index=False, sheet_name="Maintenance Work Log")
        ws = writer.sheets["Maintenance Work Log"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        widths = {
            "A": 38, "B": 15, "C": 20, "D": 24, "E": 28,
            "F": 60, "G": 45, "H": 16, "I": 22,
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
    """Package the Excel log and all uploaded photographs."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("Maintenance_Work_Log.xlsx", make_excel_bytes(records))
        for record in records:
            folder = f"Photos/{record['record_id']}/"
            for index, photo in enumerate(record["images"], start=1):
                safe_name = photo["name"].replace("/", "_").replace("\\", "_")
                archive.writestr(
                    f"{folder}{index:02d}_{safe_name}",
                    photo["data"],
                )
        readme = (
            "Maintenance Work Log export\\n"
            "The Excel workbook contains the maintenance records.\\n"
            "Photographs are stored under Photos/<Record ID>/.\\n"
            "Use the Record ID in the workbook to match a record to its photographs.\\n"
        )
        archive.writestr("README.txt", readme)
    output.seek(0)
    return output.getvalue()


# ------------------------------------------------------------
# Data entry form
# ------------------------------------------------------------
st.header("1. Maintenance Engineer Data Entry")

form_version = st.session_state.maintenance_form_version

with st.form(key=f"maintenance_entry_form_{form_version}", clear_on_submit=True):
    c1, c2 = st.columns(2)

    with c1:
        work_date = st.date_input(
            "Date of maintenance work",
            value=date.today(),
            help="Select the date on which the maintenance activity was carried out.",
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
        equipment = st.text_input(
            "Equipment",
            placeholder="e.g. BFP 1A / CW Pump 2B / ID Fan 1",
        )
        material = st.text_area(
            "Material Consumed",
            placeholder="Enter material description, quantity and unit. Example: Bearing 6318 – 1 No.; grease – 2 kg",
            height=105,
        )

    work_done = st.text_area(
        "Works Carried Out",
        placeholder="Describe the maintenance activity, observations, defects identified, corrective actions and trial results...",
        height=170,
    )

    uploaded_photos = st.file_uploader(
        "Upload work photographs",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=True,
        help="You can upload multiple photographs for one work order.",
    )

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
            missing_fields.append("Equipment")
        if not clean_text(work_done):
            missing_fields.append("Works Carried Out")

        if missing_fields:
            st.error("Please complete: " + ", ".join(missing_fields))
        else:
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
                "work_order": clean_text(work_order),
                "unit_area": clean_text(unit_area),
                "equipment": clean_text(equipment),
                "work_done": clean_text(work_done),
                "material": clean_text(material),
                "images": image_items,
                "entered_on": datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
            }

            # Avoid an accidental duplicate submission for the same order/equipment/date.
            duplicate = any(
                r["work_date"] == new_record["work_date"]
                and r["work_order"].casefold() == new_record["work_order"].casefold()
                and r["equipment"].casefold() == new_record["equipment"].casefold()
                for r in st.session_state.maintenance_work_records
            )

            if duplicate:
                st.warning(
                    "A record already exists for this Work Order Number, Equipment and Date. "
                    "No duplicate record was added."
                )
            else:
                st.session_state.maintenance_work_records.append(new_record)
                st.session_state.maintenance_form_version += 1
                st.success(
                    f"Maintenance record saved successfully. "
                    f"Record ID: {new_record['record_id']}"
                )
                st.rerun()


# ------------------------------------------------------------
# Search, sort and display historical work
# ------------------------------------------------------------
st.markdown("---")
st.header("2. Search & View Maintenance History")

records = st.session_state.maintenance_work_records

if not records:
    st.info(
        "No maintenance records have been fetched yet. Complete the data-entry form "
        "and click 'Fetch Data / Save Maintenance Record'."
    )
else:
    all_df = build_records_dataframe(records)

    k1, k2, k3 = st.columns(3)
    k1.metric("Total work records", f"{len(records):,}")
    k2.metric("Equipment covered", f"{all_df['Equipment'].nunique():,}")
    k3.metric(
        "Photographs uploaded",
        f"{sum(len(r['images']) for r in records):,}",
    )

    f1, f2, f3 = st.columns(3)

    with f1:
        equipment_options = ["All"] + sorted(all_df["Equipment"].dropna().unique().tolist())
        selected_equipment = st.selectbox("Filter by Equipment", equipment_options)

    with f2:
        unit_options = ["All"] + sorted(all_df["Unit / Stage / Area"].dropna().unique().tolist())
        selected_unit = st.selectbox("Filter by Unit / Stage / Area", unit_options)

    with f3:
        work_order_search = st.text_input("Search Work Order Number")

    f4, f5 = st.columns(2)
    with f4:
        date_values = [r["work_date"] for r in records]
        min_date = min(date_values)
        max_date = max(date_values)
        date_range = st.date_input(
            "Filter by work date",
            value=(min_date, max_date),
            min_value=min_date,
            max_value=max_date,
        )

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

    filtered_records = list(records)

    if selected_equipment != "All":
        filtered_records = [
            r for r in filtered_records if r["equipment"] == selected_equipment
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
        filtered_records.sort(key=lambda r: (r["work_date"], r["entered_on"]), reverse=True)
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

    st.markdown("### Equipment-wise work details and photographs")

    if not filtered_records:
        st.warning("No records match the selected filters.")
    else:
        for record in filtered_records:
            heading = (
                f"{record['work_date'].strftime('%d-%m-%Y')} | "
                f"{record['equipment']} | WO: {record['work_order']}"
            )
            with st.expander(heading, expanded=False):
                d1, d2 = st.columns(2)
                with d1:
                    st.markdown(f"**Work Order Number:** {record['work_order']}")
                    st.markdown(f"**Unit / Stage / Area:** {record['unit_area']}")
                    st.markdown(f"**Equipment:** {record['equipment']}")
                with d2:
                    st.markdown(f"**Date:** {record['work_date'].strftime('%d-%m-%Y')}")
                    st.markdown(f"**Record ID:** `{record['record_id']}`")
                    st.markdown(f"**Entered On:** {record['entered_on']}")

                st.markdown("**Works Carried Out**")
                st.write(record["work_done"] or "Not entered")

                st.markdown("**Material Consumed**")
                st.write(record["material"] or "Not entered")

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
st.header("3. Download Maintenance Records")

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
            "🗂️ Download Work Log + Photographs (ZIP)",
            data=make_complete_zip(records),
            file_name="NTPC_Maintenance_Work_Log_with_Photos.zip",
            mime="application/zip",
            type="primary",
            use_container_width=True,
        )

    st.caption(
        "The Excel file contains the work log. The ZIP contains the same Excel file "
        "plus all photographs, grouped by Record ID."
    )
else:
    st.info("Download options will appear after at least one maintenance record is saved.")


st.caption(
    "Storage note: records and photographs are held in the active Streamlit session. "
    "Download the ZIP regularly to keep a permanent local copy. Uploads are not automatically "
    "written to GitHub or a permanent database."
)
