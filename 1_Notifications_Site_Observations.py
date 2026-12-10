import io
from datetime import date

import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Notifications & Site Observations | NTPC Korba",
    page_icon="📋",
    layout="wide",
)

st.title("📋 Notifications & Site Observations")
st.caption("Upload SAP notifications, edit descriptions, select records to fetch, and add new site observations to the master register.")

REQUIRED_COLUMNS = ["Notif.date", "Description", "Functional Loc.", "equipment"]
MASTER_COLUMNS = REQUIRED_COLUMNS.copy()
MASTER_FILE_NAME = "Master_Notifications_Data.xlsx"


def read_notification_excel(uploaded_file):
    """Read the first worksheet and retain only the four required columns."""
    uploaded_file.seek(0)
    df = pd.read_excel(uploaded_file, engine="openpyxl")
    df.columns = [str(col).strip() for col in df.columns]
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing))

    df = df[REQUIRED_COLUMNS].copy()
    df["Notif.date"] = pd.to_datetime(
        df["Notif.date"], errors="coerce", dayfirst=True
    ).dt.date
    for col in ["Description", "Functional Loc.", "equipment"]:
        df[col] = df[col].fillna("").astype(str).str.strip()
    return df


def clean_master_frame(df):
    """Enforce the master workbook's exact four-column structure."""
    if df is None or df.empty:
        return pd.DataFrame(columns=MASTER_COLUMNS)
    df = df.copy()
    for col in MASTER_COLUMNS:
        if col not in df.columns:
            df[col] = None
    result = df[MASTER_COLUMNS].copy()
    result["Notif.date"] = pd.to_datetime(
        result["Notif.date"], errors="coerce", dayfirst=True
    ).dt.date
    for col in ["Description", "Functional Loc.", "equipment"]:
        result[col] = result[col].fillna("").astype(str).str.strip()
    return result


