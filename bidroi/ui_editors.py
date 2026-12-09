"""Compact single-record editors for phone and desktop layouts."""
from __future__ import annotations

import json
import math
import uuid
from typing import Any

import pandas as pd
import streamlit as st

from .cost_intelligence import record_bidder_changes


def _empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _text(value: Any) -> str:
    return "" if _empty(value) else str(value)


def _optional_number(label: str, value: Any, key: str, *, step: float = 1.0, help_text: str | None = None) -> float | None:
    enabled = not _empty(value)
    present = st.checkbox(f"{label} is specified", value=enabled, key=f"{key}_specified", help=help_text)
    if not present:
        return None
    numeric_value = 0.0 if _empty(value) or math.isnan(float(value)) else float(value)
    return st.number_input(label, min_value=0.0, value=numeric_value, step=step, key=key)


def _default_cost_item() -> dict[str, Any]:
    return {
        "item_id": str(uuid.uuid4()), "category": "Other project-specific expenses", "description": "New cost item",
        "scope_reference": "", "source_page": None, "clause": "", "source_evidence": "",
        "extraction_confidence": None, "calculation_method": "fixed", "quantity": None, "unit": "",
        "unit_rate": None, "percentage": None, "percentage_base_amount": None,
        "percentage_basis_description": "", "frequency": "one_time", "duration": None, "duration_unit": "",
        "start_period": "", "end_period": "", "escalation_percent_per_year": None,
        "cost_class": "Unclassified", "cost_group": "Unclassified", "tax_treatment": "none",
        "tax_rate_percent": None, "rate_source": "User assumption", "vendor_reference": "",
        "assumption_note": "", "review_status": "Bidder Estimate Required",
        "rfp_snapshot_json": "", "bidder_change_log_json": "[]",
    }


