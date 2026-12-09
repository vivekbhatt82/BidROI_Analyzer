"""BidROI Analyzer Streamlit dashboard."""
from __future__ import annotations

from datetime import date
import json
import json
import os
import uuid
import pandas as pd
import streamlit as st

from bidroi.database import (
    get_project,
    get_project_pdf,
    get_verified_obligations,
    initialize_database,
    list_projects,
    save_project,
    save_project_ai_extraction,
    save_verified_obligations,
)
from bidroi.finance import (
    COST_CATEGORIES,
    COST_CLASSIFICATIONS,
    COST_FREQUENCIES,
    COST_GROUPS,
    COST_ITEM_STATUSES,
    COST_METHODS,
    COST_TAX_TREATMENTS,
    calculate_cost_items,
    calculate_summary,
)
from bidroi.pdf_utils import validate_pdf
from bidroi.pdf_processing import extract_pdf
from bidroi.ai_extraction import FIELD_GROUPS, ExtractionError, extract_rfp_information
from bidroi.obligations import (
    REVIEW_STATUSES,
    build_review_document,
    confirmed_obligations_for_financial_assessment,
    review_item,
    rfp_fingerprint,
    suggest_cost_items,
)
from bidroi.cost_intelligence import merge_cost_suggestions, record_bidder_changes
from bidroi.ui_theme import inject_theme, render_hero, render_sidebar
from bidroi.ui_editors import render_cashflow_cards, render_cost_item_cards
from bidroi.ui_charts import render_financial_charts
from bidroi.demo_app import render_demo_dashboard

st.set_page_config(page_title="BidROI Analyzer", page_icon="📊", layout="wide")
DEMO_MODE = os.getenv("BIDROI_DEMO_MODE", "").strip().casefold() in {"1", "true", "yes", "on"}
inject_theme()
if DEMO_MODE:
    render_demo_dashboard()
    st.stop()
initialize_database()

COST_ITEM_COLUMNS = [
    "item_id", "category", "description", "scope_reference", "source_page", "clause", "source_evidence", "extraction_confidence",
    "calculation_method", "quantity", "unit", "unit_rate", "percentage",
    "percentage_base_amount", "percentage_basis_description", "frequency", "duration",
    "duration_unit", "start_period", "end_period", "escalation_percent_per_year", "cost_class", "cost_group",
    "tax_treatment", "tax_rate_percent", "rate_source", "vendor_reference", "assumption_note", "review_status",
    "rfp_snapshot_json", "bidder_change_log_json",
]

def defaults():
    return {
        "project": {"name":"","customer":"","tender_reference":"","sector":"Telecom","currency":"INR","contract_value":None,"recognized_revenue":None,"duration_months":12,"bid_due_date":None,"start_date":None,"notes":""},
        "costs": {"capex":0.0,"mobilisation":0.0,"manpower":0.0,"om":0.0,"other_direct":0.0,"indirect_overheads":0.0,"recoverable_gst":0.0},
        "assumptions": {"pbg_percent":None,"bg_annual_charge_percent":None,"bg_months":None,"contingency_percent":None},
        "costing_mode": "detailed",
        "cost_items": [],
        "monthly_cashflow":[
            {"month":"Pre-operations","phase":"Pre-operational","revenue":0.0,"expenditure":0.0},
            *[{"month":f"Month {i}","phase":"Operational","revenue":0.0,"expenditure":0.0} for i in range(1,13)],
        ]
    }

def hydrate(payload):
    base=defaults()
    for section in ("project","costs","assumptions"):
        base[section].update(payload.get(section,{}))
    base["costing_mode"]=payload.get("costing_mode","legacy")
    if base["costing_mode"]=="legacy":
        legacy_assumptions={"pbg_percent":10.0,"bg_annual_charge_percent":1.5,"bg_months":12,"contingency_percent":0.0}
        for key,value in legacy_assumptions.items():
            if key not in (payload.get("assumptions") or {}):
                base["assumptions"][key]=value
    base["cost_items"]=payload.get("cost_items",[])
    base["monthly_cashflow"]=payload.get("monthly_cashflow") or base["monthly_cashflow"]
    # Existing saved schedules have no phase field; preserve their cash flows as operational.
    for row in base["monthly_cashflow"]:
        row.setdefault("phase", "Operational")
    for section, values in base.items():
        if section=="monthly_cashflow":
            st.session_state["monthly_table"]=pd.DataFrame(values)
        elif section=="cost_items":
            st.session_state["cost_items_table"]=pd.DataFrame(values,columns=COST_ITEM_COLUMNS)
        elif section=="costing_mode":
            st.session_state["costing_mode"]=values
        else:
            for key,val in values.items():
                if section == "project" and key in ("bid_due_date", "start_date") and isinstance(val, str):
                    val = date.fromisoformat(val)
                st.session_state[f"{section}_{key}"]=val

def v(section,key):
    return st.session_state.get(f"{section}_{key}")

def cash(amount,currency):
    return f"{currency} {amount:,.2f}"

def result_export(summary,payload):
    cost_items = summary.get("cost_build_up")
    return {
        "report_type": "BidROI Analyzer financial summary",
        "project": {key: payload.get("project",{}).get(key) for key in ("name","customer","tender_reference","sector","currency")},
        "illustrative": False,
        "results": {
            key: summary.get(key) for key in (
                "recognized_revenue","revenue_basis","total_direct_project_cost","total_project_cost",
                "gross_contribution","gross_margin_percent","net_contribution","net_margin_percent",
                "pbg_amount","bank_guarantee_charges","initial_funding_requirement",
                "peak_working_capital","peak_working_capital_period","payback_status",
            )
        },
        "cashflow_reconciliation": summary.get("cashflow_reconciliation"),
        "monthly_cash_flows": summary.get("monthly_cash_flows"),
        "approved_cost_items": [
            {key: item.get(key) for key in ("category","description","cost_class","cost_group","calculated_total","review_status")}
            for item in (cost_items or {}).get("items",[]) if item.get("review_status") == "Approved"
        ],
    }

