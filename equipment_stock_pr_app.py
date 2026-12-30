from io import BytesIO
from datetime import datetime
import re
import pandas as pd
import streamlit as st
from openpyxl import load_workbook

st.set_page_config(page_title="Pump Spares Stock & SAP PR", page_icon="🛠️", layout="wide")
st.title("🛠️ Equipment Spare Stock & SAP PR Preparation")
st.caption("Equipment-wise inventory, zero-stock ZCSP report and SAP-format PR preparation.")

def txt(v):
    return "" if pd.isna(v) else str(v).strip()

def qty(v):
    if pd.isna(v) or str(v).strip() == "":
        return 0.0
    try:
        return max(float(str(v).replace(",", "").strip()), 0.0)
    except (ValueError, TypeError):
        return 0.0

@st.cache_data(show_spinner=False)
def read_inventory(blob):
    xls = pd.ExcelFile(BytesIO(blob), engine="openpyxl")
    records, skipped = [], []
    for sheet in xls.sheet_names:
        raw = pd.read_excel(xls, sheet_name=sheet, header=None, dtype=object)
        header = None
        for ri in range(min(len(raw), 12)):
            vals = [txt(v).upper() for v in raw.iloc[ri].tolist()]
            if "OLD MAT CODE" in vals and "ITEM DESC" in vals:
                header = ri
                code_col, desc_col = vals.index("OLD MAT CODE"), vals.index("ITEM DESC")
                type_col = vals.index("MATERIAL TYPE") if "MATERIAL TYPE" in vals else None
                stock_col = vals.index("STOCK") if "STOCK" in vals else None
                if ri + 1 < len(raw):
                    sub = [txt(v).upper() for v in raw.iloc[ri + 1].tolist()]
                    ofs_cols = [i for i, v in enumerate(sub) if v == "OFS"]
                    store_cols = [i for i, v in enumerate(sub) if v == "STORE"]
                else:
                    ofs_cols, store_cols = [], []
                fallback = stock_col if stock_col is not None else code_col + 2
                ofs_col = ofs_cols[0] if ofs_cols else fallback
                store_col = store_cols[0] if store_cols else fallback + 1
                break
        if header is None:
            skipped.append(sheet)
            continue
        for ri in range(header + 1, len(raw)):
            row = raw.iloc[ri]
            code = txt(row.iloc[code_col]) if code_col < len(row) else ""
            desc = txt(row.iloc[desc_col]) if desc_col < len(row) else ""
            if not code or not desc or not re.match(r"^[A-Za-z0-9][A-Za-z0-9./_-]{4,}$", code):
                continue
            typ = txt(row.iloc[type_col]).upper() if type_col is not None and type_col < len(row) else ""
            ofs = qty(row.iloc[ofs_col]) if ofs_col < len(row) else 0.0
            store = qty(row.iloc[store_col]) if store_col < len(row) else 0.0
            records.append([sheet.strip(), code, desc, ofs, store, ofs + store, typ])
    df = pd.DataFrame(records, columns=["Equipment", "Material Code", "Material Description",
        "OFS Stock", "Store Stock", "Total Stock", "Material Type"])
    if df.empty:
        return df, skipped
    df = df.groupby(["Equipment", "Material Code", "Material Description", "Material Type"],
                    as_index=False)[["OFS Stock", "Store Stock", "Total Stock"]].sum()
    return df.sort_values(["Equipment", "Material Description", "Material Code"]).reset_index(drop=True), skipped

def simple_xlsx(df, sheet="Report"):
    out = BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet[:31])
        ws = writer.sheets[sheet[:31]]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for col in ws.columns:
            width = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 12), 55)
    return out.getvalue()

def sap_pr_xlsx(items, template_blob, uom):
    wb = load_workbook(BytesIO(template_blob))
    ws = wb[wb.sheetnames[0]]
    # SAP template mapping: A=Item Sl No.; D=Material Code; E=Material PO text;
    # F=Qty; G=UoM. Preserve the template's headers, layout and formatting.
    for ri in range(2, ws.max_row + 1):
        for ci in range(1, ws.max_column + 1):
            ws.cell(ri, ci).value = None
    for n, item in enumerate(items, start=1):
        ri = n + 1
        if ri > 2:
            for ci in range(1, ws.max_column + 1):
                src, dst = ws.cell(2, ci), ws.cell(ri, ci)
                if src.has_style:
                    dst._style = src._style
                dst.number_format = src.number_format
                dst.alignment = src.alignment
            ws.row_dimensions[ri].height = ws.row_dimensions[2].height
        ws.cell(ri, 1).value = n * 10
        ws.cell(ri, 4).value = str(item["Material Code"])
        ws.cell(ri, 5).value = str(item["Material Description"])
        ws.cell(ri, 6).value = float(item["Required Qty"])
        ws.cell(ri, 7).value = uom
    ws.freeze_panes = "D2"
    out = BytesIO()
    wb.save(out)
    return out.getvalue()

with st.sidebar:
    st.header("Upload master files")
    stock_file = st.file_uploader("Equipment stock workbook (.xlsx)", type=["xlsx"])
    template_file = st.file_uploader("SAP PR format workbook (.xlsx)", type=["xlsx"])
    st.caption("Upload the supplied 'SAP format for PR.xlsx' to retain its format.")

if stock_file is None:
    st.info("Upload the equipment-wise spare stock workbook to begin.")
    st.stop()

try:
    inventory, skipped = read_inventory(stock_file.getvalue())
except Exception as exc:
    st.error(f"Unable to read stock workbook: {exc}")
    st.stop()

