import streamlit as st
from utils import generic_excel_dashboard

st.set_page_config(page_title="Notifications & Site Observations", page_icon="📋", layout="wide")

generic_excel_dashboard(
    title="📋 Notifications & Site Observations",
    upload_label="Upload Notifications / Site Observations Excel or CSV",
    key="site_observations",
    date_candidates=[
        "Notification Date", "Notif.date", "Date", "Observation Date",
        "Raised Date", "Created On", "Created Date", "Reported Date"
    ],
    status_candidates=[
        "Status", "System Status", "User Status", "Notification Status",
        "Action Status", "Closure Status", "Processing Status"
    ],
    category_candidates=[
        "Category", "Observation Type", "Type", "Notification Type",
        "Department", "Discipline", "Priority"
    ],
    owner_candidates=[
        "Agency", "Contractor", "Responsible Agency", "Responsible Person",
        "Department", "Owner", "Assigned To"
    ],
    id_candidates=[
        "Notification", "Notification No", "Notif. No.", "Observation No",
        "Reference", "ID", "Serial No"
    ],
    description_candidates=[
        "Description", "Short Text", "Observation", "Long Text",
        "Finding", "Details", "Remarks"
    ],
)