@st.cache_data(show_spinner=False)
def cached_pdf_extraction(filename,content):
    return extract_pdf(filename,content).to_dict()

def show_pdf_information(extraction):
    st.markdown("#### RFP document processing")
    scanned=extraction.get("scanned_pages",[])
    info1,info2,info3=st.columns(3)
    info1.metric("File name",extraction.get("filename") or "Unknown")
    info2.metric("Number of pages",extraction.get("page_count",0))
    info3.metric("Text extraction status",extraction.get("status","unknown").replace("_"," ").title())
    st.caption(
        "Scanned or image-based pages: "
        + (", ".join(str(page) for page in scanned) if scanned else "None detected")
        + f" · OCR: {extraction.get('ocr_status','not reported').replace('_',' ')}"
    )
    if extraction.get("error"):
        st.warning(extraction["error"])
    for warning in extraction.get("warnings",[]):
        st.warning(warning)
    pages=extraction.get("pages",[])
    if pages:
        with st.expander("Extracted text preview by page"):
            remaining=12000
            for page in pages:
                page_number=page.get("page_number","?")
                page_text=page.get("text","")
                preview=page_text[:remaining]
                remaining=max(0,remaining-len(preview))
                scanned_label=" · scanned/OCR" if page.get("is_scanned") else ""
                st.markdown(f"**Page {page_number}{scanned_label}**")
                st.code(preview if preview else "No text extracted on this page.",language=None)
                for table_number,table in enumerate(page.get("tables",[]),start=1):
                    st.caption(f"Page {page_number} · Table {table_number}")
                    table_rows=table or []
                    headers=[str(value or f"Column {index+1}") for index,value in enumerate(table_rows[0])] if table_rows else []
                    for row_index,table_row in enumerate(table_rows[1:] if len(table_rows)>1 else table_rows,start=1):
                        with st.container(border=True):
                            for index,value in enumerate(table_row):
                                if value not in (None,""):
                                    label=headers[index] if index < len(headers) else f"Column {index+1}"
                                    st.caption(label)
                                    st.write(str(value))
                if remaining <= 0:
                    st.caption("Preview truncated after 12,000 characters. All page text remains stored with its source page number.")
                    break

projects=list_projects()
ids=[row["id"] for row in projects]
labels={row["id"]:row["name"] or f"Project {row['id']}" for row in projects}
options=[None,*ids]
if "selected_project" not in st.session_state:
    st.session_state.selected_project=None
if "form_initialized" not in st.session_state:
    hydrate(defaults())
    st.session_state.form_initialized=True
render_sidebar()
selected=st.sidebar.selectbox(
    "Workspace", options=options,
    format_func=lambda item: "＋ New project" if item is None else labels.get(item,f"Project {item}"),
    index=options.index(st.session_state.selected_project) if st.session_state.selected_project in options else 0)
if selected!=st.session_state.selected_project:
    st.session_state.selected_project=selected
    record=get_project(selected) if selected is not None else None
    hydrate(record["payload"] if record else defaults())
    st.session_state.pop("cashflow_editor",None)
    st.session_state.pop("rfp_upload",None)
    st.session_state.pop("pending_pdf",None)
    st.session_state.pop("pending_pdf_extraction",None)
    st.session_state.pop("cost_items_editor",None)
    for widget_key in list(st.session_state):
        if widget_key.startswith("obligation_review_"):
            del st.session_state[widget_key]
    st.rerun()
active=get_project(selected) if selected is not None else None

render_hero()
st.markdown("<div id='rfp-analysis'></div>",unsafe_allow_html=True)
upload=st.file_uploader("RFP document · PDF",type=["pdf"],help="Extracts page text and tables. OCR uses the optional Tesseract installation.",key="rfp_upload")
document_extraction=None
stored_upload_matches=False
document_rfp_sha256=None
if upload is not None:
    st.session_state.pop("pending_pdf",None)
    st.session_state.pop("pending_pdf_extraction",None)
    ok,msg=validate_pdf(upload.name,upload.getvalue())
    (st.success if ok else st.error)(msg)
    if ok:
        with st.spinner("Extracting PDF pages and tables…"):
            extraction=cached_pdf_extraction(upload.name,upload.getvalue())
        st.session_state.pending_pdf=(upload.name,upload.getvalue())
        st.session_state.pending_pdf_extraction=extraction
        document_extraction=extraction
        document_rfp_sha256=rfp_fingerprint(upload.getvalue(),upload.name,extraction)
        if active:
            stored_name,stored_content=get_project_pdf(selected)
            stored_upload_matches=(stored_content == upload.getvalue())
        show_pdf_information(extraction)
    else:
        show_pdf_information(cached_pdf_extraction(upload.name,upload.getvalue()))