def make_excel_download(df):
    """Build the master workbook in memory; no server disk is required."""
    output = io.BytesIO()
    export_df = clean_master_frame(df)
    with pd.ExcelWriter(output, engine="openpyxl", date_format="dd-mm-yyyy") as writer:
        export_df.to_excel(writer, index=False, sheet_name="Master Notifications")
        ws = writer.sheets["Master Notifications"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for col_letter, width in {"A": 15, "B": 65, "C": 30, "D": 20}.items():
            ws.column_dimensions[col_letter].width = width
    output.seek(0)
    return output.getvalue()


def append_to_master(rows):
    """Append rows to the session master, avoiding exact duplicate records."""
    rows = clean_master_frame(rows)
    if rows.empty:
        return 0

    has_content = (
        rows["Notif.date"].notna()
        | rows["Description"].ne("")
        | rows["Functional Loc."].ne("")
        | rows["equipment"].ne("")
    )
    rows = rows.loc[has_content].copy()
    if rows.empty:
        return 0

    current = clean_master_frame(st.session_state.master_data)
    combined = pd.concat([current, rows], ignore_index=True)
    combined = combined.drop_duplicates(subset=MASTER_COLUMNS, keep="first")
    added = len(combined) - len(current)
    st.session_state.master_data = clean_master_frame(combined.reset_index(drop=True))
    return max(added, 0)


# Initialise page data in this browser session.
if "master_data" not in st.session_state:
    st.session_state.master_data = pd.DataFrame(columns=MASTER_COLUMNS)
if "uploaded_notifications" not in st.session_state:
    st.session_state.uploaded_notifications = None
if "upload_name" not in st.session_state:
    st.session_state.upload_name = ""
if "observation_form_reset" not in st.session_state:
    st.session_state.observation_form_reset = 0
if "notification_editor_version" not in st.session_state:
    st.session_state.notification_editor_version = 0


# Optional: reload a previously downloaded master workbook.
with st.expander("Load an existing Master Notifications Data.xlsx (optional)"):
    existing_master_file = st.file_uploader(
        "Upload your previously downloaded master workbook",
        type=["xlsx"],
        key="existing_master_upload",
    )
    if st.button("Load existing master workbook", key="load_existing_master"):
        if existing_master_file is None:
            st.warning("Please select an existing master Excel workbook first.")
        else:
            try:
                existing_df = pd.read_excel(existing_master_file, engine="openpyxl")
                existing_df.columns = [str(c).strip() for c in existing_df.columns]
                missing = [c for c in MASTER_COLUMNS if c not in existing_df.columns]
                if missing:
                    st.error("Master workbook is missing columns: " + ", ".join(missing))
                else:
                    st.session_state.master_data = clean_master_frame(existing_df)
                    st.success(f"Loaded {len(st.session_state.master_data):,} master records.")
            except Exception as exc:
                st.error(f"Could not load the master workbook: {exc}")


# 1. Upload SAP notifications.
st.header("1. Upload SAP Notifications")
uploaded_file = st.file_uploader(
    "Upload SAP notification Excel file",
    type=["xlsx"],
    key="notification_excel_upload",
    help="Required headers: Notif.date, Description, Functional Loc., equipment.",
)

if uploaded_file is not None and st.session_state.upload_name != uploaded_file.name:
    try:
        st.session_state.uploaded_notifications = read_notification_excel(uploaded_file)
        st.session_state.upload_name = uploaded_file.name
        st.session_state.notification_editor_version += 1
    except Exception as exc:
        st.session_state.uploaded_notifications = None
        st.session_state.upload_name = ""
        st.error(f"Unable to process the Excel file: {exc}")

notification_df = st.session_state.uploaded_notifications

if notification_df is not None:
    st.success(f"{len(notification_df):,} notification rows loaded from {st.session_state.upload_name}.")
    st.write("Only the four requested columns are shown. Edit **Description**, tick **Fetch** for the rows to transfer, then click the fetch button.")

    editor_source = notification_df.copy()
    editor_source["Fetch"] = False  # Fetch checkbox appears at the end of each row.

    edited_notifications = st.data_editor(
        editor_source,
        key=f"notification_editor_{st.session_state.notification_editor_version}",
        use_container_width=True,
        hide_index=True,
        num_rows="fixed",
        column_config={
            "Fetch": st.column_config.CheckboxColumn(
                "Fetch",
                help="Tick to add this record to the master register.",
                default=False,
            ),
            "Notif.date": st.column_config.DateColumn(
                "Notif.date", format="DD-MM-YYYY", disabled=True
            ),
            "Description": st.column_config.TextColumn(
                "Description",
                help="Editable notification description.",
                width="large",
            ),
            "Functional Loc.": st.column_config.TextColumn(
                "Functional Loc.", disabled=True
            ),
            "equipment": st.column_config.TextColumn(
                "equipment", disabled=True
            ),
        },
        disabled=["Notif.date", "Functional Loc.", "equipment"],
    )

    selected_rows = edited_notifications.loc[
        edited_notifications["Fetch"].eq(True), MASTER_COLUMNS
    ].copy()

    c1, c2 = st.columns(2)
    c1.metric("Uploaded notifications", f"{len(edited_notifications):,}")
    c2.metric("Rows selected to fetch", f"{len(selected_rows):,}")

    if st.button(
        "⬇️ Fetch selected rows to Master Data",
        type="primary",
        disabled=selected_rows.empty,
        use_container_width=True,
    ):
        added = append_to_master(selected_rows)
        if added:
            st.success(f"{added:,} new row(s) added to the master register.")
        else:
            st.info("No new rows were added. The selected records may already exist.")

        # Keep edited descriptions for the next run and clear Fetch selections.
        revised = edited_notifications[MASTER_COLUMNS].copy()
        st.session_state.uploaded_notifications = clean_master_frame(revised)
        st.session_state.notification_editor_version += 1
        st.rerun()
else:
    st.info("Upload an Excel file to display the four required notification columns.")


# 2. Add new site observations through four tabs.
st.markdown("---")
st.header("2. Add New Site Observations")
st.write("Enter the observation details in the four tabs, then add the completed record to the master register.")

reset_id = st.session_state.observation_form_reset
tab_date, tab_equipment, tab_location, tab_description = st.tabs(
    ["📅 Date", "⚙️ Equipment", "📍 Functional Location", "📝 Description"]
)

with tab_date:
    observation_date = st.date_input(
        "Observation date", value=date.today(), key=f"obs_date_{reset_id}"
    )
with tab_equipment:
    observation_equipment = st.text_input(
        "Equipment number / tag",
        placeholder="Enter equipment number or tag",
        key=f"obs_equipment_{reset_id}",
    )
with tab_location:
    observation_location = st.text_input(
        "Functional location",
        placeholder="Enter functional location",
        key=f"obs_location_{reset_id}",
    )
with tab_description:
    observation_description = st.text_area(
        "Site observation / description",
        placeholder="Enter the site observation details",
        height=150,
        key=f"obs_description_{reset_id}",
    )

if st.button("➕ Add observation to Master Data", type="primary", use_container_width=True):
    if not observation_equipment.strip():
        st.error("Please enter the equipment number / tag.")
    elif not observation_location.strip():
        st.error("Please enter the functional location.")
    elif not observation_description.strip():
        st.error("Please enter the observation description.")
    else:
        new_observation = pd.DataFrame([{
            "Notif.date": observation_date,
            "Description": observation_description.strip(),
            "Functional Loc.": observation_location.strip(),
            "equipment": observation_equipment.strip(),
        }])
        added = append_to_master(new_observation)
        if added:
            st.success("Site observation added to the master register.")
        else:
            st.info("This observation already exists in the master register.")
        st.session_state.observation_form_reset += 1
        st.rerun()


# 3. Master notification register and Excel download.
st.markdown("---")
st.header("3. Master Notifications Data")
master_df = clean_master_frame(st.session_state.master_data)
st.session_state.master_data = master_df

m1, m2 = st.columns(2)
m1.metric("Total records in master register", f"{len(master_df):,}")
m2.metric("Unique equipment", f"{master_df['equipment'].replace('', pd.NA).nunique():,}")

if master_df.empty:
    st.info("No records have been fetched yet. Select uploaded notifications or add a site observation.")
else:
    st.dataframe(master_df, use_container_width=True, hide_index=True)
    st.download_button(
        "📥 Download Master_Notifications_Data.xlsx",
        data=make_excel_download(master_df),
        file_name=MASTER_FILE_NAME,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
        use_container_width=True,
    )

st.caption(
    "Streamlit Cloud session storage is temporary. Download the master workbook after updates. "
    "To continue in a later session, upload the previously downloaded master workbook using "
    "the optional loader at the top of this page."
)
