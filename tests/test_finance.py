from decimal import Decimal

import pytest

from bidroi.finance import MissingFinancialInput, calculate_summary, money


def payload_with(**overrides):
    payload = {
        "project": {"contract_value": 1000},
        "costs": {
            "capex": 10,
            "mobilisation": 5,
            "manpower": 20,
            "om": 3,
            "other_direct": 2,
            "indirect_overheads": 4,
            "recoverable_gst": 18,
        },
        "assumptions": {
            "pbg_percent": 10,
            "bg_annual_charge_percent": 1.5,
            "bg_months": 12,
            "contingency_percent": 10,
        },
        "monthly_cashflow": [
            {"month": "Pre-operations", "phase": "Pre-operational", "revenue": 0, "expenditure": 80},
            {"month": "Month 1", "phase": "Operational", "revenue": 40, "expenditure": 20},
            {"month": "Month 2", "phase": "Operational", "revenue": 100, "expenditure": 20},
        ],
    }
    payload.update(overrides)
    return payload


def test_profitability_totals_margins_and_guarantee_treatment():
    result = calculate_summary(payload_with())

    assert result["revenue"] == Decimal("140.00")
    assert result["total_direct_project_cost"] == Decimal("40.00")
    assert result["direct_costs"] == result["total_direct_project_cost"]
    assert result["gross_contribution"] == Decimal("100.00")
    assert result["gross_margin_percent"] == Decimal("71.43")
    assert result["net_contribution"] == Decimal("90.50")
    assert result["net_margin_percent"] == Decimal("64.64")
    assert result["pbg_amount"] == Decimal("100.00")
    assert result["bank_guarantee_charges"] == Decimal("1.50")
    assert result["contingency"] == Decimal("4.00")
    assert result["total_project_cost"] == Decimal("49.50")
    assert result["recoverable_gst"] == Decimal("18.00")
    # PBG face value is exposure, not a project cost; timed cash outflows are not added twice.
    assert result["total_project_cost"] != Decimal("149.50")
    assert all(
        isinstance(result[key], Decimal)
        for key in (
            "revenue", "total_direct_project_cost", "total_project_cost",
            "gross_contribution", "gross_margin_percent", "net_contribution",
            "net_margin_percent", "pbg_amount", "bank_guarantee_charges",
        )
    )
    assert isinstance(result["monthly_cash_flows"][0]["cumulative_cash_flow"], Decimal)


def test_cashflow_initial_funding_peak_period_and_monthly_rows():
    result = calculate_summary(payload_with())

    assert result["initial_funding_requirement"] == Decimal("80.00")
    assert result["peak_working_capital"] == Decimal("80.00")
    assert result["peak_working_capital_period"] == "Pre-operations"
    assert result["payback_period"] == "Month 2"
    assert result["payback_month"] == Decimal("2")
    assert result["payback_status"] == "Month 2"
    assert result["monthly_cash_flows"] == [
        {
            "period": "Pre-operations",
            "phase": "Pre-operational",
            "customer_collections": Decimal("0.00"),
            "project_cash_outflows": Decimal("80.00"),
            "monthly_net_cash_flow": Decimal("-80.00"),
            "cumulative_cash_flow": Decimal("-80.00"),
        },
        {
            "period": "Month 1",
            "phase": "Operational",
            "customer_collections": Decimal("40.00"),
            "project_cash_outflows": Decimal("20.00"),
            "monthly_net_cash_flow": Decimal("20.00"),
            "cumulative_cash_flow": Decimal("-60.00"),
        },
        {
            "period": "Month 2",
            "phase": "Operational",
            "customer_collections": Decimal("100.00"),
            "project_cash_outflows": Decimal("20.00"),
            "monthly_net_cash_flow": Decimal("80.00"),
            "cumulative_cash_flow": Decimal("20.00"),
        },
    ]