elif active and active.get("rfp_filename"):
    stored_name,stored_content=get_project_pdf(selected)
    extraction=active.get("rfp_extraction")
    if extraction is None:
        if stored_name and stored_content:
            with st.spinner("Extracting the previously attached PDF…"):
                extraction=cached_pdf_extraction(stored_name,stored_content)
            save_project(
                name=active["name"],
                payload=active["payload"],
                project_id=selected,
                rfp_extraction=extraction,
            )
        else:
            extraction={
                "filename":active["rfp_filename"],"page_count":0,"status":"file_unavailable",
                "scanned_pages":[],"ocr_status":"not_run","error":"The original PDF bytes are unavailable in project storage.",
                "pages":[],"warnings":[],
            }
    document_extraction=extraction
    document_rfp_sha256=rfp_fingerprint(stored_content,stored_name,extraction)
    show_pdf_information(extraction)

review_for_cost_suggestions=None
if document_extraction and document_rfp_sha256 and document_extraction.get("pages"):
    saved_document_is_current = active is not None and (upload is None or stored_upload_matches)
    drafts=st.session_state.setdefault("rfp_review_drafts",{})
    draft=drafts.setdefault(document_rfp_sha256,{})
    ai_result=(active.get("rfp_ai_extraction") if saved_document_is_current else None) or draft.get("ai_extraction")
    review=(
        get_verified_obligations(selected,document_rfp_sha256)
        if saved_document_is_current else None
    )
    review=review or draft.get("review")
    if ai_result and review:
        # Add newly supported extraction fields to older persisted reviews without
        # replacing any prior human decisions or the original AI snapshot.
        review=build_review_document(ai_result,document_rfp_sha256,review)
        draft["review"]=review
    review_for_cost_suggestions=review
    if ai_result and review is None:
        review=build_review_document(ai_result,document_rfp_sha256)
        draft["review"]=review

    if not document_extraction.get("pages"):
        st.warning("AI extraction requires page text from PDF processing. This document has no usable page results.")
    elif st.button("Extract RFP information with AI",type="primary",key=f"ai_extract_{document_rfp_sha256[:12]}"):
        try:
            with st.spinner("Analyzing page-labeled RFP text. API usage depends on document length…"):
                ai_result=extract_rfp_information(document_extraction["pages"])
            review=build_review_document(ai_result,document_rfp_sha256,review)
            draft["ai_extraction"]=ai_result
            draft["review"]=review
            if saved_document_is_current:
                save_project_ai_extraction(selected,ai_result)
                save_verified_obligations(selected,document_rfp_sha256,review)
            st.success(f"Extraction complete across {ai_result['chunk_count']} text chunk(s). Results are saved separately from financial inputs.")
            st.rerun()
        except ExtractionError as exc:
            st.error(str(exc))
        except Exception as exc:
            st.error(f"AI extraction failed ({type(exc).__name__}). Check API configuration and try again.")
    if not saved_document_is_current:
        st.info("This RFP review is available now. Save the project below to persist its PDF, AI extraction, and verified obligations together.")
    if ai_result and review:
        st.markdown("#### RFP information · human review")
        st.caption(
            f"Provider: {ai_result.get('provider', 'unknown')} · Model: {ai_result.get('model', 'unknown')} · "
            f"Pages: {ai_result.get('page_count', 0)} · Chunks: {ai_result.get('chunk_count', 0)}. "
            "Review decisions are stored separately. Nothing is copied into the financial engine in this phase."
        )
        item_by_field={item["extraction_field"]:item for item in review.get("items",[])}
        for group, fields in FIELD_GROUPS.items():
            st.markdown(f"##### {group.replace('_', ' ').title()}")
            for field, label in fields.items():
                field_ref=f"{group}.{field}"
                item=item_by_field[field_ref]
                key_suffix=item["obligation_id"][:12]
                status=item["status"]
                ai_snapshot=item.get("ai_snapshot",{})
                page_list=item.get("source_pages") or ([item["source_page"]] if item.get("source_page") else [])
                page_label=", ".join(str(p) for p in page_list) if page_list else "Not cited"
                with st.expander(f"{label} · {status}",expanded=status in {"Conflict","Pending review"}):
                    st.caption(f"AI value: {ai_snapshot.get('value', 'Not found in RFP')}")
                    st.caption(f"Source page(s): {page_label} · Clause/reference: {item.get('clause') or 'Not identified'} · Confidence: {item.get('confidence','low').title()}")
                    if item.get("evidence"):
                        st.markdown("**Supporting evidence**")
                        st.code(item["evidence"],language=None)
                    latest_snapshot=item.get("latest_ai_snapshot",{})
                    if latest_snapshot and latest_snapshot!=ai_snapshot:
                        st.info("A later AI run found a different candidate. The prior review decision remains unchanged.")
                        latest_pages=latest_snapshot.get("source_pages",[]) or ([latest_snapshot.get("source_page")] if latest_snapshot.get("source_page") else [])
                        st.caption(f"Latest AI value: {latest_snapshot.get('value', 'Not found in RFP')} · Page(s): {', '.join(str(p) for p in latest_pages) or 'Not cited'} · Clause/reference: {latest_snapshot.get('clause') or 'Not identified'}")
                        if latest_snapshot.get("evidence"):
                            st.code(latest_snapshot["evidence"],language=None)
                    alternatives=item.get("alternatives",[])
                    has_conflict=(item.get("status")=="Conflict" or ai_snapshot.get("conflict") or latest_snapshot.get("conflict"))
                    resolution_alternatives=alternatives if has_conflict else []
                    if has_conflict:
                        st.warning("Conflicting values were extracted. Select an alternative or enter a reviewed value; no option is preselected.")
                        for alt_index, alternative in enumerate(resolution_alternatives,start=1):
                            st.markdown(f"**Alternative {alt_index}:** {alternative.get('value','')} · Page {alternative.get('source_page','?')} · {alternative.get('clause') or 'Clause not identified'}")
                            if alternative.get("evidence"):
                                st.code(alternative["evidence"],language=None)
                    with st.form(f"obligation_review_form_{key_suffix}"):
                        status_index=REVIEW_STATUSES.index(status) if status in REVIEW_STATUSES else 0
                        selected_status=st.selectbox("Review status",REVIEW_STATUSES,index=status_index,key=f"obligation_review_status_{key_suffix}")
                        alternative_labels=["Enter a reviewed value"]+[f"Alternative {i} · page {alt.get('source_page','?')}" for i,alt in enumerate(resolution_alternatives,start=1)]
                        choice=st.selectbox("Conflict resolution",alternative_labels,key=f"obligation_review_choice_{key_suffix}") if resolution_alternatives else alternative_labels[0]
                        reviewed_value=st.text_area("Reviewed value",value=item.get("review_value") or "",key=f"obligation_review_value_{key_suffix}",height=90)
                        amount,percentage=st.columns(2)
                        amount_value=amount.text_input("Amount (optional)",value=item.get("amount") or "",key=f"obligation_review_amount_{key_suffix}")
                        percentage_value=percentage.text_input("Percentage (optional)",value=item.get("percentage") or "",key=f"obligation_review_percentage_{key_suffix}")
                        unit,currency=st.columns(2)
                        unit_value=unit.text_input("Unit / basis (optional)",value=item.get("unit") or "",key=f"obligation_review_unit_{key_suffix}")
                        currency_value=currency.text_input("Currency (optional)",value=item.get("currency") or "",key=f"obligation_review_currency_{key_suffix}")
                        source_page_value=st.text_input("Reviewer source page(s) (optional)",value=item.get("reviewer_source_page") or "",key=f"obligation_review_source_page_{key_suffix}")
                        reviewer_clause_value=st.text_input("Reviewer clause/reference (optional)",value=item.get("reviewer_clause") or "",key=f"obligation_review_clause_{key_suffix}")
                        reviewer_evidence_value=st.text_area("Reviewer evidence or decision basis (optional)",value=item.get("reviewer_evidence") or "",key=f"obligation_review_evidence_{key_suffix}",height=70)
                        review_submit=st.form_submit_button("Save review")
                    if review_submit:
                        chosen_value=reviewed_value
                        if resolution_alternatives and choice!="Enter a reviewed value":
                            alternative_index=alternative_labels.index(choice)-1
                            chosen_value=resolution_alternatives[alternative_index].get("value","")
                        try:
                            updated=review_item(
                                item,status=selected_status,review_value=chosen_value,
                                amount=amount_value,percentage=percentage_value,
                                unit=unit_value,currency=currency_value,
                                reviewer_source_page=source_page_value,
                                reviewer_clause=reviewer_clause_value,
                                reviewer_evidence=reviewer_evidence_value,
                            )
                            review["items"]=[updated if existing_item["obligation_id"]==updated["obligation_id"] else existing_item for existing_item in review["items"]]
                            draft["review"]=review
                            review_for_cost_suggestions=review
                            if saved_document_is_current:
                                save_verified_obligations(selected,document_rfp_sha256,review)
                            st.success(f"Saved review for {label} as {updated['status']}.")
                        except ValueError as exc:
                            st.error(str(exc))
        st.caption("Only Confirmed and Corrected obligations are exposed by the future finance adapter. This phase does not transfer values to finance.py.")
        _confirmed_financial_obligations=confirmed_obligations_for_financial_assessment(review)

