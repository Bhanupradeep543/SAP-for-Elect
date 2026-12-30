"""
Equipment-wise spare stock and Purchase Requisition (PR) preparation app
Run: streamlit run app.py

Input workbook:
- Each equipment is represented by a worksheet.
- Material code is read from column B, description from column C.
- Stock is read from columns D and E (both are added for total stock).
- Non-equipment summary sheets without material codes are skipped automatically.
"""
import io
import re
from datetime import datetime

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Equipment Spare Stock & PR", page_icon="🛠️", layout="wide")

st.title("🛠️ Equipment Spare Stock & Purchase Requisition")
st.caption("Upload the spare master workbook, review equipment-wise stock, and prepare a PR requirement sheet.")

MATERIAL_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-./_]{4,}$")


@st.cache_data(show_spinner=False)
def load_workbook(file_bytes: bytes):
    """Read all sheets once and normalize equipment spare records."""
    excel = pd.ExcelFile(io.BytesIO(file_bytes), engine="openpyxl")
    records, skipped = [], []

    for sheet in excel.sheet_names:
        raw = pd.read_excel(excel, sheet_name=sheet, header=None, dtype=object)
        if raw.empty or raw.shape[1] < 5:
            skipped.append(sheet)
            continue

        # In the supplied workbook: B = old material code, C = item description,
        # D = stock, E = OFS store stock. Rows 1-3 contain headings.
        for _, row in raw.iterrows():
            code = row.iloc[1] if len(row) > 1 else None
            desc = row.iloc[2] if len(row) > 2 else None
            if pd.isna(code) or pd.isna(desc):
                continue

            code = str(code).strip()
            desc = str(desc).strip()
            if not MATERIAL_CODE_RE.match(code) or not desc:
                continue

            # Avoid accidentally importing heading/summary text as a material.
            if code.lower() in {"old mat code", "material code"}:
                continue

            def numeric_stock(value):
                if pd.isna(value) or str(value).strip() == "":
                    return 0.0
                try:
                    return max(float(str(value).replace(",", "").strip()), 0.0)
                except (TypeError, ValueError):
                    return 0.0

            stock_main = numeric_stock(row.iloc[3] if len(row) > 3 else 0)
            stock_ofs = numeric_stock(row.iloc[4] if len(row) > 4 else 0)
            material_type = str(row.iloc[5]).strip() if len(row) > 5 and pd.notna(row.iloc[5]) else ""

            records.append({
                "Equipment": sheet.strip(),
                "Material Code": code,
                "Material Description": desc,
                "Stock (Column D)": stock_main,
                "OFS Store Stock (Column E)": stock_ofs,
                "Total Stock": stock_main + stock_ofs,
                "Material Type": material_type,
            })

    data = pd.DataFrame(records)
    if data.empty:
        return data, skipped

    # Consolidate duplicate material codes within the same equipment sheet.
    # Description/type are retained; stock quantities are summed.
    data = (data.groupby(["Equipment", "Material Code", "Material Description", "Material Type"], as_index=False)
                [["Stock (Column D)", "OFS Store Stock (Column E)", "Total Stock"]].sum())
    data = data.sort_values(["Equipment", "Material Description", "Material Code"]).reset_index(drop=True)
    return data, skipped


def excel_download(dataframe, sheet_name="PR_Items"):
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        dataframe.to_excel(writer, index=False, sheet_name=sheet_name)
        ws = writer.sheets[sheet_name]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for column_cells in ws.columns:
            max_len = max(len(str(c.value or "")) for c in column_cells)
            ws.column_dimensions[column_cells[0].column_letter].width = min(max(max_len + 2, 12), 48)
    return output.getvalue()


with st.sidebar:
    st.header("1. Upload stock workbook")
    uploaded = st.file_uploader("Choose Excel workbook", type=["xlsx"])
    st.info("The app reads material code from column B, description from C, and stock from D + E.")

if uploaded is None:
    st.markdown("""
    ### How to use
    1. Upload the equipment spare workbook.
    2. Select an equipment worksheet.
    3. Review material codes, descriptions and total stock.
    4. Select materials, enter required quantities and add them to the PR cart.
    5. Download the consolidated PR requirement in Excel format.

    **Stock calculation:** Total Stock = Column D stock + Column E (OFS Store) stock.
    """)
    st.stop()

try:
    inventory, skipped_sheets = load_workbook(uploaded.getvalue())
except Exception as exc:
    st.error(f"Unable to read this workbook: {exc}")
    st.stop()

if inventory.empty:
    st.error("No material records were found. Verify that material code, description and stock are in columns B, C, D and E.")
    st.stop()

if "pr_cart" not in st.session_state:
    st.session_state.pr_cart = pd.DataFrame(columns=[
        "Equipment", "Material Code", "Material Description", "Total Stock",
        "Required Qty", "Material Type"
    ])