if inventory.empty:
    st.error("No equipment material records found. Expected OLD MAT CODE and ITEM DESC headers with OFS/STORE stock subheaders.")
    st.stop()

if "pr_cart" not in st.session_state:
    st.session_state.pr_cart = pd.DataFrame(columns=[
        "Equipment", "Material Code", "Material Description", "Available Stock", "Required Qty", "Material Type"])

zero = inventory[(inventory["Material Type"] == "ZCSP") & (inventory["Total Stock"] <= 0)].copy()
zero = zero[["Equipment", "Material Code", "Material Description", "OFS Stock", "Store Stock", "Total Stock", "Material Type"]]
zero = zero.sort_values(["Equipment", "Material Description"])

st.subheader("1. Equipment/materials with zero ZCSP stock")
a, b, c = st.columns(3)
a.metric("Equipment sheets", inventory["Equipment"].nunique())
b.metric("Zero-stock ZCSP items", len(zero))
c.metric("Equipments affected", zero["Equipment"].nunique() if not zero.empty else 0)
if zero.empty:
    st.success("No zero-stock ZCSP materials found.")
else:
    st.dataframe(zero, use_container_width=True, hide_index=True)
    st.download_button("⬇️ Download zero-stock ZCSP list",
        data=simple_xlsx(zero, "Zero Stock ZCSP"),
        file_name=f"Zero_Stock_ZCSP_{datetime.now():%Y%m%d}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary")
if skipped:
    with st.expander(f"Skipped {len(skipped)} non-equipment sheet(s)"):
        st.write(", ".join(skipped))

st.divider()
st.subheader("2. Equipment-wise material stock")
equipment = st.selectbox("Select equipment", sorted(inventory["Equipment"].unique()))
eq = inventory[inventory["Equipment"] == equipment].copy()
x, y, z = st.columns(3)
x.metric("Material codes", len(eq))
y.metric("Total available stock", f"{eq['Total Stock'].sum():,.2f}")
z.metric("Zero-stock ZCSP", int(((eq["Material Type"] == "ZCSP") & (eq["Total Stock"] <= 0)).sum()))
search = st.text_input("Search material code or description")
if search.strip():
    eq = eq[eq["Material Code"].str.contains(search, case=False, na=False) |
            eq["Material Description"].str.contains(search, case=False, na=False)].copy()
st.dataframe(eq[["Material Code", "Material Description", "OFS Stock", "Store Stock",
                 "Total Stock", "Material Type"]], use_container_width=True, hide_index=True)

st.divider()
st.subheader("3. Tick materials and enter required PR quantity")
st.caption("Only ticked materials with Required Qty greater than zero will be added to the PR list.")
editor = eq[["Material Code", "Material Description", "Total Stock", "Material Type"]].copy()
editor.insert(0, "Select for PR", False)
editor["Required Qty"] = 0.0
edited = st.data_editor(editor, key=f"pr_editor_{equipment}", hide_index=True, use_container_width=True,
    column_config={
        "Select for PR": st.column_config.CheckboxColumn("Select for PR", default=False),
        "Required Qty": st.column_config.NumberColumn("Required Qty", min_value=0.0, step=1.0, format="%.2f"),
        "Material Code": st.column_config.TextColumn(disabled=True),
        "Material Description": st.column_config.TextColumn(disabled=True),
        "Total Stock": st.column_config.NumberColumn(disabled=True),
        "Material Type": st.column_config.TextColumn(disabled=True)},
    disabled=["Material Code", "Material Description", "Total Stock", "Material Type"])
picked = edited[(edited["Select for PR"] == True) & (edited["Required Qty"].fillna(0) > 0)].copy()
st.write(f"**Selected for PR:** {len(picked)} material(s)")
if st.button("➕ Add ticked materials to PR list", type="primary", disabled=picked.empty):
    add = picked[["Material Code", "Material Description", "Total Stock", "Required Qty", "Material Type"]].copy()
    add.insert(0, "Equipment", equipment)
    add.rename(columns={"Total Stock": "Available Stock"}, inplace=True)
    cart = st.session_state.pr_cart.copy()
    for _, item in add.iterrows():
        mask = (cart["Equipment"] == item["Equipment"]) & (cart["Material Code"] == item["Material Code"])
        if mask.any():
            for col in ["Available Stock", "Required Qty", "Material Description", "Material Type"]:
                cart.loc[mask, col] = item[col]
        else:
            cart = pd.concat([cart, pd.DataFrame([item])], ignore_index=True)
    st.session_state.pr_cart = cart
    st.success(f"{len(add)} material(s) added/updated.")

st.divider()
st.subheader("4. SAP purchase requisition output")
cart = st.session_state.pr_cart
if cart.empty:
    st.info("No materials have been added to the PR list.")
else:
    st.dataframe(cart, use_container_width=True, hide_index=True)
    uom = st.text_input("UoM for PR lines", value="NO")
    if template_file is None:
        st.warning("Upload 'SAP format for PR.xlsx' in the sidebar to enable SAP-format download.")
    else:
        st.download_button("⬇️ Download SAP-format PR Excel",
            data=sap_pr_xlsx(cart.to_dict("records"), template_file.getvalue(), uom.strip() or "NO"),
            file_name=f"SAP_PR_Format_{datetime.now():%Y%m%d_%H%M}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary")
    if st.button("Clear PR list"):
        st.session_state.pr_cart = st.session_state.pr_cart.iloc[0:0].copy()
        st.rerun()

st.warning("This app prepares the PR Excel only. It does not submit a Purchase Requisition directly in SAP. Verify material codes, quantities and UoM before SAP processing.")