st.markdown("<div id='project-economics'></div>",unsafe_allow_html=True)
st.markdown("### Project economics")
st.markdown("<p class='bidroi-subtle'>Project assumptions, reviewed RFP scope, and bidder estimates.</p>",unsafe_allow_html=True)
if st.session_state.pop("reset_cost_items_editor_on_rerun",False):
    st.session_state.pop("cost_items_editor",None)
st.selectbox(
    "Costing mode",
    options=["detailed", "legacy"],
    format_func=lambda mode: "Detailed cost items" if mode=="detailed" else "Legacy cost categories",
    key="costing_mode",
    help="Existing projects retain legacy mode. New projects start with detailed cost items.",
)
if st.session_state.get("costing_mode")=="detailed":
    st.caption("Only approved cost items enter project profitability. Suggestions have no assumed quantity or rate. The existing cash-flow table remains the timing source.")
    if review_for_cost_suggestions and st.button(
        "Suggest cost items from confirmed RFP scope",
        key=f"suggest_cost_items_{selected or 'new'}_{(document_rfp_sha256 or 'no-rfp')[:8]}",
    ):
        suggestions=suggest_cost_items(review_for_cost_suggestions)
        current_frame=st.session_state.get("cost_items_table",pd.DataFrame(columns=COST_ITEM_COLUMNS))
        current_rows=merge_cost_suggestions(current_frame.to_dict(orient="records"),suggestions)
        st.session_state.pop("cost_items_editor",None)
        st.session_state["cost_items_table"]=pd.DataFrame(current_rows,columns=COST_ITEM_COLUMNS)
        if suggestions:
            st.rerun()
        else:
            st.info("No confirmed obligations map to a supported cost suggestion yet.")
    render_cost_item_cards(
        project_key=str(selected or "new"), columns=COST_ITEM_COLUMNS, categories=COST_CATEGORIES,
        methods=COST_METHODS, classifications=COST_CLASSIFICATIONS, groups=COST_GROUPS,
        frequencies=COST_FREQUENCIES, tax_treatments=COST_TAX_TREATMENTS, statuses=COST_ITEM_STATUSES,
    )