if skipped_sheets:
    with st.expander(f"Skipped {len(skipped_sheets)} non-material/summary sheet(s)"):
        st.write(", ".join(skipped_sheets))

st.success(f"Loaded {len(inventory):,} material records across {inventory['Equipment'].nunique()} equipment sheets.")

equipment_list = sorted(inventory["Equipment"].unique().tolist())
selected_equipment = st.selectbox("2. Select equipment / worksheet", equipment_list)

equipment_data = inventory[inventory["Equipment"] == selected_equipment].copy()
c1, c2, c3 = st.columns(3)
c1.metric("Material codes", f"{len(equipment_data):,}")
c2.metric("Total stock quantity", f"{equipment_data['Total Stock'].sum():,.0f}")
c3.metric("Zero-stock materials", f"{(equipment_data['Total Stock'] == 0).sum():,}")

st.subheader("3. Equipment-wise material stock")
search = st.text_input("Search material code or description", placeholder="Enter material code / keyword")
if search.strip():
    mask = (
        equipment_data["Material Code"].str.contains(search, case=False, na=False) |
        equipment_data["Material Description"].str.contains(search, case=False, na=False)
    )
    display_data = equipment_data[mask]
else:
    display_data = equipment_data

st.dataframe(
    display_data[["Material Code", "Material Description", "Stock (Column D)",
                  "OFS Store Stock (Column E)", "Total Stock", "Material Type"]],
    use_container_width=True, hide_index=True
)

st.download_button(
    "⬇️ Download selected equipment stock",
    data=excel_download(equipment_data),
    file_name=f"{selected_equipment.replace('/', '-')}_stock.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)

st.divider()
st.subheader("4. Select materials and required quantity for PR")
st.caption("Select one or more materials below. Enter the required purchase quantity, then add the rows to the PR cart.")

# Use a material-code selector for a compact, searchable selection workflow.
material_options = equipment_data["Material Code"].tolist()
selected_codes = st.multiselect(
    "Select material code(s)",
    options=material_options,
    format_func=lambda code: (
        f"{code} | {equipment_data.loc[equipment_data['Material Code'] == code, 'Material Description'].iloc[0]}"
        f" | Stock: {equipment_data.loc[equipment_data['Material Code'] == code, 'Total Stock'].iloc[0]:g}"
    ),
    placeholder="Search and select material code(s)"
)

if selected_codes:
    selected_rows = equipment_data[equipment_data["Material Code"].isin(selected_codes)].copy()
    selected_rows["Required Qty"] = 1
    edited = st.data_editor(
        selected_rows[["Material Code", "Material Description", "Total Stock", "Required Qty", "Material Type"]],
        hide_index=True,
        use_container_width=True,
        disabled=["Material Code", "Material Description", "Total Stock", "Material Type"],
        column_config={
            "Required Qty": st.column_config.NumberColumn("Required Qty", min_value=1, step=1, format="%d")
        },
        key="pr_qty_editor"
    )

    if st.button("➕ Add selected materials to PR cart", type="primary"):
        if edited["Required Qty"].isna().any() or (edited["Required Qty"] <= 0).any():
            st.error("Required quantity must be greater than zero for every selected material.")
        else:
            additions = edited.copy()
            additions.insert(0, "Equipment", selected_equipment)
            additions = additions[["Equipment", "Material Code", "Material Description",
                                   "Total Stock", "Required Qty", "Material Type"]]
            cart = st.session_state.pr_cart.copy()
            for _, item in additions.iterrows():
                match = (
                    (cart["Equipment"] == item["Equipment"]) &
                    (cart["Material Code"] == item["Material Code"])
                )
                if match.any():
                    cart.loc[match, "Required Qty"] = item["Required Qty"]
                    cart.loc[match, "Total Stock"] = item["Total Stock"]
                else:
                    cart = pd.concat([cart, pd.DataFrame([item])], ignore_index=True)
            st.session_state.pr_cart = cart
            st.success(f"Added/updated {len(additions)} material(s) in the PR cart.")

st.divider()
st.subheader("5. Purchase requisition cart")
cart = st.session_state.pr_cart
if cart.empty:
    st.info("No materials added yet. Select materials above and add them to the PR cart.")
else:
    st.dataframe(cart, use_container_width=True, hide_index=True)
    total_lines = len(cart)
    st.metric("PR line items", total_lines)

    col_a, col_b = st.columns([1, 1])
    with col_a:
        st.download_button(
            "⬇️ Download PR requirement Excel",
            data=excel_download(cart, "PR_Items"),
            file_name=f"PR_Requirement_{datetime.now():%Y%m%d_%H%M}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary"
        )
    with col_b:
        if st.button("🗑️ Clear PR cart"):
            st.session_state.pr_cart = pd.DataFrame(columns=cart.columns)
            st.rerun()

st.warning("This app prepares a PR requirement Excel only. It does not create or submit an SAP Purchase Requisition. Validate material codes, stock and required quantities before SAP entry.")
