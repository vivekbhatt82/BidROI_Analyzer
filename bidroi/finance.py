"""Deterministic financial calculations; no AI, I/O, or database access."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any


CENT = Decimal("0.01")
PERCENT = Decimal("0.01")
DIRECT_COST_KEYS = ("capex", "mobilisation", "manpower", "om", "other_direct")
PRE_OPERATIONAL = "pre-operational"
OPERATIONAL = "operational"
COST_CATEGORIES = (
    "Hardware and equipment", "Software and licences", "Implementation and installation",
    "Mobilization", "Manpower and professional services", "Civil and infrastructure works",
    "Testing and commissioning", "Operations and maintenance", "Warranty and AMC",
    "Logistics and transportation", "Project overheads", "Financing costs (excluding BG commission)",
    "Other project-specific expenses",
)
COST_METHODS = ("fixed", "quantity_rate", "manpower_monthly", "recurring", "percentage")
COST_FREQUENCIES = ("one_time", "monthly", "annual")
COST_TAX_TREATMENTS = ("none", "recoverable_gst", "nonrecoverable_tax")
COST_GROUPS = ("direct", "indirect")
COST_CLASSIFICATIONS = ("CAPEX", "OPEX")
COST_ITEM_STATUSES = (
    "AI Suggested", "Confirmed from RFP", "Bidder Estimate Required", "Modified by Bidder",
    "Rate Pending", "Approved", "Rejected", "Manual Clarification Required",
    # Retained for existing saved projects.
    "Suggested", "Pending review", "Excluded", "Manual review required",
)


class MissingFinancialInput(ValueError):
    """Raised when a required monetary or assumption input is absent."""


def money(value: Any, field: str = "amount") -> Decimal:
    """Convert a numeric input to a cent-rounded Decimal without defaulting missing data."""
    if value is None or value == "":
        raise MissingFinancialInput(f"Missing financial input: {field}")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid financial input for {field}: {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"Financial input for {field} must be finite.")
    return result.quantize(CENT, rounding=ROUND_HALF_UP)


def _required(mapping: dict[str, Any], key: str, field: str) -> Any:
    if key not in mapping or mapping[key] is None or mapping[key] == "":
        raise MissingFinancialInput(f"Missing financial input: {field}")
    return mapping[key]


def _percentage(mapping: dict[str, Any], key: str, field: str) -> Decimal:
    value = Decimal(str(_required(mapping, key, field)))
    if not value.is_finite() or value < 0:
        raise ValueError(f"{field} must be a finite, non-negative percentage.")
    return value


def _cashflow_amount(row: dict[str, Any], primary: str, legacy: str, field: str) -> Decimal:
    # Accept the existing database keys so saved projects remain usable.
    key = primary if primary in row else legacy
    return money(_required(row, key, field), field)


def _cost_decimal(item: dict[str, Any], key: str, field: str, *, optional: bool = False) -> Decimal | None:
    value = item.get(key)
    if value is None or value == "":
        if optional:
            return None
        raise MissingFinancialInput(f"Missing financial input: {field}")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid financial input for {field}.") from exc
    if not result.is_finite() or result < 0:
        raise ValueError(f"{field} must be a finite, non-negative number.")
    return result


def _cost_period_count(value: Any, field: str) -> int:
    number = _cost_decimal({"value": value}, "value", field)
    assert number is not None
    if number != number.to_integral_value() or number <= 0:
        raise ValueError(f"{field} must be a positive whole number of periods.")
    return int(number)


def calculate_cost_items(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministically calculate approved detailed cost lines; suggestions are never totaled."""
    if not isinstance(items, list):
        raise ValueError("cost_items must be a list.")
    calculated: list[dict[str, Any]] = []
    direct_total = Decimal("0.00")
    indirect_total = Decimal("0.00")
    capex_total = Decimal("0.00")
    opex_total = Decimal("0.00")
    recoverable_tax_total = Decimal("0.00")
    approved_count = 0
    pending_count = 0

    for index, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"cost_items[{index}] must be an object.")
        item = dict(raw)
        status = str(item.get("review_status") or "Pending review")
        if status not in COST_ITEM_STATUSES:
            raise ValueError(f"cost_items[{index}].review_status is unsupported.")
        if status != "Approved":
            pending_count += status not in {"Excluded", "Rejected"}
            calculated.append({
                **item,
                "calculated_base_cost": None,
                "calculated_tax": None,
                "calculated_total": None,
                "missing_inputs": _missing_cost_inputs(item),
            })
            continue

        if not str(item.get("description") or "").strip():
            raise MissingFinancialInput(f"Missing financial input: cost_items[{index}].description")
        if item.get("category") not in COST_CATEGORIES:
            raise ValueError(f"cost_items[{index}].category is unsupported.")
        if item.get("cost_class") not in COST_CLASSIFICATIONS:
            raise ValueError(f"cost_items[{index}].cost_class must be CAPEX or OPEX.")
        if item.get("rate_source") not in {"RFP-specified", "User-entered", "User assumption"}:
            raise MissingFinancialInput(f"Missing financial input: cost_items[{index}].rate_source")
        if item.get("rate_source") == "RFP-specified" and not any(
            str(item.get(key) or "").strip() for key in ("source_page", "clause", "scope_reference")
        ):
            raise MissingFinancialInput(f"Provide an RFP page, clause, or obligation reference for cost_items[{index}].rate_source")
        assumption_note = str(item.get("assumption_note") or "").strip()
        if item.get("rate_source") in {"User-entered", "User assumption"} and (
            not assumption_note or "enter quantity/rate" in assumption_note.casefold()
        ):
            raise MissingFinancialInput(f"Document the rate source or assumption for cost_items[{index}].assumption_note")

        method = str(item.get("calculation_method") or "")
        if method not in COST_METHODS:
            raise ValueError(f"cost_items[{index}].calculation_method is unsupported.")
        frequency = str(item.get("frequency") or "one_time")
        if frequency not in COST_FREQUENCIES:
            raise ValueError(f"cost_items[{index}].frequency is unsupported.")
        group = str(item.get("cost_group") or "direct").lower()
        if group not in COST_GROUPS:
            raise ValueError(f"cost_items[{index}].cost_group must be direct or indirect.")
        tax_treatment = str(item.get("tax_treatment") or "none")
        if tax_treatment not in COST_TAX_TREATMENTS:
            raise ValueError(f"cost_items[{index}].tax_treatment is unsupported.")

        field_prefix = f"cost_items[{index}]"
        if method in {"quantity_rate", "manpower_monthly"} and not str(item.get("unit") or "").strip():
            raise MissingFinancialInput(f"Missing financial input: {field_prefix}.unit")
        if method == "percentage" and not str(item.get("percentage_basis_description") or "").strip():
            raise MissingFinancialInput(f"Missing financial input: {field_prefix}.percentage_basis_description")
        if method == "fixed":
            base_per_period = _cost_decimal(item, "unit_rate", f"{field_prefix}.fixed_amount")
        elif method == "quantity_rate":
            quantity = _cost_decimal(item, "quantity", f"{field_prefix}.quantity")
            unit_rate = _cost_decimal(item, "unit_rate", f"{field_prefix}.unit_rate")
            base_per_period = quantity * unit_rate
        elif method == "manpower_monthly":
            if frequency != "monthly":
                raise ValueError(f"{field_prefix}.manpower_monthly requires monthly frequency.")
            quantity = _cost_decimal(item, "quantity", f"{field_prefix}.quantity")
            monthly_rate = _cost_decimal(item, "unit_rate", f"{field_prefix}.monthly_rate")
            base_per_period = quantity * monthly_rate
        elif method == "percentage":
            percentage = _cost_decimal(item, "percentage", f"{field_prefix}.percentage")
            percentage_base = _cost_decimal(item, "percentage_base_amount", f"{field_prefix}.percentage_base_amount")
            base_per_period = percentage_base * percentage / Decimal("100")
        else:  # recurring, priced per monthly or annual period
            if frequency == "one_time":
                raise ValueError(f"{field_prefix}.recurring requires monthly or annual frequency.")
            base_per_period = _cost_decimal(item, "unit_rate", f"{field_prefix}.recurring_rate")

        assert base_per_period is not None
        if frequency == "one_time":
            period_count = 1
        else:
            period_count = _cost_period_count(item.get("duration"), f"{field_prefix}.duration")

        escalation = _cost_decimal(item, "escalation_percent_per_year", f"{field_prefix}.escalation_percent_per_year", optional=True) or Decimal("0")
        if frequency == "one_time" and escalation:
            raise ValueError(f"{field_prefix}.escalation_percent_per_year only applies to recurring costs.")
        escalation_factor = Decimal("1") + escalation / Decimal("100")
        periods_per_year = 12 if frequency == "monthly" else 1
        base_cost = sum(
            (base_per_period * (escalation_factor ** ((period - 1) // periods_per_year)) for period in range(1, period_count + 1)),
            Decimal("0"),
        ).quantize(CENT, rounding=ROUND_HALF_UP)

        tax_rate = Decimal("0")
        if tax_treatment != "none":
            tax_rate = _cost_decimal(item, "tax_rate_percent", f"{field_prefix}.tax_rate_percent")
        tax_amount = (base_cost * tax_rate / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
        recoverable_tax = tax_amount if tax_treatment == "recoverable_gst" else Decimal("0.00")
        included_tax = tax_amount if tax_treatment == "nonrecoverable_tax" else Decimal("0.00")
        line_total = base_cost + included_tax
        if group == "direct":
            direct_total += line_total
        else:
            indirect_total += line_total
        if item.get("cost_class") == "CAPEX":
            capex_total += line_total
        else:
            opex_total += line_total
        recoverable_tax_total += recoverable_tax
        approved_count += 1
        calculated.append({
            **item,
            "calculated_base_cost": base_cost,
            "calculated_tax": tax_amount,
            "calculated_total": line_total,
            "recoverable_tax": recoverable_tax,
            "period_count": period_count,
            "missing_inputs": [],
        })

    return {
        "items": calculated,
        "direct_costs": direct_total.quantize(CENT, rounding=ROUND_HALF_UP),
        "indirect_costs": indirect_total.quantize(CENT, rounding=ROUND_HALF_UP),
        "capex_costs": capex_total.quantize(CENT, rounding=ROUND_HALF_UP),
        "opex_costs": opex_total.quantize(CENT, rounding=ROUND_HALF_UP),
        "recoverable_tax": recoverable_tax_total.quantize(CENT, rounding=ROUND_HALF_UP),
        "approved_item_count": approved_count,
        "pending_item_count": pending_count,
    }


def _missing_cost_inputs(item: dict[str, Any]) -> list[str]:
    method = str(item.get("calculation_method") or "")
    frequency = str(item.get("frequency") or "one_time")
    required: list[str] = ["description", "rate source"]
    if method == "fixed":
        required.append("amount / unit rate")
    elif method == "quantity_rate":
        required.extend(("quantity", "unit of measure", "unit rate"))
    elif method == "manpower_monthly":
        required.extend(("quantity", "unit of measure", "monthly rate", "duration in months"))
    elif method == "recurring":
        required.append("recurring unit rate")
        if frequency == "one_time":
            required.append("monthly or annual frequency")
    elif method == "percentage":
        required.extend(("percentage", "percentage basis amount", "percentage basis description"))
    if frequency in {"monthly", "annual"} and method != "manpower_monthly":
        required.append("duration in periods")
    if item.get("tax_treatment") in {"recoverable_gst", "nonrecoverable_tax"}:
        required.append("tax rate")
    if item.get("rate_source") == "RFP-specified" and not any(
        str(item.get(key) or "").strip() for key in ("source_page", "clause", "scope_reference")
    ):
        required.append("RFP source reference")
    note = str(item.get("assumption_note") or "").strip()
    if item.get("rate_source") in {"User-entered", "User assumption"} and (
        not note or "enter quantity/rate" in note.casefold()
    ):
        required.append("rate source / assumption note")
    field_map = {
        "description": "description",
        "rate source": "rate_source",
        "amount / unit rate": "unit_rate",
        "unit rate": "unit_rate",
        "monthly rate": "unit_rate",
        "recurring unit rate": "unit_rate",
        "quantity": "quantity",
        "unit of measure": "unit",
        "duration in months": "duration",
        "duration in periods": "duration",
        "monthly or annual frequency": "frequency",
        "percentage": "percentage",
        "percentage basis amount": "percentage_base_amount",
        "percentage basis description": "percentage_basis_description",
        "tax rate": "tax_rate_percent",
    }
    return [
        label for label in required
        if label not in field_map or item.get(field_map[label]) in (None, "")
    ]


def calculate_summary(payload: dict[str, Any]) -> dict[str, Any]:
    """Calculate profitability and cash-flow results from an explicit input snapshot.

    Cost build-up inputs determine project profitability. The monthly cash-flow schedule
    determines funding and payback timing. Monthly outflows are never added again to
    project cost, preventing duplication between the cost build-up and cash-flow view.
    """
    costs = payload.get("costs") or {}
    assumptions = payload.get("assumptions") or {}
    project = payload.get("project") or {}
    monthly = payload.get("monthly_cashflow")
    costing_mode = payload.get("costing_mode", "legacy")

    cost_build_up = None
    if costing_mode == "detailed":
        cost_build_up = calculate_cost_items(payload.get("cost_items", []))
        if cost_build_up["approved_item_count"] == 0:
            raise MissingFinancialInput("Approve at least one complete detailed cost item before calculating project results.")
        direct_costs = cost_build_up["direct_costs"]
        overheads = cost_build_up["indirect_costs"]
        recoverable_gst = cost_build_up["recoverable_tax"]
    elif costing_mode == "legacy":
        direct_costs = sum(
            (money(_required(costs, key, f"costs.{key}"), f"costs.{key}") for key in DIRECT_COST_KEYS),
            Decimal("0.00"),
        )
        overheads = money(_required(costs, "indirect_overheads", "costs.indirect_overheads"), "costs.indirect_overheads")
        recoverable_gst = (
            money(costs["recoverable_gst"], "costs.recoverable_gst")
            if "recoverable_gst" in costs and costs["recoverable_gst"] is not None
            else None
        )
    else:
        raise ValueError("costing_mode must be 'legacy' or 'detailed'.")
    pbg_pct = _percentage(assumptions, "pbg_percent", "assumptions.pbg_percent")
    bg_rate_pct = _percentage(assumptions, "bg_annual_charge_percent", "assumptions.bg_annual_charge_percent")
    contingency_pct = _percentage(assumptions, "contingency_percent", "assumptions.contingency_percent")
    bg_months_value = _required(assumptions, "bg_months", "assumptions.bg_months")
    bg_months = Decimal(str(bg_months_value))
    if not bg_months.is_finite() or bg_months < 0:
        raise ValueError("assumptions.bg_months must be a finite, non-negative number.")

    contract_value_raw = project.get("contract_value")
    if contract_value_raw in (None, ""):
        if pbg_pct:
            raise MissingFinancialInput("Enter project.contract_value when PBG exposure is applicable.")
        contract_value = Decimal("0.00")
    else:
        contract_value = money(contract_value_raw, "project.contract_value")

    if not monthly:
        raise MissingFinancialInput("At least one monthly cash-flow row is required.")

    pbg_amount = (contract_value * pbg_pct / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)
    bg_charges = (
        pbg_amount * bg_rate_pct / Decimal("100") * bg_months / Decimal("12")
    ).quantize(CENT, rounding=ROUND_HALF_UP)
    contingency = (direct_costs * contingency_pct / Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP)

    total_direct_cost = direct_costs
    total_project_cost = total_direct_cost + overheads + bg_charges + contingency
    cash_flows: list[dict[str, Any]] = []
    cumulative = Decimal("0.00")
    peak_funding = Decimal("0.00")
    peak_period: str | None = None
    initial_funding: Decimal | None = None
    has_preoperational_period = False
    operational_started = False
    operating_month = 0
    payback_period: str | None = None
    payback_month: Decimal | None = None
    customer_collections = Decimal("0.00")
    scheduled_cash_outflows = Decimal("0.00")

    for row_index, row in enumerate(monthly, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"monthly_cashflow row {row_index} must be an object.")
        period_value = row.get("month", row.get("period"))
        if period_value is None or str(period_value).strip() == "":
            raise MissingFinancialInput(f"Missing financial input: monthly_cashflow[{row_index}].month")
        period = str(period_value).strip()
        phase_value = row.get("phase", OPERATIONAL)
        phase = str(phase_value or OPERATIONAL).strip().lower()
        if phase not in (PRE_OPERATIONAL, OPERATIONAL):
            raise ValueError(
                f"monthly_cashflow[{row_index}].phase must be 'Pre-operational' or 'Operational'."
            )
        if phase == PRE_OPERATIONAL:
            if operational_started:
                raise ValueError("Pre-operational periods must appear before operational periods.")
            has_preoperational_period = True
        else:
            operational_started = True
            operating_month += 1

        # Current and legacy keys are supported; missing amounts are never silently made zero.
        collections = _cashflow_amount(
            row, "customer_collections", "revenue", f"monthly_cashflow[{row_index}].customer_collections"
        )
        outflows = _cashflow_amount(
            row, "project_cash_outflows", "expenditure", f"monthly_cashflow[{row_index}].project_cash_outflows"
        )
        monthly_net = collections - outflows
        customer_collections += collections
        scheduled_cash_outflows += outflows
        cumulative += monthly_net

        if phase == PRE_OPERATIONAL:
            deficit = max(Decimal("0.00"), -cumulative)
            if initial_funding is None or deficit > initial_funding:
                initial_funding = deficit

        current_deficit = max(Decimal("0.00"), -cumulative)
        if current_deficit > peak_funding:
            peak_funding = current_deficit
            peak_period = period

        if phase == OPERATIONAL and payback_period is None and cumulative >= 0:
            payback_period = period
            payback_month = Decimal(operating_month)

        cash_flows.append({
            "period": period,
            "phase": "Pre-operational" if phase == PRE_OPERATIONAL else "Operational",
            "customer_collections": collections,
            "project_cash_outflows": outflows,
            "monthly_net_cash_flow": monthly_net,
            "cumulative_cash_flow": cumulative,
        })

    recognized_revenue_value = project.get("recognized_revenue")
    if costing_mode == "detailed" and recognized_revenue_value in (None, ""):
        raise MissingFinancialInput("Enter forecast recognized contract revenue separately from customer collections.")
    recognized_revenue = (
        money(recognized_revenue_value, "project.recognized_revenue")
        if recognized_revenue_value not in (None, "")
        else customer_collections
    )
    revenue_basis = "Explicit recognized contract revenue" if recognized_revenue_value not in (None, "") else "Legacy fallback: customer collections"
    gross_contribution = recognized_revenue - total_direct_cost
    net_contribution = recognized_revenue - total_project_cost
    gross_margin_pct = (
        (gross_contribution * Decimal("100") / recognized_revenue).quantize(PERCENT, rounding=ROUND_HALF_UP)
        if recognized_revenue else None
    )
    net_margin_pct = (
        (net_contribution * Decimal("100") / recognized_revenue).quantize(PERCENT, rounding=ROUND_HALF_UP)
        if recognized_revenue else None
    )
    reconciliation_difference = scheduled_cash_outflows - total_project_cost
    cashflow_reconciliation = {
        "categorized_project_cost": total_project_cost,
        "scheduled_cash_outflows": scheduled_cash_outflows,
        "difference": reconciliation_difference,
        "matches": reconciliation_difference == 0,
    }

    if has_preoperational_period and initial_funding == 0 and scheduled_cash_outflows == 0:
        # A zero balance is not a recovery event when the project never required funding.
        payback_period = None
        payback_month = None
        payback_status = "Not applicable — no initial investment."
    elif not has_preoperational_period and scheduled_cash_outflows == 0:
        # Legacy schedules do not establish whether pre-operational funding was omitted.
        payback_period = None
        payback_month = None
        payback_status = "Not modeled — pre-operational cash flow is missing."
    elif payback_period is None:
        payback_status = "Not achieved within the modeled period."
    else:
        payback_status = payback_period

    return {
        "revenue": recognized_revenue,
        "recognized_revenue": recognized_revenue,
        "revenue_basis": revenue_basis,
        "customer_collections": customer_collections,
        "direct_costs": total_direct_cost,  # retained for existing callers
        "total_direct_project_cost": total_direct_cost,
        "total_project_cost": total_project_cost,
        "recoverable_gst": recoverable_gst,
        "cost_build_up": cost_build_up,
        "gross_contribution": gross_contribution,
        "gross_margin_percent": gross_margin_pct,
        "net_contribution": net_contribution,
        "net_margin_percent": net_margin_pct,
        "pbg_amount": pbg_amount,
        "bank_guarantee_charges": bg_charges,
        "contingency": contingency,
        "cashflow_reconciliation": cashflow_reconciliation,
        "initial_funding_requirement": initial_funding if has_preoperational_period else None,
        "monthly_cash_flows": cash_flows,
        "peak_working_capital": peak_funding,
        "peak_working_capital_period": peak_period,
        "payback_period": payback_period,
        "payback_month": payback_month,
        "payback_status": payback_status,
    }