st.markdown("#### Monthly cash flow")
st.markdown("<p class='bidroi-subtle'>Edit one period at a time. This schedule drives funding, cash flow and payback; it is not added again to project profitability.</p>",unsafe_allow_html=True)
render_cashflow_cards(project_key=str(selected or "new"))
with st.form("project_form"):
    st.markdown("#### Project information")
    a,b,c=st.columns(3)
    with a:
        st.text_input("Project name *",key="project_name",placeholder="Regional fiber rollout")
        st.text_input("Customer / authority",key="project_customer")
        st.text_input("Tender reference",key="project_tender_reference")
    with b:
        st.selectbox("Sector",["Telecom","ICT","Data center","Power","Other"],key="project_sector")
        st.selectbox("Currency",["INR","USD","EUR","GBP","AED","SAR"],key="project_currency")
        st.number_input("Contract value",min_value=0.0,step=100000.0,key="project_contract_value")
        st.number_input("Forecast recognized contract revenue",min_value=0.0,step=100000.0,key="project_recognized_revenue",help="Required for detailed-mode profitability. Customer collections remain separate in the cash-flow schedule. Legacy projects may retain their historical collections basis.")
    with c:
        st.number_input("Project duration (months)",min_value=1,max_value=600,key="project_duration_months")
        st.date_input("Bid due date",value=None,key="project_bid_due_date")
        st.date_input("Planned start date",value=None,key="project_start_date")
    st.text_area("Project notes",key="project_notes",height=70)

    st.markdown("#### Cost build-up")
    if st.session_state.get("costing_mode")=="legacy":
        st.markdown("<p class='note'>Legacy one-time and lifecycle cost inputs, in the selected currency.</p>",unsafe_allow_html=True)
        c1,c2,c3=st.columns(3)
        with c1:
            st.number_input("CAPEX",min_value=0.0,step=10000.0,key="costs_capex")
            st.number_input("Mobilisation",min_value=0.0,step=10000.0,key="costs_mobilisation")
        with c2:
            st.number_input("Manpower",min_value=0.0,step=10000.0,key="costs_manpower")
            st.number_input("O&M",min_value=0.0,step=10000.0,key="costs_om")
        with c3:
            st.number_input("Other direct costs",min_value=0.0,step=10000.0,key="costs_other_direct")
            st.number_input("Indirect overheads",min_value=0.0,step=10000.0,key="costs_indirect_overheads")
        st.number_input("Recoverable GST (informational; excluded from project cost and margins)",min_value=0.0,step=10000.0,key="costs_recoverable_gst")
    else:
        st.caption("Cost items are edited in the mobile-friendly cost line cards above. Save the project below to persist all changes.")

    st.markdown("#### PBG & bank guarantee")
    g1,g2,g3=st.columns(3)
    with g1:
        st.number_input("PBG (% of contract value)",min_value=0.0,max_value=100.0,step=.5,key="assumptions_pbg_percent")
    with g2:
        st.number_input("Annual bank guarantee charge (%)",min_value=0.0,max_value=100.0,step=.1,key="assumptions_bg_annual_charge_percent")
    with g3:
        st.number_input("Guarantee duration (months)",min_value=0,max_value=600,key="assumptions_bg_months")

    st.markdown("#### Editable financial assumptions")
    x,y=st.columns(2)
    with x:
        st.number_input("Contingency on direct costs (%)",min_value=0.0,max_value=100.0,step=.5,key="assumptions_contingency_percent")
    with y:
        st.caption("Update these assumptions to match the bid basis before relying on the summary.")
    st.caption("Keep recoverable GST out of profitability costs. GST recovery timing is not modeled separately.")
    submit=st.form_submit_button("Save project & update analysis",type="primary",use_container_width=True)

