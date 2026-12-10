import streamlit as st

st.set_page_config(
    page_title="NTPC Korba | Maintenance Dashboard",
    page_icon="🏭",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("🏭 NTPC KORBA")
st.subheader("Maintenance, Procurement & Reliability Dashboard")
st.caption("Manual Excel upload | Independent data source for each module")

st.markdown("---")
st.info("Select a module from the navigation panel on the left. Upload the latest Excel/CSV file separately on each page.")

c1, c2, c3 = st.columns(3)
with c1:
    st.markdown("### 📋 Notifications & Site Observations")
    st.write("Track observations, action status, responsible agencies, ageing and closure trends.")
with c2:
    st.markdown("### 📦 Material Procurement")
    st.write("Review PR/PO status, delivery progress, pending materials and procurement ageing.")
with c3:
    st.markdown("### 📊 SAP Notification Analysis")
    st.write("Compare plants, analyse defect categories, identify repeated equipment and estimate next defect dates.")

st.markdown("---")
st.subheader("How to use")
st.markdown("""
1. Open the required module from the left navigation panel.
2. Upload that module's latest Excel (`.xlsx`) or CSV (`.csv`) file.
3. Review the detected columns and choose filters where available.
4. Download the filtered records when required.

**Data handling:** Files are processed in the active Streamlit session. Upload a new file whenever you want to refresh a page. The three pages do not share or overwrite each other's uploaded data.
""")
st.caption("NTPC Korba | Maintenance & Reliability")
