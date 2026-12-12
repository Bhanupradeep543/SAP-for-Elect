import io
import uuid
import zipfile
from datetime import date

import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Notifications & Site Observations | NTPC Korba",
    page_icon="📋",
    layout="wide",
)

st.title("📋 Notifications & Site Observations")
st.caption(
    "Upload SAP notifications, maintain the master register, and record site observations "
    "with equipment details and photographs."
)

REQUIRED_COLUMNS = ["Notif.date", "Description", "Functional Loc.", "equipment"]
MASTER_COLUMNS = REQUIRED_COLUMNS + ["Photograph"]
MASTER_FILE_NAME = "Master_Notifications_Data.xlsx"


# -------------------------------------------------------------------
# Utility functions
# -------------------------------------------------------------------
def read_notification_excel(uploaded_file):
    """Read SAP notification data and retain the required columns."""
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

    df["Photograph"] = ""
    return df[MASTER_COLUMNS]


def clean_master_frame(df):
    """Normalize the master register structure."""
    if df is None or df.empty:
        return pd.DataFrame(columns=MASTER_COLUMNS)

    result = df.copy()
    for col in MASTER_COLUMNS:
        if col not in result.columns:
            result[col] = ""

    result = result[MASTER_COLUMNS].copy()
    result["Notif.date"] = pd.to_datetime(
        result["Notif.date"], errors="coerce", dayfirst=True
    ).dt.date

    for col in ["Description", "Functional Loc.", "equipment", "Photograph"]:
        result[col] = result[col].fillna("").astype(str).str.strip()

    return result


def normalize_header(value):
    return (
        str(value).strip().lower()
        .replace("_", " ")
        .replace("-", " ")
        .replace(".", " ")
    )


def load_equipment_master(uploaded_file):
    """Read equipment and functional location mapping from Excel or CSV."""
    if uploaded_file.name.lower().endswith(".csv"):
        df = pd.read_csv(uploaded_file)
    else:
        df = pd.read_excel(uploaded_file)

    if df.empty:
        raise ValueError("The uploaded equipment master file is empty.")

    df.columns = [str(col).strip() for col in df.columns]
    header_map = {normalize_header(col): col for col in df.columns}

    equipment_aliases = [
        "equipment", "equipment name", "equipment description",
        "equipment short text", "equipment text", "description",
    ]
    fl_aliases = [
        "functional loc", "functional location", "functional location name",
        "functional location description", "funct loc", "fl",
    ]

    equipment_col = next(
        (header_map[name] for name in equipment_aliases if name in header_map),
        None,
    )
    fl_col = next(
        (header_map[name] for name in fl_aliases if name in header_map),
        None,
    )

    if equipment_col is None or fl_col is None:
        raise ValueError(
            "Could not automatically identify both columns. "
            "Your file must contain an Equipment Name/Equipment column "
            "and a Functional Location/Functional Loc. column."
        )

    mapping_df = df[[equipment_col, fl_col]].copy()
    mapping_df.columns = ["equipment", "functional_location"]
    mapping_df = mapping_df.dropna(subset=["equipment"])
    mapping_df["equipment"] = mapping_df["equipment"].astype(str).str.strip()
    mapping_df["functional_location"] = (
        mapping_df["functional_location"].fillna("").astype(str).str.strip()
    )
    mapping_df = mapping_df[mapping_df["equipment"] != ""]
    mapping_df = mapping_df.drop_duplicates(subset=["equipment"], keep="first")

    if mapping_df.empty:
        raise ValueError("No equipment names were found in the selected column.")

    return dict(zip(mapping_df["equipment"], mapping_df["functional_location"]))


def make_excel_download(df):
    """Create the master register workbook in memory."""
    output = io.BytesIO()
    export_df = clean_master_frame(df)

    with pd.ExcelWriter(
        output, engine="openpyxl", date_format="dd-mm-yyyy"
    ) as writer:
        export_df.to_excel(writer, index=False, sheet_name="Master Notifications")
        ws = writer.sheets["Master Notifications"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

        widths = {
            "A": 15, "B": 65, "C": 35, "D": 25, "E": 35
        }
        for col_letter, width in widths.items():
            ws.column_dimensions[col_letter].width = width

    output.seek(0)
    return output.getvalue()


def make_complete_zip(df, photo_store):
    """Package the Excel register and site-observation photographs."""
    output = io.BytesIO()

    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MASTER_FILE_NAME, make_excel_download(df))

        for stored_name, photo_data in photo_store.items():
            archive.writestr(
                f"Site_Observation_Photographs/{stored_name}",
                photo_data["data"],
            )

        archive.writestr(
            "README.txt",
            "Master Notifications Data export\n"
            "The Excel workbook contains the master register.\n"
            "Site observation photographs are stored in "
            "Site_Observation_Photographs/.\n"
            "The Photograph column in the workbook identifies the corresponding file.\n",
        )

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
    st.session_state.master_data = clean_master_frame(
        combined.reset_index(drop=True)
    )
    return max(added, 0)