if submit:
    project={key:v("project",key) for key in defaults()["project"]}
    project["bid_due_date"]=str(v("project","bid_due_date")) if v("project","bid_due_date") else None
    project["start_date"]=str(v("project","start_date")) if v("project","start_date") else None
    costs={key:v("costs",key) for key in defaults()["costs"]}
    assumptions={key:v("assumptions",key) for key in defaults()["assumptions"]}
    cashflow_frame=st.session_state.get("monthly_table",pd.DataFrame(defaults()["monthly_cashflow"]))
    cashflow_table=cashflow_frame.astype(object).where(pd.notna(cashflow_frame),None)
    costing_mode=st.session_state.get("costing_mode","legacy")
    if costing_mode=="detailed":
        cost_items_frame=st.session_state.get("cost_items_table",pd.DataFrame(columns=COST_ITEM_COLUMNS)).astype(object).where(pd.notna(st.session_state.get("cost_items_table",pd.DataFrame(columns=COST_ITEM_COLUMNS))),None)
        cost_items=cost_items_frame.to_dict(orient="records")
        prior_items=st.session_state.get("cost_items_table",pd.DataFrame(columns=COST_ITEM_COLUMNS)).astype(object).where(pd.notna(st.session_state.get("cost_items_table",pd.DataFrame(columns=COST_ITEM_COLUMNS))),None).to_dict(orient="records")
        cost_items=record_bidder_changes(prior_items,cost_items)
    else:
        cost_items=st.session_state.get("cost_items_table",pd.DataFrame(columns=COST_ITEM_COLUMNS)).to_dict(orient="records")
    for item in cost_items:
        if not item.get("item_id"):
            item["item_id"]=str(uuid.uuid4())
    st.session_state["cost_items_table"]=pd.DataFrame(cost_items,columns=COST_ITEM_COLUMNS)
    st.session_state["reset_cost_items_editor_on_rerun"]=True
    payload={"project":project,"costs":costs,"assumptions":assumptions,"monthly_cashflow":cashflow_table.to_dict(orient="records"),"costing_mode":costing_mode,"cost_items":cost_items}
    name=(project["name"] or "").strip()
    if not name:
        st.error("Enter a project name before saving.")
    else:
        pdf_name,pdf_bytes=st.session_state.get("pending_pdf",(None,None))
        extraction=st.session_state.get("pending_pdf_extraction")
        save_new_pdf=pdf_bytes is not None and not stored_upload_matches
        saved=save_project(
            name,payload,project_id=selected,
            rfp_filename=pdf_name if save_new_pdf else None,
            rfp_content=pdf_bytes if save_new_pdf else None,
            rfp_extraction=extraction if save_new_pdf else None,
        )
        if save_new_pdf:
            saved_rfp_sha256=rfp_fingerprint(pdf_bytes,pdf_name,extraction)
            pending_review=st.session_state.get("rfp_review_drafts",{}).get(saved_rfp_sha256,{})
            if pending_review.get("ai_extraction"):
                save_project_ai_extraction(saved,pending_review["ai_extraction"])
            if pending_review.get("review"):
                save_verified_obligations(saved,saved_rfp_sha256,pending_review["review"])
        st.session_state.selected_project=saved
        st.session_state.pop("pending_pdf",None)
        st.session_state.pop("pending_pdf_extraction",None)
        st.success("Project saved.")
        st.rerun()

