from decimal import Decimal

import pytest

from bidroi.finance import MissingFinancialInput, calculate_cost_items, calculate_summary
from bidroi.database import get_project, save_project
from bidroi.cost_intelligence import merge_cost_suggestions, record_bidder_changes


def cost_item(**overrides):
    item = {
        "item_id": "item-1",
        "category": "Hardware and equipment",
        "description": "Edge router",
        "calculation_method": "fixed",
        "quantity": None,
        "unit_rate": 100,
        "percentage": None,
        "percentage_base_amount": None,
        "percentage_basis_description": "Explicit user-provided base amount",
        "frequency": "one_time",
        "duration": None,
        "unit": "unit",
        "escalation_percent_per_year": None,
        "cost_class": "CAPEX",
        "cost_group": "direct",
        "tax_treatment": "none",
        "tax_rate_percent": None,
        "rate_source": "User assumption",
        "assumption_note": "Illustrative user assumption for deterministic test.",
        "review_status": "Approved",
    }
    item.update(overrides)
    return item


def detailed_payload(items, **project_overrides):
    project = {"contract_value": 1000, "recognized_revenue": 1000}
    project.update(project_overrides)
    return {
        "project": project,
        "costing_mode": "detailed",
        "cost_items": items,
        "assumptions": {
            "pbg_percent": 10,
            "bg_annual_charge_percent": 1.5,
            "bg_months": 12,
            "contingency_percent": 10,
        },
        "monthly_cashflow": [
            {"month": "Pre-operations", "phase": "Pre-operational", "customer_collections": 0, "project_cash_outflows": 50},
            {"month": "Month 1", "phase": "Operational", "customer_collections": 500, "project_cash_outflows": 75},
            {"month": "Month 2", "phase": "Operational", "customer_collections": 100, "project_cash_outflows": 25},
        ],
    }


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        (cost_item(calculation_method="fixed", unit_rate=125.5), Decimal("125.50")),
        (cost_item(calculation_method="quantity_rate", quantity=3, unit_rate=25), Decimal("75.00")),
        (cost_item(calculation_method="manpower_monthly", quantity=2, unit_rate=1000, frequency="monthly", duration=3), Decimal("6000.00")),
        (cost_item(calculation_method="recurring", unit_rate=1000, frequency="annual", duration=3, escalation_percent_per_year=10), Decimal("3310.00")),
        (cost_item(calculation_method="recurring", unit_rate=1000, frequency="monthly", duration=13, escalation_percent_per_year=10), Decimal("13100.00")),
        (cost_item(calculation_method="percentage", percentage=5, percentage_base_amount=2000), Decimal("100.00")),
    ],
)
def test_deterministic_cost_methods_and_escalation(item, expected):
    result = calculate_cost_items([item])
    assert result["direct_costs"] == expected
    assert result["items"][0]["calculated_total"] == expected
    assert result["approved_item_count"] == 1


def test_recoverable_and_nonrecoverable_tax_treatments():
    recoverable = calculate_cost_items([cost_item(unit_rate=1000, tax_treatment="recoverable_gst", tax_rate_percent=18)])
    assert recoverable["direct_costs"] == Decimal("1000.00")
    assert recoverable["recoverable_tax"] == Decimal("180.00")
    assert recoverable["items"][0]["calculated_tax"] == Decimal("180.00")

    nonrecoverable = calculate_cost_items([cost_item(unit_rate=1000, tax_treatment="nonrecoverable_tax", tax_rate_percent=18)])
    assert nonrecoverable["direct_costs"] == Decimal("1180.00")
    assert nonrecoverable["recoverable_tax"] == Decimal("0.00")


def test_suggested_items_are_not_included_and_report_missing_fields():
    suggested = cost_item(
        calculation_method="quantity_rate", quantity=None, unit_rate=None,
        rate_source="User assumption", review_status="Suggested",
    )
    result = calculate_cost_items([suggested])
    assert result["direct_costs"] == Decimal("0.00")
    assert result["approved_item_count"] == 0
    assert result["pending_item_count"] == 1
    assert "quantity" in result["items"][0]["missing_inputs"]
    assert "unit rate" in result["items"][0]["missing_inputs"]