def test_peak_working_capital_can_occur_after_initial_funding_period():
    payload = payload_with()
    payload["monthly_cashflow"] = [
        {"month": "Pre-operations", "phase": "Pre-operational", "revenue": 0, "expenditure": 80},
        {"month": "Month 1", "phase": "Operational", "revenue": 100, "expenditure": 0},
        {"month": "Month 2", "phase": "Operational", "revenue": 0, "expenditure": 120},
    ]
    result = calculate_summary(payload)

    assert result["initial_funding_requirement"] == Decimal("80.00")
    assert result["peak_working_capital"] == Decimal("100.00")
    assert result["peak_working_capital_period"] == "Month 2"
    assert result["payback_period"] == "Month 1"


def test_zero_revenue_and_zero_investment_has_no_payback():
    payload = payload_with()
    payload["monthly_cashflow"] = [
        {"month": "Pre-operations", "phase": "Pre-operational", "revenue": 0, "expenditure": 0},
        {"month": "Month 1", "phase": "Operational", "revenue": 0, "expenditure": 0},
    ]
    payload["costs"] = {key: 0 for key in payload["costs"]}
    payload["assumptions"].update(pbg_percent=0, bg_annual_charge_percent=0, bg_months=0, contingency_percent=0)
    result = calculate_summary(payload)

    assert result["revenue"] == Decimal("0.00")
    assert result["gross_margin_percent"] is None
    assert result["net_margin_percent"] is None
    assert result["initial_funding_requirement"] == Decimal("0.00")
    assert result["peak_working_capital"] == Decimal("0.00")
    assert result["payback_period"] is None
    assert result["payback_month"] is None
    assert result["payback_status"] == "Not applicable — no initial investment."


def test_negative_cashflow_without_recovery_has_no_payback():
    payload = payload_with()
    payload["monthly_cashflow"] = [
        {"month": "Pre-operations", "phase": "Pre-operational", "revenue": 0, "expenditure": 25},
        {"month": "Month 1", "phase": "Operational", "revenue": 0, "expenditure": 5},
        {"month": "Month 2", "phase": "Operational", "revenue": 5, "expenditure": 10},
    ]
    result = calculate_summary(payload)

    assert result["initial_funding_requirement"] == Decimal("25.00")
    assert result["peak_working_capital"] == Decimal("35.00")
    assert result["peak_working_capital_period"] == "Month 2"
    assert result["payback_period"] is None
    assert result["payback_month"] is None
    assert result["payback_status"] == "Not achieved within the modeled period."


def test_payback_is_reported_as_first_nonnegative_operational_period():
    payload = payload_with()
    payload["monthly_cashflow"] = [
        {"month": "Month 1", "revenue": 5, "expenditure": 10},
        {"month": "Month 2", "revenue": 10, "expenditure": 5},
        {"month": "Month 3", "revenue": 500, "expenditure": 0},
    ]
    result = calculate_summary(payload)

    assert result["payback_period"] == "Month 2"
    assert result["payback_month"] == Decimal("2")
    assert result["payback_status"] == "Month 2"


def test_legacy_schedule_without_phase_remains_usable_but_initial_funding_is_unmodeled():
    payload = payload_with()
    payload["monthly_cashflow"] = [
        {"month": "Month 1", "revenue": 0, "expenditure": 12},
        {"month": "Month 2", "revenue": 20, "expenditure": 0},
    ]
    result = calculate_summary(payload)

    assert result["initial_funding_requirement"] is None
    assert result["monthly_cash_flows"][0]["phase"] == "Operational"
    assert result["payback_period"] == "Month 2"


def test_missing_required_inputs_are_not_silently_treated_as_zero():
    payload = payload_with()
    del payload["costs"]["capex"]
    with pytest.raises(MissingFinancialInput, match="costs.capex"):
        calculate_summary(payload)

    payload = payload_with()
    del payload["monthly_cashflow"][0]["expenditure"]
    with pytest.raises(MissingFinancialInput, match="project_cash_outflows"):
        calculate_summary(payload)