st.markdown("<div id='financial-results'></div>",unsafe_allow_html=True)
if active:
    payload=get_project(selected)["payload"]
    currency=payload["project"].get("currency","INR")
    try:
        summary=calculate_summary(payload)
    except (ValueError, ArithmeticError) as exc:
        st.markdown("### Financial snapshot")
        st.warning(f"Complete the required financial inputs to calculate results: {exc}")
        st.info("Financial charts appear after the required financial inputs are complete.")
        if payload.get("costing_mode")=="detailed":
            try:
                readiness=calculate_cost_items(payload.get("cost_items",[]))
                ready_items=[item for item in readiness["items"] if item.get("review_status") not in {"Excluded","Rejected"}]
                if ready_items:
                    st.markdown("#### Cost item readiness")
                    for item in ready_items:
                        with st.container(border=True):
                            st.markdown(f"**{item.get('description') or 'Unlabeled cost item'}** · {item.get('review_status','Pending review')}")
                            st.caption("Missing inputs: " + (", ".join(item.get("missing_inputs",[])) or "None reported"))
            except (ValueError, ArithmeticError) as cost_exc:
                st.info(f"Cost items need attention before calculation: {cost_exc}")
    else:
        st.markdown("### Financial results")
        st.caption("Profitability uses the cost build-up. Funding metrics use the timed cash-flow schedule; no cost is added to both calculations.")
        st.caption(f"Profitability basis: {summary['revenue_basis']}. Customer collections are shown separately and drive cash flow.")
        if summary.get("cost_build_up") is not None:
            build_up=summary["cost_build_up"]
            st.markdown("#### Detailed cost build-up")
            cost_totals=st.columns(3)
            cost_totals[0].metric("Approved direct",cash(build_up["direct_costs"],currency))
            cost_totals[1].metric("Approved indirect",cash(build_up["indirect_costs"],currency))
            cost_totals[2].metric("CAPEX",cash(build_up["capex_costs"],currency))
            cost_totals=st.columns(3)
            cost_totals[0].metric("OPEX",cash(build_up["opex_costs"],currency))
            cost_totals[1].metric("Contingency",cash(summary["contingency"],currency))
            cost_totals[2].metric("Recoverable tax",cash(build_up["recoverable_tax"],currency))
            for item in build_up["items"]:
                total=item.get("calculated_total")
                with st.container(border=True):
                    st.markdown(f"**{item.get('description','')}** · {item.get('review_status','')}")
                    item_left,item_right=st.columns(2)
                    item_left.caption(f"{item.get('category','')} · {item.get('cost_class','')} · {item.get('cost_group','')}")
                    item_right.caption(f"{item.get('frequency','')} · {item.get('duration') or '—'} {item.get('duration_unit') or ''}")
                    item_left.write(f"Total: {cash(total,currency) if total is not None else 'Not included'}")
                    if item.get("missing_inputs"):
                        item_right.caption("Missing: " + ", ".join(item["missing_inputs"]))
                    if item.get("source_evidence"):
                        with st.expander("RFP evidence and assumptions"):
                            st.caption(f"Page {item.get('source_page') or '—'} · {item.get('clause') or 'Clause not identified'}")
                            st.code(item["source_evidence"],language=None)
                            if item.get("assumption_note"):
                                st.write(item["assumption_note"])
            if build_up["pending_item_count"]:
                st.info(f"{build_up['pending_item_count']} suggested or pending cost item(s) remain excluded until completed and approved.")
        st.markdown("#### Profitability")
        row1=st.columns(3)
        row1[0].metric("Gross contribution",cash(summary["gross_contribution"],currency))
        row1[1].metric("Gross margin",f"{summary['gross_margin_percent']:.2f}%" if summary["gross_margin_percent"] is not None else "N/A", "Forecast revenue is zero" if summary["gross_margin_percent"] is None else None)
        row1[2].metric("Net contribution",cash(summary["net_contribution"],currency))
        row2=st.columns(4)
        row2[0].metric("Net margin",f"{summary['net_margin_percent']:.2f}%" if summary["net_margin_percent"] is not None else "N/A", "Forecast revenue is zero" if summary["net_margin_percent"] is None else None)
        row2[1].metric("Total direct project cost",cash(summary["total_direct_project_cost"],currency))
        row2[2].metric("Total project cost",cash(summary["total_project_cost"],currency))
        row2[3].metric("Recoverable GST · excluded",cash(summary["recoverable_gst"],currency) if summary["recoverable_gst"] is not None else "Not entered")

        st.markdown("#### Guarantees & funding")
        row3=st.columns(3)
        row3[0].metric("PBG exposure",cash(summary["pbg_amount"],currency))
        row3[1].metric("BG commission",cash(summary["bank_guarantee_charges"],currency))
        initial=summary["initial_funding_requirement"]
        row3[2].metric("Initial funding requirement",cash(initial,currency) if initial is not None else "Not modeled", "Enter a pre-operational cash-flow row" if initial is None else None)
        row4=st.columns(4)
        peak_period=summary["peak_working_capital_period"]
        row4[0].metric("Peak working capital",cash(summary["peak_working_capital"],currency),f"Funding peak: {peak_period}" if peak_period else "No modeled cash deficit")
        row4[1].metric("Cash payback",summary["payback_status"], "First modeled operational period at or above zero" if summary["payback_period"] else None)
        row4[2].metric("Recognized contract revenue",cash(summary["recognized_revenue"],currency))
        row4[3].metric("Customer collections",cash(summary["customer_collections"],currency))

        render_financial_charts(summary,currency)

        with st.expander("Monthly cash-flow details"):
            for flow_row in summary["monthly_cash_flows"]:
                with st.container(border=True):
                    st.markdown(f"**{flow_row['period']}** · {flow_row['phase']}")
                    flow_left,flow_right=st.columns(2)
                    flow_left.caption(f"Collections · {cash(flow_row['customer_collections'],currency)}")
                    flow_right.caption(f"Outflows · {cash(flow_row['project_cash_outflows'],currency)}")
                    st.caption(f"Net · {cash(flow_row['monthly_net_cash_flow'],currency)} · Cumulative · {cash(flow_row['cumulative_cash_flow'],currency)}")

        st.markdown("#### Cost and cash-flow reconciliation")
        reconciliation=summary["cashflow_reconciliation"]
        r1,r2,r3=st.columns(3)
        r1.metric("Categorized project cost",cash(reconciliation["categorized_project_cost"],currency))
        r2.metric("Scheduled project cash outflows",cash(reconciliation["scheduled_cash_outflows"],currency))
        r3.metric("Difference · outflows minus costs",cash(reconciliation["difference"],currency))
        if reconciliation["matches"]:
            st.success("Totals reconcile. Period timing differences are allowed; this check compares overall totals.")
        else:
            direction="exceed" if reconciliation["difference"] > 0 else "are below"
            st.warning(
                f"Scheduled cash outflows {direction} categorized project costs by "
                f"{cash(abs(reconciliation['difference']),currency)}. Neither input has been changed. "
                "PBG face value and recoverable GST are excluded from categorized project cost."
            )
            saved_confirmation=payload.get("reconciliation_confirmation") or {}
            cost_total_text=f"{reconciliation['categorized_project_cost']:.2f}"
            outflow_total_text=f"{reconciliation['scheduled_cash_outflows']:.2f}"
            current_confirmation=(
                saved_confirmation.get("confirmed") is True
                and saved_confirmation.get("categorized_project_cost")==cost_total_text
                and saved_confirmation.get("scheduled_project_cash_outflows")==outflow_total_text
                and bool(str(saved_confirmation.get("explanation","")).strip())
            )
            if current_confirmation:
                st.success(f"Difference confirmed: {saved_confirmation['explanation']}")
            signature=f"{selected}_{cost_total_text}_{outflow_total_text}".replace(".","_").replace("-","neg")
            with st.form(f"reconciliation_confirmation_{signature}"):
                confirmed=st.checkbox(
                    "I confirm this reconciliation difference is intentional",
                    value=current_confirmation,
                    key=f"reconciliation_confirm_{signature}",
                )
                explanation=st.text_area(
                    "Explanation for the difference",
                    value=saved_confirmation.get("explanation","") if current_confirmation else "",
                    key=f"reconciliation_explanation_{signature}",
                )
                confirmation_submitted=st.form_submit_button("Save reconciliation confirmation")
            if confirmation_submitted:
                if confirmed and not explanation.strip():
                    st.error("Add an explanation before confirming the difference.")
                else:
                    updated_payload=dict(payload)
                    if confirmed:
                        updated_payload["reconciliation_confirmation"]={
                            "categorized_project_cost":cost_total_text,
                            "scheduled_project_cash_outflows":outflow_total_text,
                            "confirmed":True,
                            "explanation":explanation.strip(),
                        }
                    else:
                        updated_payload.pop("reconciliation_confirmation",None)
                    save_project(
                        name=payload["project"]["name"],
                        payload=updated_payload,
                        project_id=selected,
                    )
                    st.rerun()

        with st.expander("Calculation basis & treatment"):
            st.write("Gross contribution = recognized contract revenue − direct project cost. Enter recognized revenue separately when available; legacy projects without it retain their historical customer-collections basis.")
            st.write("Gross and net margins use recognized contract revenue as their denominator when supplied. Customer collections remain the cash-flow revenue schedule.")
            st.write("Total project cost = total direct cost + indirect overheads + contingency + BG commission. PBG face value is exposure, not an expense. Monthly cash outflows are not added again to this cost total.")
            st.write("Initial funding is the largest cumulative deficit within the pre-operational cash-flow periods. Peak working capital is the largest deficit across the entire schedule. Cash flows are netted by modeled period; no intra-period recovery is assumed.")
            st.write("Recoverable GST is excluded from profitability and no GST recovery timing is modeled. Financing costs other than entered BG commission are not included.")
            st.write("These are decision-support estimates. Confirm formula definitions and assumptions with your finance team.")
        st.markdown("<div id='bid-manager-assessment'></div>",unsafe_allow_html=True)
        with st.expander("Consolidated Bid Manager assessment"):
            project_info=payload.get("project",{})
            overview=st.columns(4)
            overview[0].metric("Project",project_info.get("name") or "Not entered")
            overview[1].metric("Customer / authority",project_info.get("customer") or "Not entered")
            overview[2].metric("Tender reference",project_info.get("tender_reference") or "Not entered")
            overview[3].metric("Entered contract value",cash(project_info["contract_value"],currency) if project_info.get("contract_value") not in (None,"") else "Not entered")
            st.caption("The detailed cost build-up, revenue/collections, profitability, cash flow, working capital and guarantee metrics are shown above.")
            if review_for_cost_suggestions:
                st.markdown("**RFP obligations and review state**")
                fields_to_summarize=(
                    "project_information.project_duration",
                    "project_information.implementation_period",
                    "project_information.om_period",
                    "execution_and_technical.scope_of_work",
                    "execution_and_technical.major_deliverables",
                    "execution_and_technical.hardware_equipment_requirements",
                    "execution_and_technical.software_licensing_requirements",
                    "execution_and_technical.manpower_requirements",
                    "execution_and_technical.testing_commissioning",
                    "execution_and_technical.warranty_defect_liability",
                    "execution_and_technical.support_maintenance_requirements",
                    "customer_and_tender.estimated_contract_value",
                    "customer_and_tender.emd_amount",
                    "commercial_and_financial.payment_terms",
                    "commercial_and_financial.payment_milestones",
                    "commercial_and_financial.performance_bank_guarantee",
                    "commercial_and_financial.security_deposit",
                    "commercial_and_financial.liquidated_damages",
                    "commercial_and_financial.sla_penalties",
                    "risks_eligibility_and_contractual_conditions.tender_risks",
                    "risks_eligibility_and_contractual_conditions.bidder_eligibility_criteria",
                )
                obligation_map={item.get("extraction_field"):item for item in review_for_cost_suggestions.get("items",[])}
                for field_ref in fields_to_summarize:
                    item=obligation_map.get(field_ref)
                    if not item:
                        continue
                    displayed_value=item.get("confirmed_value") if item.get("status") in {"Confirmed","Corrected"} else item.get("ai_snapshot",{}).get("value","Not found in RFP")
                    pages=item.get("source_pages") or ([item.get("source_page")] if item.get("source_page") else [])
                    with st.container(border=True):
                        st.markdown(f"**{item.get('label',field_ref)}** · {item.get('status','Pending review')}")
                        st.write(displayed_value or "Not applicable")
                        st.caption(f"Source pages: {', '.join(str(page) for page in pages) or '—'} · {item.get('clause') or 'Clause not identified'}")
                review_attention=[item for item in review_for_cost_suggestions.get("items",[]) if item.get("status") in {"Pending review","Not found","Ambiguous","Conflict","Manual review required"}]
                if review_attention:
                    st.warning(f"{len(review_attention)} RFP field(s) remain pending, missing, ambiguous, conflicting, or marked for manual review.")
            else:
                st.info("No saved or current verified-obligation review is available for this project.")

            management_risks=[]
            if summary["net_contribution"] < 0:
                management_risks.append("Forecast net contribution is negative.")
            if summary["peak_working_capital"] > 0:
                management_risks.append(f"Cash flow requires peak funding of {cash(summary['peak_working_capital'],currency)} at {summary['peak_working_capital_period']}.")
            if summary["payback_period"] is None and summary["payback_status"]=="Not achieved within the modeled period.":
                management_risks.append("Cash payback is not reached in the modeled period.")
            if not summary["cashflow_reconciliation"]["matches"]:
                management_risks.append(f"Scheduled outflows differ from categorized project costs by {cash(abs(summary['cashflow_reconciliation']['difference']),currency)}.")
            if summary.get("cost_build_up") and summary["cost_build_up"]["pending_item_count"]:
                management_risks.append(f"{summary['cost_build_up']['pending_item_count']} cost item(s) are unapproved and excluded from totals.")
            if management_risks:
                st.markdown("**Financial risks requiring management attention**")
                for risk in management_risks:
                    st.warning(risk)
            else:
                st.caption("No automatic financial risk flags were raised by the current calculations.")
            st.info("SLA penalties, liquidated damages, service credits, retention, EMD funding and security/collateral exposure are not calculated by this phase. Review their clauses separately; unsupported rules are not estimated.")
        export=json.dumps(result_export(summary,payload),ensure_ascii=False,indent=2,default=str)
        st.download_button("Download financial summary (JSON)",export,file_name="bidroi_financial_summary.json",mime="application/json",width="stretch")
elif not projects:
    st.info("Save your first project to create a financial snapshot. Entries are stored locally in SQLite.")