@pytest.mark.parametrize("status", [
    "AI Suggested", "Confirmed from RFP", "Bidder Estimate Required", "Modified by Bidder",
    "Rate Pending", "Rejected", "Manual Clarification Required", "Suggested", "Pending review",
])
def test_only_approved_new_and_legacy_statuses_enter_cost_totals(status):
    result = calculate_cost_items([cost_item(review_status=status)])
    assert result["direct_costs"] == Decimal("0.00")
    assert result["approved_item_count"] == 0


def test_bidder_edit_preserves_rfp_snapshot_and_requires_reapproval():
    original = cost_item(
        review_status="Approved", quantity=10, unit_rate=25,
        rfp_snapshot_json='{"quantity":"10","unit":"router","source_page":7}',
        bidder_change_log_json="[]",
    )
    changed = {**original, "quantity": 12, "rfp_snapshot_json": '{"quantity":"12"}'}
    updated = record_bidder_changes([original], [changed], changed_at="2026-12-08T10:00:00+00:00")[0]
    assert updated["rfp_snapshot_json"] == original["rfp_snapshot_json"]
    assert updated["review_status"] == "Modified by Bidder"
    history = __import__("json").loads(updated["bidder_change_log_json"])
    assert history[0]["changes"]["quantity"] == {"from": 10, "to": 12}
    assert calculate_cost_items([updated])["direct_costs"] == Decimal("0.00")


def test_rerun_suggestions_never_replaces_approved_bidder_rows():
    approved = cost_item(
        item_id="stable-rfp-item", description="Bidder priced router", unit_rate=999,
        review_status="Approved", rfp_snapshot_json='{"quantity":"12"}',
        bidder_change_log_json='[{"changed_at":"then"}]',
    )
    regenerated = {**approved, "description": "Different AI wording", "unit_rate": None, "review_status": "Rate Pending"}
    result = merge_cost_suggestions([approved], [regenerated, {"item_id": "new-item", "review_status": "AI Suggested"}])
    assert len(result) == 2
    assert result[0] == approved
    assert result[1]["item_id"] == "new-item"

    with pytest.raises(MissingFinancialInput, match="unit_rate"):
        calculate_cost_items([cost_item(calculation_method="quantity_rate", quantity=2, unit_rate=None)])


def test_approved_cost_rates_require_source_or_user_assumption_notes():
    with pytest.raises(MissingFinancialInput, match="RFP page, clause"):
        calculate_cost_items([cost_item(rate_source="RFP-specified")])
    referenced = cost_item(rate_source="RFP-specified", source_page="12", clause="5.3")
    assert calculate_cost_items([referenced])["direct_costs"] == Decimal("100.00")
    with pytest.raises(MissingFinancialInput, match="assumption_note"):
        calculate_cost_items([cost_item(rate_source="User-entered", assumption_note="")])