# -------------------------------------------------------------------
# Session state
# -------------------------------------------------------------------
if "master_data" not in st.session_state:
    st.session_state.master_data = pd.DataFrame(columns=MASTER_COLUMNS)

if "uploaded_notifications" not in st.session_state:
    st.session_state.uploaded_notifications = None

if "upload_name" not in st.session_state:
    st.session_state.upload_name = ""

if "notification_editor_version" not in st.session_state:
    st.session_state.notification_editor_version = 0

if "observation_form_reset" not in st.session_state:
    st.session_state.observation_form_reset = 0

if "equipment_mapping" not in st.session_state:
    st.session_state.equipment_mapping = {}

if "observation_photos" not in st.session_state:
    st.session_state.observation_photos = {}


# -------------------------------------------------------------------
# 1. Upload equipment master file
# -------------------------------------------------------------------
st.header("1. Upload Equipment Name & Functional Location Master")

st.write(
    "Upload the Excel or CSV master file containing equipment names and their "
    "corresponding functional locations. The equipment list will be used in the "
    "Site Observations equipment selector."
)

equipment_master_file = st.file_uploader(
    "Upload Equipment Name and Functional Location file",
    type=["xlsx", "xls", "csv"],
    key="equipment_master_file",
)

if equipment_master_file is not None:
    try:
        equipment_master_file.seek(0)
        new_mapping = load_equipment_master(equipment_master_file)
        st.session_state.equipment_mapping = new_mapping
        st.success(
            f"Equipment master loaded successfully: {len(new_mapping):,} equipment names."
        )
    except Exception as exc:
        st.error(f"Unable to read the equipment master file: {exc}")

equipment_mapping = st.session_state.equipment_mapping
equipment_names = sorted(equipment_mapping.keys(), key=str.casefold)

if equipment_names:
    st.caption(
        f"{len(equipment_names):,} equipment names are available. "
        "In the equipment selector below, start typing an equipment name or tag "
        "to search the uploaded list."
    )
else:
    st.warning(
        "Please upload the equipment and functional location master file. "
        "The equipment dropdown for site observations will be enabled after upload."
    )


# -------------------------------------------------------------------
# Optional: reload a previously downloaded master workbook
# -------------------------------------------------------------------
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
                existing_df = pd.read_excel(
                    existing_master_file, engine="openpyxl"
                )
                existing_df.columns = [
                    str(col).strip() for col in existing_df.columns
                ]
                missing = [
                    col for col in REQUIRED_COLUMNS
                    if col not in existing_df.columns
                ]
                if missing:
                    st.error(
                        "Master workbook is missing columns: "
                        + ", ".join(missing)
                    )
                else:
                    st.session_state.master_data = clean_master_frame(existing_df)
                    st.success(
                        f"Loaded {len(st.session_state.master_data):,} master records."
                    )
            except Exception as exc:
                st.error(f"Could not load the master workbook: {exc}")


# -------------------------------------------------------------------
# 2. Upload SAP notifications
# -------------------------------------------------------------------
st.markdown("---")
st.header("2. Upload SAP Notifications")

uploaded_file = st.file_uploader(
    "Upload SAP notification Excel file",
    type=["xlsx"],
    key="notification_excel_upload",
    help="Required headers: Notif.date, Description, Functional Loc., equipment.",
)

if uploaded_file is not None and st.session_state.upload_name != uploaded_file.name:
    try:
        st.session_state.uploaded_notifications = read_notification_excel(
            uploaded_file
        )
        st.session_state.upload_name = uploaded_file.name
        st.session_state.notification_editor_version += 1
    except Exception as exc:
        st.session_state.uploaded_notifications = None
        st.session_state.upload_name = ""
        st.error(f"Unable to process the Excel file: {exc}")

notification_df = st.session_state.uploaded_notifications

if notification_df is not None:
    st.success(
        f"{len(notification_df):,} notification rows loaded from "
        f"{st.session_state.upload_name}."
    )
    st.write(
        "Edit **Description**, tick **Fetch** for the rows to transfer, "
        "then click the fetch button."
    )

    editor_source = notification_df.copy()
    editor_source["Fetch"] = False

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
            "Photograph": st.column_config.TextColumn(
                "Photograph", disabled=True
            ),
        },
        disabled=["Notif.date", "Functional Loc.", "equipment", "Photograph"],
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

        revised = edited_notifications[MASTER_COLUMNS].copy()
        st.session_state.uploaded_notifications = clean_master_frame(revised)
        st.session_state.notification_editor_version += 1
        st.rerun()
else:
    st.info(
        "Upload an Excel file to display the four required notification columns."
    )


