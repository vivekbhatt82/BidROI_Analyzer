"""Wholly synthetic, sanitized project and RFP for read-only public demos."""
from __future__ import annotations

from copy import deepcopy
import pymupdf


def demo_pdf_bytes() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((52, 64), "ILLUSTRATIVE FICTIONAL RFP", fontsize=18, color=(0.06, 0.14, 0.25))
    page.insert_textbox(
        pymupdf.Rect(52, 95, 540, 390),
        "Synthetic demonstration document. No real customer, tender, contract, or project is represented.\n\n"
        "Project: Regional Connectivity Demonstration\n"
        "Scope: Supply, install, and commission 120 network routers across 30 fictional sites.\n"
        "Implementation: Complete rollout within 4 months of notice to proceed.\n"
        "Operations: Provide network operations and maintenance for 12 months after acceptance.\n"
        "Payment: Monthly service payments are subject to acceptance.\n"
        "Performance security: 10 percent of the illustrative contract value.\n"
        "Commercial values in the app are demonstrative assumptions, not quoted market prices.",
        fontsize=11, lineheight=1.4, color=(0.12, 0.2, 0.3),
    )
    second = document.new_page(width=595, height=842)
    second.insert_text((52, 64), "ILLUSTRATIVE BILL OF QUANTITIES", fontsize=16, color=(0.06, 0.14, 0.25))
    second.insert_textbox(
        pymupdf.Rect(52, 95, 540, 300),
        "All quantities and descriptions below are fictional and included only to demonstrate evidence review.\n\n"
        "Network router | Quantity: 120 | Unit: each\n"
        "Site installation | Quantity: 30 | Unit: sites\n"
        "Network operations and maintenance | Duration: 12 months\n"
        "Source references in this sample are illustrative.",
        fontsize=11, lineheight=1.5, color=(0.12, 0.2, 0.3),
    )
    content = document.tobytes()
    document.close()
    return content