def test_detailed_mode_feeds_approved_costs_into_existing_summary_once():
    direct = cost_item(
        item_id="direct", calculation_method="quantity_rate", quantity=2, unit_rate=100,
        tax_treatment="recoverable_gst", tax_rate_percent=18,
    )
    indirect = cost_item(
        item_id="overhead", category="Project overheads", description="Bid management",
        calculation_method="fixed", unit_rate=50, cost_group="indirect", cost_class="OPEX",
    )
    result = calculate_summary(detailed_payload([direct, indirect]))
    assert result["total_direct_project_cost"] == Decimal("200.00")
    assert result["total_project_cost"] == Decimal("271.50")  # 200 + 50 + BG 1.50 + 10% contingency on direct
    assert result["cost_build_up"]["capex_costs"] == Decimal("200.00")
    assert result["cost_build_up"]["opex_costs"] == Decimal("50.00")
    assert result["recoverable_gst"] == Decimal("36.00")
    assert result["pbg_amount"] == Decimal("100.00")
    assert result["bank_guarantee_charges"] == Decimal("1.50")
    assert result["revenue"] == Decimal("1000.00")
    assert result["customer_collections"] == Decimal("600.00")
    assert result["gross_contribution"] == Decimal("800.00")
    assert result["net_contribution"] == Decimal("728.50")
    assert result["cashflow_reconciliation"]["scheduled_cash_outflows"] == Decimal("150.00")
    assert result["cashflow_reconciliation"]["categorized_project_cost"] == Decimal("271.50")
    assert sum(row["project_cash_outflows"] for row in result["monthly_cash_flows"]) == Decimal("150.00")


def test_detailed_mode_requires_approved_cost_and_separate_revenue():
    with pytest.raises(MissingFinancialInput, match="Approve at least one"):
        calculate_summary(detailed_payload([cost_item(review_status="Suggested")]))

    with pytest.raises(MissingFinancialInput, match="recognized contract revenue"):
        calculate_summary(detailed_payload([cost_item()], recognized_revenue=None))

    without_contract = detailed_payload([cost_item()],contract_value=None)
    without_contract["assumptions"].update(pbg_percent=0,bg_annual_charge_percent=0,bg_months=0,contingency_percent=0)
    assert calculate_summary(without_contract)["pbg_amount"] == Decimal("0.00")

    with_pbg = detailed_payload([cost_item()],contract_value=None)
    with_pbg["assumptions"].update(pbg_percent=10,bg_annual_charge_percent=0,bg_months=12,contingency_percent=0)
    with pytest.raises(MissingFinancialInput, match="contract_value when PBG"):
        calculate_summary(with_pbg)


def test_explicit_recognized_revenue_is_distinct_from_cash_collections_in_legacy_mode():
    payload = {
        "project": {"contract_value": 1000, "recognized_revenue": 250},
        "costs": {"capex": 10, "mobilisation": 5, "manpower": 20, "om": 3, "other_direct": 2, "indirect_overheads": 4},
        "assumptions": {"pbg_percent": 10, "bg_annual_charge_percent": 1.5, "bg_months": 12, "contingency_percent": 10},
        "monthly_cashflow": [
            {"month": "Pre-operations", "phase": "Pre-operational", "revenue": 0, "expenditure": 80},
            {"month": "Month 1", "phase": "Operational", "revenue": 40, "expenditure": 20},
            {"month": "Month 2", "phase": "Operational", "revenue": 100, "expenditure": 20},
        ],
    }
    result = calculate_summary(payload)
    assert result["recognized_revenue"] == Decimal("250.00")
    assert result["customer_collections"] == Decimal("140.00")
    assert result["revenue"] == Decimal("250.00")
    assert result["gross_contribution"] == Decimal("210.00")


def test_detailed_cost_items_round_trip_in_existing_project_payload(tmp_path):
    item = cost_item(
        scope_reference="execution_and_technical.hardware_equipment_requirements",
        source_page="20",clause="5.1",quantity=4,unit="routers",
        extraction_confidence="high",duration_unit="months",vendor_reference="Quote Q-17",
        rfp_snapshot_json='{"quantity":"4","unit":"routers"}',bidder_change_log_json="[]",
    )
    project_id = save_project(
        "Detailed build-up",{
            "project":{"name":"Detailed build-up","contract_value":1000,"recognized_revenue":1200},
            "costing_mode":"detailed","cost_items":[item],
            "costs":{},"assumptions":{},"monthly_cashflow":[],
        },db_path=tmp_path/"projects.db",
    )
    reopened=get_project(project_id,tmp_path/"projects.db")
    assert reopened["payload"]["cost_items"]==[item]
    assert reopened["payload"]["costing_mode"]=="detailed"