def render_cost_item_cards(
    *, project_key: str, columns: list[str], categories: tuple[str, ...], methods: tuple[str, ...],
    classifications: tuple[str, ...], groups: tuple[str, ...], frequencies: tuple[str, ...],
    tax_treatments: tuple[str, ...], statuses: tuple[str, ...],
) -> None:
    """Edit one cost line at a time to avoid a horizontally scrolling table."""
    state_key = "cost_items_table"
    frame = st.session_state.get(state_key, pd.DataFrame(columns=columns)).copy()
    if not isinstance(frame, pd.DataFrame):
        frame = pd.DataFrame(frame, columns=columns)
    frame = frame.reindex(columns=columns)
    add_col, remove_col = st.columns(2)
    if add_col.button("＋ Add cost item", key=f"add_cost_item_{project_key}", width="stretch"):
        frame = pd.concat([frame, pd.DataFrame([_default_cost_item()], columns=columns)], ignore_index=True)
        st.session_state[state_key] = frame
        st.rerun()
    if frame.empty:
        st.info("No cost items yet. Add a cost item or generate suggestions from confirmed RFP scope.")
        return

    rows = frame.to_dict(orient="records")
    ids = [str(row.get("item_id") or f"row-{index}") for index, row in enumerate(rows)]
    selected_id = st.selectbox(
        "Cost line to edit", ids,
        format_func=lambda item_id: next((_text(row.get("description")) or "Unlabeled cost" for row in rows if str(row.get("item_id")) == item_id), item_id),
        key=f"selected_cost_item_{project_key}",
    )
    selected_index = ids.index(selected_id)
    row = dict(rows[selected_index])
    with st.container(border=True):
        st.markdown(f"**{_text(row.get('review_status')) or 'Pending review'}** · {_text(row.get('cost_class')) or 'Unclassified'} · {_text(row.get('cost_group')) or 'Unclassified'}")
        st.caption("Only complete lines explicitly marked Approved enter financial calculations.")
        with st.expander("Original RFP source and bidder change history", expanded=False):
            st.caption(f"Page: {_text(row.get('source_page')) or 'Not cited'} · Clause: {_text(row.get('clause')) or 'Not identified'} · Confidence: {_text(row.get('extraction_confidence')) or 'Not recorded'}")
            if not _empty(row.get("source_evidence")):
                st.code(_text(row["source_evidence"]), language=None)
            try:
                source_snapshot = json.loads(_text(row.get("rfp_snapshot_json")) or "{}")
            except (TypeError, json.JSONDecodeError):
                source_snapshot = {"raw_snapshot": row.get("rfp_snapshot_json")}
            st.json(source_snapshot or {"message": "This is a manually created cost item; no RFP snapshot is attached."})
            try:
                changes = json.loads(_text(row.get("bidder_change_log_json")) or "[]")
            except (TypeError, json.JSONDecodeError):
                changes = []
            if changes:
                st.json(changes)
            else:
                st.caption("No bidder edits have been recorded yet.")

        prefix = f"cost_edit_{project_key}_{selected_id}"
        with st.form(f"cost_line_form_{project_key}_{selected_id}"):
            st.markdown("##### Scope and cost method")
            description = st.text_input("Description", value=_text(row.get("description")), key=f"{prefix}_description")
            category = st.selectbox("Category", categories, index=categories.index(row["category"]) if row.get("category") in categories else len(categories)-1, key=f"{prefix}_category")
            method = st.selectbox("Calculation method", methods, index=methods.index(row["calculation_method"]) if row.get("calculation_method") in methods else 0, key=f"{prefix}_method")
            scope_ref = st.text_input("RFP obligation reference", value=_text(row.get("scope_reference")), key=f"{prefix}_scope")
            st.markdown("##### Bidder estimate and period")
            quantity = _optional_number("Quantity", row.get("quantity"), f"{prefix}_quantity", step=1.0)
            unit = st.text_input("Unit of measure", value=_text(row.get("unit")), key=f"{prefix}_unit")
            unit_rate = _optional_number("Unit rate / fixed amount", row.get("unit_rate"), f"{prefix}_rate", step=100.0)
            frequency = st.text_input("Frequency", value=_text(row.get("frequency")), key=f"{prefix}_frequency", help="Supported calculation periods are one_time, monthly, and annual. Unsupported periods remain for manual review.")
            duration = _optional_number("Duration in periods", row.get("duration"), f"{prefix}_duration", step=1.0)
            duration_unit = st.text_input("Duration unit", value=_text(row.get("duration_unit")), key=f"{prefix}_duration_unit")
            start_period = st.text_input("Start period", value=_text(row.get("start_period")), key=f"{prefix}_start")
            end_period = st.text_input("End period", value=_text(row.get("end_period")), key=f"{prefix}_end")
            rate_source_options = ["RFP-specified", "User-entered", "User assumption"]
            rate_source = st.selectbox("Rate source", rate_source_options, index=rate_source_options.index(row["rate_source"]) if row.get("rate_source") in rate_source_options else 2, key=f"{prefix}_rate_source")
            vendor_reference = st.text_input("Vendor / quotation reference", value=_text(row.get("vendor_reference")), key=f"{prefix}_vendor")
            assumption_note = st.text_area("Bidder assumption / estimate note", value=_text(row.get("assumption_note")), key=f"{prefix}_note", height=75)

            with st.expander("Advanced pricing, tax and classification", expanded=False):
                percentage = _optional_number("Percentage", row.get("percentage"), f"{prefix}_percentage", step=.1)
                percentage_base = _optional_number("Percentage base amount", row.get("percentage_base_amount"), f"{prefix}_percentage_base", step=100.0)
                percentage_basis = st.text_input("Percentage basis description", value=_text(row.get("percentage_basis_description")), key=f"{prefix}_percentage_basis")
                escalation = _optional_number("Annual escalation percentage", row.get("escalation_percent_per_year"), f"{prefix}_escalation", step=.1)
                classification_options = ["Unclassified", *classifications]
                class_value = row.get("cost_class") if row.get("cost_class") in classification_options else "Unclassified"
                cost_class = st.selectbox("CAPEX / OPEX", classification_options, index=classification_options.index(class_value), key=f"{prefix}_class")
                group_options = ["Unclassified", *groups]
                group_value = row.get("cost_group") if row.get("cost_group") in group_options else "Unclassified"
                cost_group = st.selectbox("Direct / indirect", group_options, index=group_options.index(group_value), key=f"{prefix}_group")
                tax_treatment = st.selectbox("Tax treatment", tax_treatments, index=tax_treatments.index(row["tax_treatment"]) if row.get("tax_treatment") in tax_treatments else 0, key=f"{prefix}_tax")
                tax_rate = _optional_number("Tax rate percentage", row.get("tax_rate_percent"), f"{prefix}_tax_rate", step=.1)
            status = st.selectbox("Review status", statuses, index=statuses.index(row["review_status"]) if row.get("review_status") in statuses else 0, key=f"{prefix}_status")
            submitted = st.form_submit_button("Apply cost line changes", type="primary", width="stretch")
        if submitted:
            updated = {
                **row, "description": description, "category": category, "calculation_method": method,
                "scope_reference": scope_ref, "quantity": quantity, "unit": unit or None,
                "unit_rate": unit_rate, "frequency": frequency or None, "duration": duration,
                "duration_unit": duration_unit or None, "start_period": start_period or None,
                "end_period": end_period or None, "rate_source": rate_source,
                "vendor_reference": vendor_reference or None, "assumption_note": assumption_note or None,
                "percentage": percentage, "percentage_base_amount": percentage_base,
                "percentage_basis_description": percentage_basis or None,
                "escalation_percent_per_year": escalation, "cost_class": cost_class,
                "cost_group": cost_group, "tax_treatment": tax_treatment,
                "tax_rate_percent": tax_rate, "review_status": status,
            }
            audited = record_bidder_changes([row], [updated])[0]
            rows[selected_index] = audited
            st.session_state[state_key] = pd.DataFrame(rows, columns=columns)
            st.success("Cost line updated in this project form. Save the project to persist it.")
            st.rerun()
        if remove_col.button("Remove selected line", key=f"remove_cost_item_{project_key}", width="stretch"):
            rows.pop(selected_index)
            st.session_state[state_key] = pd.DataFrame(rows, columns=columns)
            st.rerun()

    st.markdown("##### Cost line overview")
    for item in rows:
        with st.container(border=True):
            st.markdown(f"**{_text(item.get('description')) or 'Unlabeled cost'}**")
            left, right = st.columns(2)
            left.caption(f"{_text(item.get('cost_class')) or 'Unclassified'} · {_text(item.get('cost_group')) or 'Unclassified'} · {_text(item.get('review_status')) or 'Pending review'}")
            qty = f"{item.get('quantity')} {_text(item.get('unit'))}" if not _empty(item.get("quantity")) else "Quantity not entered"
            rate = f"Rate: {item.get('unit_rate')}" if not _empty(item.get("unit_rate")) else "Rate pending"
            right.caption(f"{qty} · {rate}")


