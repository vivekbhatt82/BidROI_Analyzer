"""Isolated, read-only public showcase; never opens project storage or Gemini."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from .demo_data import demo_obligations, demo_payload, demo_pdf_bytes
from .finance import calculate_cost_items, calculate_summary
from .pdf_processing import extract_pdf
from .ui_charts import render_financial_charts
from .ui_theme import render_hero, render_sidebar


def render_demo_dashboard() -> None:
    render_sidebar(demo_mode=True)
    render_hero(demo_mode=True)
    st.info(
        "This is a public, read-only demonstration using fictional project, RFP, quantity, and price data. "
        "Uploads, Gemini requests, project records, and save actions are disabled on this screen."
    )
    payload = demo_payload()
    summary = calculate_summary(payload)
    currency = payload["project"]["currency"]
    metric_rows = [
        ("Recognized revenue", summary["recognized_revenue"]),
        ("Total project cost", summary["total_project_cost"]),
        ("Net contribution", summary["net_contribution"]),
        ("Peak working capital", summary["peak_working_capital"]),
    ]
    cols = st.columns(2, gap="medium")
    for index, (label, amount) in enumerate(metric_rows):
        cols[index % 2].metric(f"{label} · illustrative", f"{currency} {amount:,.0f}")

    st.markdown("<div id='rfp-analysis'></div>", unsafe_allow_html=True)
    st.markdown("### RFP analysis · illustrative only")
    st.caption("The sample review is preloaded, synthetic, and not produced by a live AI request.")
    pdf_bytes = demo_pdf_bytes()
    extraction = extract_pdf("Illustrative_Fictional_RFP.pdf", pdf_bytes, enable_ocr=False)
    info = st.columns(3)
    info[0].metric("Sample document", "Fictional RFP")
    info[1].metric("Pages", extraction.page_count)
    info[2].metric("PDF processing", "Text extracted" if extraction.pages else "Unavailable")
    st.download_button(
        "Download synthetic sample RFP", pdf_bytes, file_name="BidROI_Illustrative_RFP.pdf",
        mime="application/pdf", width="stretch",
    )
    for obligation in demo_obligations():
        with st.container(border=True):
            st.markdown(f"**{obligation['name']}** · {obligation['status']}")
            st.write(obligation["value"])
            st.caption(obligation["source"])
    with st.expander("View extracted sample text"):
        for page in extraction.pages:
            st.markdown(f"**Page {page.page_number} · synthetic sample**")
            st.code(page.text, language=None)

    st.markdown("<div id='project-economics'></div>", unsafe_allow_html=True)
    st.markdown("### Project economics · illustrative assumptions")
    project = payload["project"]
    pcols = st.columns(2)
    pcols[0].write(f"**Project:** {project['name']}")
    pcols[1].write(f"**Customer:** {project['customer']}")
    pcols[0].write(f"**Reference:** {project['tender_reference']}")
    pcols[1].write(f"**Sector:** {project['sector']}")
    st.caption("Rates and other bidder estimates shown below are fictional demonstration values, not market quotations.")
    for item in payload["cost_items"]:
        with st.expander(f"{item['description']} · {item['cost_class']} · Approved for demo calculation"):
            st.write(f"**Calculation:** {item['calculation_method']} · {item['frequency']}")
            st.write(f"**Illustrative quantity / rate:** {item.get('quantity') or '—'} {item.get('unit') or ''} · {currency} {item['unit_rate']:,.2f}")
            st.write(f"**Source:** {item.get('source_page') or 'Illustrative assumption'} · {item.get('clause') or '—'}")
            if item.get("source_evidence"):
                st.code(item["source_evidence"], language=None)
            st.caption(item["assumption_note"])
    build = calculate_cost_items(payload["cost_items"])
    cc = st.columns(2)
    cc[0].metric("Approved direct cost · illustrative", f"{currency} {build['direct_costs']:,.0f}")
    cc[1].metric("Approved indirect cost · illustrative", f"{currency} {build['indirect_costs']:,.0f}")

    st.markdown("<div id='financial-results'></div>", unsafe_allow_html=True)
    st.markdown("### Financial analysis · illustrative results")
    summary_cards = [
        ("Gross contribution", summary["gross_contribution"]),
        ("Gross margin", f"{summary['gross_margin_percent']:.2f}%" if summary["gross_margin_percent"] is not None else "N/A"),
        ("Net margin", f"{summary['net_margin_percent']:.2f}%" if summary["net_margin_percent"] is not None else "N/A"),
        ("PBG exposure", summary["pbg_amount"]),
        ("BG commission", summary["bank_guarantee_charges"]),
        ("Cash payback", summary["payback_status"]),
    ]
    cols = st.columns(2, gap="medium")
    for index, (label, value) in enumerate(summary_cards):
        formatted = value if isinstance(value, str) else f"{currency} {value:,.0f}"
        cols[index % 2].metric(f"{label} · illustrative", formatted)
    render_financial_charts(summary, currency)
    with st.expander("View monthly cash-flow details"):
        for row in summary["monthly_cash_flows"]:
            with st.container(border=True):
                st.markdown(f"**{row['period']}** · {row['phase']}")
                left, right = st.columns(2)
                left.caption(f"Collections · {currency} {row['customer_collections']:,.2f}")
                right.caption(f"Outflows · {currency} {row['project_cash_outflows']:,.2f}")
                st.caption(f"Cumulative cash flow · {currency} {row['cumulative_cash_flow']:,.2f}")
    reconciliation = summary["cashflow_reconciliation"]
    if reconciliation["matches"]:
        st.success("Illustrative categorized project cost reconciles to the illustrative scheduled outflows.")
    else:
        st.warning(f"Illustrative reconciliation difference: {currency} {reconciliation['difference']:,.2f}")

    st.markdown("<div id='bid-manager-assessment'></div>", unsafe_allow_html=True)
    st.markdown("### Bid Manager assessment")
    st.caption(
        "Illustrative outcomes are produced by the same deterministic calculation functions used in local mode. "
        "They are not a bid recommendation or a real project forecast."
    )