def demo_payload() -> dict:
    """Return a deep copy so a demo session cannot mutate shared fixture state."""
    items = [
        {
            "item_id": "demo-router-capex", "category": "Hardware and equipment",
            "description": "Illustrative network router supply", "scope_reference": "BOQ · page 2",
            "source_page": "2", "clause": "Illustrative BOQ", "source_evidence": "Network router | Quantity: 120 | Unit: each",
            "extraction_confidence": "Illustrative", "calculation_method": "quantity_rate",
            "quantity": 120, "unit": "each", "unit_rate": 30000, "percentage": None,
            "percentage_base_amount": None, "percentage_basis_description": None,
            "frequency": "one_time", "duration": None, "duration_unit": None,
            "start_period": None, "end_period": None, "escalation_percent_per_year": None,
            "cost_class": "CAPEX", "cost_group": "direct", "tax_treatment": "none",
            "tax_rate_percent": None, "rate_source": "User assumption", "vendor_reference": "Fictional assumption",
            "assumption_note": "Demonstration-only unit rate; not a market quote.", "review_status": "Approved",
            "rfp_snapshot_json": '{"quantity":"120","unit":"each","demo":true}', "bidder_change_log_json": "[]",
        },
        {
            "item_id": "demo-manpower-opex", "category": "Manpower and professional services",
            "description": "Illustrative network rollout team", "scope_reference": "Project assumption",
            "source_page": "1", "clause": "Illustrative assumption", "source_evidence": "All costs and rates in this demo are fictional.",
            "extraction_confidence": "Illustrative", "calculation_method": "manpower_monthly",
            "quantity": 5, "unit": "person", "unit_rate": 60000, "percentage": None,
            "percentage_base_amount": None, "percentage_basis_description": None,
            "frequency": "monthly", "duration": 12, "duration_unit": "months",
            "start_period": "Month 1", "end_period": "Month 12", "escalation_percent_per_year": None,
            "cost_class": "OPEX", "cost_group": "direct", "tax_treatment": "none",
            "tax_rate_percent": None, "rate_source": "User assumption", "vendor_reference": "Fictional assumption",
            "assumption_note": "Demonstration-only monthly rate; not a market quote.", "review_status": "Approved",
            "rfp_snapshot_json": '{"scope":"fictional manpower assumption","demo":true}', "bidder_change_log_json": "[]",
        },
        {
            "item_id": "demo-om-opex", "category": "Operations and maintenance",
            "description": "Illustrative network O&M service", "scope_reference": "O&M · page 1",
            "source_page": "1", "clause": "Illustrative scope", "source_evidence": "Operations and maintenance for 12 months after acceptance.",
            "extraction_confidence": "Illustrative", "calculation_method": "recurring",
            "quantity": None, "unit": "month", "unit_rate": 80000, "percentage": None,
            "percentage_base_amount": None, "percentage_basis_description": None,
            "frequency": "monthly", "duration": 12, "duration_unit": "months",
            "start_period": "Month 1", "end_period": "Month 12", "escalation_percent_per_year": None,
            "cost_class": "OPEX", "cost_group": "direct", "tax_treatment": "none",
            "tax_rate_percent": None, "rate_source": "User assumption", "vendor_reference": "Fictional assumption",
            "assumption_note": "Demonstration-only recurring rate; not a market quote.", "review_status": "Approved",
            "rfp_snapshot_json": '{"duration":"12 months","demo":true}', "bidder_change_log_json": "[]",
        },
        {
            "item_id": "demo-overhead", "category": "Project overheads",
            "description": "Illustrative project coordination overhead", "scope_reference": "Project assumption",
            "source_page": None, "clause": None, "source_evidence": None,
            "extraction_confidence": "Illustrative", "calculation_method": "fixed",
            "quantity": None, "unit": None, "unit_rate": 250000, "percentage": None,
            "percentage_base_amount": None, "percentage_basis_description": None,
            "frequency": "one_time", "duration": None, "duration_unit": None,
            "start_period": None, "end_period": None, "escalation_percent_per_year": None,
            "cost_class": "OPEX", "cost_group": "indirect", "tax_treatment": "none",
            "tax_rate_percent": None, "rate_source": "User assumption", "vendor_reference": "Fictional assumption",
            "assumption_note": "Demonstration-only overhead assumption.", "review_status": "Approved",
            "rfp_snapshot_json": '{"demo":true}', "bidder_change_log_json": "[]",
        },
    ]
    cashflow = [{"month": "Pre-operations", "phase": "Pre-operational", "revenue": 0, "expenditure": 2000000}]
    for month in range(1, 13):
        cashflow.append({
            "month": f"Month {month}", "phase": "Operational", "revenue": 1000000,
            "expenditure": 569416.67 if month < 12 else 569416.63,
        })
    payload = {
        "project": {
            "name": "Regional Connectivity Demonstration", "customer": "Fictional Public Authority",
            "tender_reference": "DEMO-RFP-001", "sector": "Telecom", "currency": "INR",
            "contract_value": 10000000, "recognized_revenue": 12000000, "duration_months": 12,
        },
        "costing_mode": "detailed", "cost_items": items,
        "assumptions": {"pbg_percent": 10, "bg_annual_charge_percent": 1.5, "bg_months": 12, "contingency_percent": 5},
        "monthly_cashflow": cashflow,
    }
    return deepcopy(payload)


def demo_obligations() -> list[dict[str, str]]:
    return [
        {"name": "Hardware BOQ", "value": "120 network routers", "source": "Page 2 · Illustrative BOQ", "status": "Confirmed · demo"},
        {"name": "Implementation", "value": "4 months", "source": "Page 1 · Project scope", "status": "Confirmed · demo"},
        {"name": "O&M", "value": "12 months after acceptance", "source": "Page 1 · Project scope", "status": "Confirmed · demo"},
        {"name": "PBG", "value": "10% of illustrative contract value", "source": "Page 1 · Project scope", "status": "Confirmed · demo"},
    ]