# -------------------------------------------------------------------
# 3. Add site observations
# -------------------------------------------------------------------
st.markdown("---")
st.header("3. Add New Site Observation")
st.write(
    "Enter only the observation date, equipment, observation details and photograph. "
    "The functional location will be fetched automatically from the equipment master."
)

observation_reset = st.session_state.observation_form_reset

with st.form(
    key=f"site_observation_form_{observation_reset}",
    clear_on_submit=True,
):
    observation_date = st.date_input(
        "Observation Date",
        value=date.today(),
        key=f"site_obs_date_{observation_reset}",
    )

    if equipment_names:
        observation_equipment = st.selectbox(
            "Equipment",
            options=equipment_names,
            index=None,
            placeholder="Start typing to search equipment name / tag...",
            key=f"site_obs_equipment_{observation_reset}",
            help="Type part of the equipment name or tag to filter the uploaded equipment list.",
        )
    else:
        observation_equipment = None
        st.selectbox(
            "Equipment",
            options=[],
            placeholder="Upload equipment master file first",
            disabled=True,
            key=f"site_obs_equipment_disabled_{observation_reset}",
        )

    observation_description = st.text_area(
        "Observations",
        placeholder="Enter the site observation details...",
        height=150,
        key=f"site_obs_description_{observation_reset}",
    )

    observation_photo = st.file_uploader(
        "Photograph",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=False,
        key=f"site_obs_photo_{observation_reset}",
        help="Upload one photograph for this site observation.",
    )

    if observation_photo is not None:
        st.image(
            observation_photo,
            caption=observation_photo.name,
            use_container_width=True,
        )

    submit_observation = st.form_submit_button(
        "➕ Add Site Observation",
        type="primary",
        use_container_width=True,
    )

if submit_observation:
    if not equipment_names:
        st.error("Upload the equipment master file before entering a site observation.")
    elif not observation_equipment:
        st.error("Please select an equipment name from the equipment list.")
    elif not observation_description.strip():
        st.error("Please enter the observation details.")
    else:
        selected_functional_location = equipment_mapping.get(
            observation_equipment, ""
        )

        photograph_reference = ""
        if observation_photo is not None:
            photo_extension = (
                observation_photo.name.rsplit(".", 1)[-1].lower()
                if "." in observation_photo.name else "jpg"
            )
            stored_photo_name = (
                f"{uuid.uuid4().hex}.{photo_extension}"
            )
            st.session_state.observation_photos[stored_photo_name] = {
                "data": observation_photo.getvalue(),
                "original_name": observation_photo.name,
            }
            photograph_reference = stored_photo_name

        new_observation = pd.DataFrame([{
            "Notif.date": observation_date,
            "Description": observation_description.strip(),
            "Functional Loc.": selected_functional_location,
            "equipment": observation_equipment,
            "Photograph": photograph_reference,
        }])

        added = append_to_master(new_observation)
        if added:
            st.success(
                "Site observation added to the master register. "
                f"Functional Location fetched: {selected_functional_location or 'Not available'}."
            )
        else:
            st.info("This observation already exists in the master register.")

        st.session_state.observation_form_reset += 1
        st.rerun()


# -------------------------------------------------------------------
# 4. Master register and downloads
# -------------------------------------------------------------------
st.markdown("---")
st.header("4. Master Notifications Data")

master_df = clean_master_frame(st.session_state.master_data)
st.session_state.master_data = master_df

m1, m2, m3 = st.columns(3)
m1.metric("Total records in master register", f"{len(master_df):,}")
m2.metric(
    "Unique equipment",
    f"{master_df['equipment'].replace('', pd.NA).nunique():,}",
)
m3.metric(
    "Site observation photographs",
    f"{len(st.session_state.observation_photos):,}",
)

if master_df.empty:
    st.info(
        "No records have been fetched yet. Select uploaded notifications "
        "or add a site observation."
    )
else:
    st.dataframe(master_df, use_container_width=True, hide_index=True)

    d1, d2 = st.columns(2)
    with d1:
        st.download_button(
            "📥 Download Master_Notifications_Data.xlsx",
            data=make_excel_download(master_df),
            file_name=MASTER_FILE_NAME,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            use_container_width=True,
        )

    with d2:
        st.download_button(
            "🗂️ Download Master Data + Photographs (ZIP)",
            data=make_complete_zip(
                master_df, st.session_state.observation_photos
            ),
            file_name="Master_Notifications_Data_with_Photographs.zip",
            mime="application/zip",
            use_container_width=True,
        )

st.caption(
    "Storage note: Streamlit session storage is temporary. Download the Excel or ZIP "
    "after updates. The ZIP includes the master workbook and site-observation photographs. "
    "For permanent multi-user storage, connect this page to a database or shared storage."
)