def test_recoverable_gst_is_optional_and_excluded_from_project_cost():
    payload = payload_with()
    payload["costs"].pop("recoverable_gst")
    result = calculate_summary(payload)

    assert result["recoverable_gst"] is None
    assert result["total_project_cost"] == Decimal("49.50")


def test_matching_reconciliation_excludes_pbg_face_and_recoverable_gst():
    payload = payload_with()
    payload["monthly_cashflow"][0]["expenditure"] = 30
    payload["monthly_cashflow"][1]["expenditure"] = 15
    payload["monthly_cashflow"][2]["expenditure"] = 4.5

    result = calculate_summary(payload)
    reconciliation = result["cashflow_reconciliation"]

    assert result["pbg_amount"] == Decimal("100.00")
    assert result["recoverable_gst"] == Decimal("18.00")
    assert result["total_project_cost"] == Decimal("49.50")
    assert reconciliation["categorized_project_cost"] == Decimal("49.50")
    assert reconciliation["scheduled_cash_outflows"] == Decimal("49.50")
    assert reconciliation["difference"] == Decimal("0.00")
    assert reconciliation["matches"] is True


def test_reconciliation_ignores_timing_when_aggregate_outflows_match():
    first_timing = payload_with()
    first_timing["monthly_cashflow"][0]["expenditure"] = 49.5
    first_timing["monthly_cashflow"][1]["expenditure"] = 0
    first_timing["monthly_cashflow"][2]["expenditure"] = 0
    second_timing = payload_with()
    second_timing["monthly_cashflow"][0]["expenditure"] = 0
    second_timing["monthly_cashflow"][1]["expenditure"] = 49.5
    second_timing["monthly_cashflow"][2]["expenditure"] = 0

    assert calculate_summary(first_timing)["cashflow_reconciliation"]["matches"] is True
    assert calculate_summary(second_timing)["cashflow_reconciliation"]["matches"] is True


def test_reconciliation_reports_mismatch_without_adjusting_inputs():
    payload = payload_with()
    payload["monthly_cashflow"][0]["expenditure"] = 30
    payload["monthly_cashflow"][1]["expenditure"] = 15
    payload["monthly_cashflow"][2]["expenditure"] = 5.5

    result = calculate_summary(payload)
    reconciliation = result["cashflow_reconciliation"]

    assert reconciliation["categorized_project_cost"] == Decimal("49.50")
    assert reconciliation["scheduled_cash_outflows"] == Decimal("50.50")
    assert reconciliation["difference"] == Decimal("1.00")
    assert reconciliation["matches"] is False
    assert result["total_project_cost"] == Decimal("49.50")
    assert sum((row["project_cash_outflows"] for row in result["monthly_cash_flows"]), Decimal("0")) == Decimal("50.50")


def test_preoperational_rows_must_precede_operational_rows():
    payload = payload_with()
    payload["monthly_cashflow"] = [
        {"month": "Month 1", "phase": "Operational", "revenue": 0, "expenditure": 0},
        {"month": "Pre-operations", "phase": "Pre-operational", "revenue": 0, "expenditure": 1},
    ]
    with pytest.raises(ValueError, match="must appear before"):
        calculate_summary(payload)


def test_money_uses_decimal_rounding_and_rejects_nonfinite_values():
    assert money("1.005") == Decimal("1.01")
    assert isinstance(money(1.25), Decimal)
    with pytest.raises(MissingFinancialInput):
        money(None, "test field")
    with pytest.raises(ValueError, match="finite"):
        money("NaN")


def test_empty_schedule_and_invalid_assumptions_are_rejected():
    payload = payload_with()
    payload["monthly_cashflow"] = []
    with pytest.raises(MissingFinancialInput, match="At least one"):
        calculate_summary(payload)

    payload = payload_with()
    payload["assumptions"]["pbg_percent"] = -1
    with pytest.raises(ValueError, match="non-negative"):
        calculate_summary(payload)
