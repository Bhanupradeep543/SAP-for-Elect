import streamlit as st
from utils import generic_excel_dashboard

st.set_page_config(page_title="Material Procurement Status", page_icon="📦", layout="wide")

generic_excel_dashboard(
    title="📦 Material Procurement Status",
    upload_label="Upload SAP Material Procurement Excel or CSV",
    key="material_procurement",
    date_candidates=[
        "PR Date", "Purchase Requisition Date", "PO Date",
        "Purchase Order Date", "Document Date", "Delivery Date",
        "Due Date", "Release Date", "Date"
    ],
    status_candidates=[
        "Status", "PR Status", "PO Status", "Processing Status",
        "Delivery Status", "Release Status", "Final Delivery"
    ],
    category_candidates=[
        "Material Group", "Material", "Material Description",
        "Plant", "Purchasing Group", "Document Type", "Category"
    ],
    owner_candidates=[
        "Vendor", "Supplier", "Vendor Name", "Supplier Name",
        "Purchasing Group", "Buyer", "Purchaser"
    ],
    id_candidates=[
        "PR", "PR Number", "Purchase Requisition", "Purchase Requisition Number",
        "PO", "PO Number", "Purchase Order", "Purchase Order Number",
        "Material Document"
    ],
    description_candidates=[
        "Material Description", "Short Text", "Description",
        "Item Text", "Remarks", "Long Text"
    ],
    amount_candidates=[
        "PO Value", "Order Value", "Net Value", "Value",
        "Total Value", "Amount", "PR Value"
    ],
)