def render_cashflow_cards(*, project_key: str) -> None:
    """Edit a single cash-flow period at a time, without a wide phone table."""
    state_key = "monthly_table"
    frame = st.session_state.get(state_key, pd.DataFrame())
    if not isinstance(frame, pd.DataFrame):
        frame = pd.DataFrame(frame)
    if frame.empty:
        st.info("Add at least one cash-flow period.")
        return
    rows = frame.to_dict(orient="records")
    add_col, remove_col = st.columns(2)
    if add_col.button("＋ Add cash-flow period", key=f"add_cash_period_{project_key}", width="stretch"):
        rows.append({"month": f"Month {len(rows)}", "phase": "Operational", "revenue": 0.0, "expenditure": 0.0})
        st.session_state[state_key] = pd.DataFrame(rows)
        st.rerun()
    options = list(range(len(rows)))
    selected = st.selectbox(
        "Cash-flow period to edit", options,
        format_func=lambda index: f"{_text(rows[index].get('month')) or 'Unnamed period'} · {_text(rows[index].get('phase')) or 'Operational'}",
        key=f"selected_cash_period_{project_key}",
    )
    row = rows[selected]
    with st.container(border=True):
        with st.form(f"cash_period_form_{project_key}_{selected}"):
            period = st.text_input("Period label", value=_text(row.get("month")), key=f"cash_period_{project_key}_{selected}")
            phase = st.selectbox("Timing", ["Pre-operational", "Operational"], index=0 if _text(row.get("phase")) == "Pre-operational" else 1, key=f"cash_phase_{project_key}_{selected}")
            collection_value=row.get("revenue",row.get("customer_collections",0))
            outflow_value=row.get("expenditure",row.get("project_cash_outflows",0))
            collections = st.number_input("Customer collections", min_value=0.0, value=0.0 if _empty(collection_value) else float(collection_value), step=10000.0, key=f"cash_collections_{project_key}_{selected}")
            outflows = st.number_input("Project cash outflows", min_value=0.0, value=0.0 if _empty(outflow_value) else float(outflow_value), step=10000.0, key=f"cash_outflows_{project_key}_{selected}")
            submitted = st.form_submit_button("Apply period changes", type="primary", width="stretch")
        if submitted:
            rows[selected] = {"month": period, "phase": phase, "revenue": collections, "expenditure": outflows}
            st.session_state[state_key] = pd.DataFrame(rows)
            st.success("Cash-flow period updated in this project form. Save the project to persist it.")
            st.rerun()
        if remove_col.button("Remove selected period", key=f"remove_cash_period_{project_key}", disabled=len(rows) <= 1, width="stretch"):
            rows.pop(selected)
            st.session_state[state_key] = pd.DataFrame(rows)
            st.session_state.pop(f"selected_cash_period_{project_key}", None)
            st.rerun()
    st.markdown("##### Period overview")
    for item in rows:
        with st.container(border=True):
            st.markdown(f"**{_text(item.get('month')) or 'Unnamed period'}** · {_text(item.get('phase')) or 'Operational'}")
            collections = item.get("revenue", item.get("customer_collections", 0))
            outflows = item.get("expenditure", item.get("project_cash_outflows", 0))
            st.caption(f"Collections: {collections} · Outflows: {outflows}")
