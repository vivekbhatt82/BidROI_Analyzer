"""Human review and provenance for AI-extracted RFP obligations.

This module does not interpret RFP text or calculate financial results. It keeps
reviewed values separate from the original AI extraction and finance payload.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from typing import Any
import uuid
import json
from decimal import Decimal, InvalidOperation

from .ai_extraction import FIELD_GROUPS, NOT_FOUND


REVIEW_STATUSES = (
    "Pending review",
    "Confirmed",
    "Corrected",
    "Not found",
    "Not applicable",
    "Ambiguous",
    "Conflict",
    "Excluded",
    "Manual review required",
)
CONFIRMED_STATUSES = frozenset({"Confirmed", "Corrected"})
FINANCIAL_EXTRACTION_FIELDS = frozenset({
    "customer_and_tender.estimated_contract_value",
    "customer_and_tender.emd_amount",
})
REVIEW_SCHEMA_VERSION = 1


def rfp_fingerprint(content: bytes | None, filename: str | None = None, extraction: dict[str, Any] | None = None) -> str:
    """Return a stable identity for an RFP; use extraction only if original bytes are unavailable."""
    if content is not None:
        material = b"pdf-bytes\0" + content
    elif extraction is not None:
        material = b"page-extraction\0" + json.dumps(
            extraction, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
    else:
        material = b"filename\0" + (filename or "unknown.pdf").encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _extraction_fingerprint(extraction: dict[str, Any]) -> str:
    encoded = json.dumps(extraction, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _initial_status(ai_item: dict[str, Any]) -> str:
    if ai_item.get("conflict"):
        return "Conflict"
    if ai_item.get("value", NOT_FOUND) == NOT_FOUND:
        return "Not found"
    return "Pending review"


def build_review_document(
    extraction: dict[str, Any],
    rfp_sha256: str,
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build review items from extraction while preserving prior human decisions."""
    prior_items = {
        item.get("extraction_field"): item
        for item in (existing or {}).get("items", [])
        if isinstance(item, dict) and item.get("extraction_field")
    }
    old_id_by_field = {field: item.get("obligation_id") for field, item in prior_items.items()}
    items: list[dict[str, Any]] = []
    extracted_fields = extraction.get("fields", {})
    for category, field_labels in FIELD_GROUPS.items():
        category_fields = extracted_fields.get(category, {})
        for field_ref, label in field_labels.items():
            ai_item = category_fields.get(field_ref) or {"value": NOT_FOUND}
            extraction_field = f"{category}.{field_ref}"
            previous = prior_items.get(extraction_field)
            obligation_id = old_id_by_field.get(extraction_field) or str(
                uuid.uuid5(uuid.NAMESPACE_URL, f"bidroi:{rfp_sha256}:{extraction_field}")
            )
            if previous and previous.get("status") != "Pending review":
                # Keep the original reviewed snapshot and value. The newest model output is
                # recorded separately so a rerun cannot silently replace a reviewer decision.
                item = deepcopy(previous)
                latest = deepcopy(ai_item)
                if latest != item.get("latest_ai_snapshot"):
                    item.setdefault("later_ai_observations", []).append({
                        "at": _now(),
                        "extraction_sha256": _extraction_fingerprint(extraction),
                        "snapshot": latest,
                    })
                item["latest_ai_snapshot"] = latest
                item["latest_extraction_sha256"] = _extraction_fingerprint(extraction)
                known_alternatives = {
                    (option.get("value"), option.get("source_page"), option.get("evidence"))
                    for option in item.get("alternatives", [])
                }
                for option in latest.get("alternatives", []):
                    identity = (option.get("value"), option.get("source_page"), option.get("evidence"))
                    if identity not in known_alternatives:
                        item.setdefault("alternatives", []).append(deepcopy(option))
                        known_alternatives.add(identity)
                item["obligation_id"] = obligation_id
                items.append(item)
                continue

            status = _initial_status(ai_item)
            review_value = ai_item.get("value", NOT_FOUND)
            item = {
                "obligation_id": obligation_id,
                "extraction_field": extraction_field,
                "category": category,
                "obligation_type": field_ref,
                "label": label,
                "ai_snapshot": deepcopy(ai_item),
                "latest_ai_snapshot": deepcopy(ai_item),
                "latest_extraction_sha256": _extraction_fingerprint(extraction),
                "review_value": review_value if status != "Conflict" else "",
                "confirmed_value": None,
                "amount": None,
                "percentage": None,
                "unit": None,
                "currency": None,
                "applicability": "not_found" if status == "Not found" else "unknown",
                "status": status,
                "source_page": ai_item.get("source_page"),
                "source_pages": list(ai_item.get("source_pages", [])),
                "clause": ai_item.get("clause", "") or "",
                "evidence": ai_item.get("evidence", "") or "",
                "confidence": ai_item.get("confidence", "low"),
                "reviewer_source_page": None,
                "reviewer_clause": None,
                "reviewer_evidence": None,
                "alternatives": deepcopy(ai_item.get("alternatives", [])),
                "review_history": [],
                "reviewed_at": None,
                "confirmed_at": None,
            }
            if previous:
                # Pending items can be refreshed by a rerun; preserve any unsaved typed data.
                for key in ("review_value", "amount", "percentage", "unit", "currency", "review_history"):
                    if previous.get(key) not in (None, "", []):
                        item[key] = deepcopy(previous[key])
            items.append(item)

    return {
        "schema_version": REVIEW_SCHEMA_VERSION,
        "rfp_sha256": rfp_sha256,
        "extraction_sha256": _extraction_fingerprint(extraction),
        "extraction_status": extraction.get("status", "unknown"),
        "items": items,
    }


def review_item(
    item: dict[str, Any],
    *,
    status: str,
    review_value: str,
    amount: str | None = None,
    percentage: str | None = None,
    unit: str | None = None,
    currency: str | None = None,
    reviewer_source_page: str | None = None,
    reviewer_clause: str | None = None,
    reviewer_evidence: str | None = None,
) -> dict[str, Any]:
    """Apply one explicit reviewer action and retain a minimal audit history."""
    if status not in REVIEW_STATUSES:
        raise ValueError(f"Unsupported review status: {status}")
    updated = deepcopy(item)
    raw_value = str(review_value or "").strip()
    ai_value = updated.get("ai_snapshot", {}).get("value", NOT_FOUND)
    alternatives = updated.get("alternatives", [])
    alternative_values = {str(option.get("value", "")).strip() for option in alternatives}

    if status == "Not found":
        raw_value = NOT_FOUND
    elif status == "Not applicable":
        raw_value = ""
    elif status in CONFIRMED_STATUSES and not raw_value:
        raise ValueError("Enter a reviewed value before confirming this obligation.")
    elif status == "Confirmed" and raw_value != ai_value and raw_value not in alternative_values:
        # A manually supplied or edited value is a correction, not an unchanged confirmation.
        status = "Corrected"

    old_state = {
        "status": updated.get("status"),
        "review_value": updated.get("review_value"),
        "amount": updated.get("amount"),
        "percentage": updated.get("percentage"),
        "unit": updated.get("unit"),
        "currency": updated.get("currency"),
        "reviewer_source_page": updated.get("reviewer_source_page"),
        "reviewer_clause": updated.get("reviewer_clause"),
        "reviewer_evidence": updated.get("reviewer_evidence"),
    }
    new_state = {
        "status": status,
        "review_value": raw_value,
        "amount": _optional(amount),
        "percentage": _optional(percentage),
        "unit": _optional(unit),
        "currency": _optional(currency),
        "reviewer_source_page": _optional(reviewer_source_page),
        "reviewer_clause": _optional(reviewer_clause),
        "reviewer_evidence": _optional(reviewer_evidence),
    }
    changes = {
        key: {"from": old_state[key], "to": value}
        for key, value in new_state.items()
        if old_state[key] != value
    }
    updated.update(new_state)
    updated["status"] = status
    updated["applicability"] = _applicability(status)
    updated["confirmed_value"] = raw_value if status in CONFIRMED_STATUSES else None
    updated["reviewed_at"] = _now()
    updated["confirmed_at"] = _now() if status in CONFIRMED_STATUSES else None
    if changes:
        updated.setdefault("review_history", []).append({"at": updated["reviewed_at"], "changes": changes})
    return updated


def _optional(value: str | None) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _applicability(status: str) -> str:
    if status == "Not found":
        return "not_found"
    if status == "Not applicable":
        return "not_applicable"
    if status == "Excluded":
        return "excluded"
    if status == "Pending review":
        return "unknown"
    if status in {"Ambiguous", "Conflict", "Manual review required"}:
        return "requires_review"
    return "applicable"


def confirmed_obligations_for_financial_assessment(review: dict[str, Any]) -> list[dict[str, Any]]:
    """Return reviewed inputs for a future adapter; never calculates or edits finance data."""
    return [
        deepcopy(item)
        for item in review.get("items", [])
        if item.get("status") in CONFIRMED_STATUSES
        and item.get("applicability") == "applicable"
        and item.get("confirmed_value") is not None
        and (
            item.get("category") == "commercial_and_financial"
            or item.get("extraction_field") in FINANCIAL_EXTRACTION_FIELDS
        )
    ]


def suggest_cost_items(review: dict[str, Any]) -> list[dict[str, Any]]:
    """Create unpriced, unapproved line items from explicitly confirmed RFP scope."""
    field_defaults = {
        "execution_and_technical.hardware_equipment_requirements": (
            "Hardware and equipment", "Unclassified", "quantity_rate", "one_time", "Unclassified",
        ),
        "execution_and_technical.software_licensing_requirements": (
            "Software and licences", "Unclassified", "quantity_rate", "one_time", "Unclassified",
        ),
        "project_information.implementation_period": (
            "Implementation and installation", "Unclassified", "quantity_rate", "one_time", "Unclassified",
        ),
        "execution_and_technical.manpower_requirements": (
            "Manpower and professional services", "Unclassified", "manpower_monthly", "monthly", "Unclassified",
        ),
        "execution_and_technical.testing_commissioning": (
            "Testing and commissioning", "Unclassified", "quantity_rate", "one_time", "Unclassified",
        ),
        "project_information.om_period": (
            "Operations and maintenance", "Unclassified", "recurring", "monthly", "Unclassified",
        ),
        "execution_and_technical.support_maintenance_requirements": (
            "Operations and maintenance", "Unclassified", "recurring", "monthly", "Unclassified",
        ),
        "execution_and_technical.warranty_defect_liability": (
            "Warranty and AMC", "Unclassified", "recurring", "annual", "Unclassified",
        ),
        "execution_and_technical.training_requirements": (
            "Training and knowledge transfer", "Unclassified", "quantity_rate", "one_time", "Unclassified",
        ),
        "execution_and_technical.mobilization_requirements": (
            "Mobilization", "Unclassified", "fixed", "one_time", "Unclassified",
        ),
        "execution_and_technical.bill_of_quantities": (
            "Other project-specific expenses", "Unclassified", "quantity_rate", "one_time", "Unclassified",
        ),
    }
    scope_cues = (
        (("install", "implementation", "deployment", "rollout", "commission"), "Implementation and installation", "Unclassified", "fixed", "one_time", "Unclassified"),
        (("civil", "trenching", "duct", "foundation", "building works"), "Civil and infrastructure works", "Unclassified", "quantity_rate", "one_time", "Unclassified"),
        (("logistic", "transport", "freight", "delivery"), "Logistics and transportation", "Unclassified", "quantity_rate", "one_time", "Unclassified"),
    )
    suggestions: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    unspecified = {"", "not specified in rfp", "not found in rfp", "not applicable"}

    def add(item: dict[str, Any], category: str, classification: str, method: str, frequency: str, group: str, *, source: dict[str, Any] | None = None, description: str | None = None, conflict: bool = False) -> None:
        source = source or item
        source_key = f"{source.get('source_page')}:{source.get('clause')}:{source.get('value', item.get('confirmed_value'))}"
        identity = (item["obligation_id"] + source_key, category)
        if identity in seen:
            return
        seen.add(identity)
        value = str(source.get("value", item.get("confirmed_value")) or "").strip()
        details = source.get("cost_details") or {}
        unspecified = {"", "not specified in rfp", "not found in rfp", "not applicable"}
        def clean(key: str) -> str | None:
            value = str(details.get(key) or "").strip()
            return None if value.casefold() in unspecified else value
        quantity = None
        raw_quantity = clean("quantity")
        if raw_quantity:
            try:
                quantity = Decimal(raw_quantity.replace(",", "")).quantize(Decimal("0.001"))
                if quantity < 0:
                    quantity = None
            except (InvalidOperation, ValueError):
                quantity = None
        explicit_class = clean("cost_class")
        explicit_class = explicit_class.upper() if explicit_class else None
        if explicit_class not in {"CAPEX", "OPEX"}:
            explicit_class = "Unclassified"
        explicit_group = clean("cost_group")
        explicit_group = explicit_group.lower() if explicit_group else None
        if explicit_group not in {"direct", "indirect"}:
            explicit_group = "Unclassified"
        explicit_frequency = clean("frequency")
        if explicit_frequency and explicit_frequency.casefold() in {"one-time", "one time", "one off", "once"}:
            explicit_frequency = "one_time"
        if not explicit_frequency:
            explicit_frequency = "Not specified in RFP"
        explicit_nature = (clean("cost_nature") or "").casefold().replace("-", "_").replace(" ", "_")
        if explicit_nature in {"recurring", "monthly_recurring", "annual_recurring"}:
            method = "recurring"
        elif explicit_nature in {"one_time", "one_off", "fixed_one_time"}:
            method = "quantity_rate" if quantity is not None else "fixed"
        elif item.get("extraction_field") == "execution_and_technical.manpower_requirements" and explicit_frequency == "monthly":
            method = "manpower_monthly"
        elif method == "recurring" and explicit_frequency == "one_time":
            method = "quantity_rate" if quantity is not None else "fixed"
        explicit_duration = None
        raw_duration = clean("duration")
        if raw_duration:
            try:
                explicit_duration = int(Decimal(raw_duration.replace(",", "")))
            except (InvalidOperation, ValueError):
                explicit_duration = None
        row_description = (description or f"{item.get('label', item.get('obligation_type', 'Confirmed RFP scope'))}: {value}")[:500]
        snapshot = {
            "description": row_description, "source_value": value, "quantity": raw_quantity,
            "unit": clean("unit"), "frequency": explicit_frequency,
            "duration": raw_duration, "duration_unit": clean("duration_unit"), "start_period": clean("start_period"),
            "end_period": clean("end_period"), "cost_class": explicit_class,
            "cost_group": explicit_group, "cost_nature": clean("cost_nature"),
            "source_page": source.get("source_page"), "clause": source.get("clause") or "",
            "evidence": source.get("evidence") or "", "confidence": source.get("confidence") or item.get("confidence", "low"),
            "scope_reference": item.get("extraction_field", ""),
        }
        status = "Manual Clarification Required" if conflict or explicit_frequency not in {"Not specified in RFP", "one_time", "monthly", "annual"} else (
            "Bidder Estimate Required" if quantity is None or not clean("unit") else "Rate Pending"
        )
        suggestions.append({
            "item_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"bidroi-cost:{item['obligation_id']}:{category}:{source_key}")),
            "category": category,
            "description": row_description,
            "scope_reference": item.get("extraction_field", ""),
            "source_page": source.get("source_page") or item.get("reviewer_source_page") or item.get("source_page"),
            "clause": source.get("clause") or item.get("reviewer_clause") or item.get("clause") or "",
            "source_evidence": source.get("evidence") or item.get("reviewer_evidence") or item.get("evidence") or "",
            "extraction_confidence": source.get("confidence") or item.get("confidence", "low"),
            "calculation_method": method,
            "quantity": None if conflict or quantity is None else float(quantity),
            "unit": clean("unit"),
            "unit_rate": None,
            "frequency": explicit_frequency,
            "duration": explicit_duration,
            "duration_unit": clean("duration_unit"),
            "start_period": clean("start_period"),
            "end_period": clean("end_period"),
            "escalation_percent_per_year": None,
            "cost_class": explicit_class,
            "cost_group": explicit_group,
            "tax_treatment": "none",
            "tax_rate_percent": None,
            "percentage": None,
            "percentage_base_amount": None,
            "percentage_basis_description": None,
            "rate_source": "User assumption",
            "vendor_reference": None,
            "assumption_note": "RFP scope suggestion. No price was supplied; complete bidder estimate and classification before approval.",
            "review_status": status,
            "rfp_snapshot_json": json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
            "bidder_change_log_json": "[]",
        })

    ordered_review_items = sorted(
        review.get("items", []),
        key=lambda value: 0 if value.get("extraction_field") == "execution_and_technical.bill_of_quantities" else 1,
    )
    for item in ordered_review_items:
        if (
            item.get("status") not in CONFIRMED_STATUSES
            or item.get("applicability") != "applicable"
            or item.get("confirmed_value") is None
        ):
            continue
        field_ref = item.get("extraction_field", "")
        defaults = field_defaults.get(field_ref)
        if defaults:
            snapshot = item.get("ai_snapshot", {})
            source_items = snapshot.get("alternatives") or []
            if not source_items and snapshot.get("value") and snapshot.get("value") != NOT_FOUND:
                source_items = [{**snapshot, "value": snapshot.get("value"), "cost_details": snapshot.get("cost_details", {})}]
            if item.get("status") in CONFIRMED_STATUSES and item.get("confirmed_value") != snapshot.get("value"):
                source_items = [{"value": item.get("confirmed_value"), "source_page": item.get("reviewer_source_page") or item.get("source_page"), "clause": item.get("reviewer_clause") or item.get("clause"), "evidence": item.get("reviewer_evidence") or item.get("evidence"), "confidence": item.get("confidence"), "cost_details": {}}]

            def line_key(value: str, details: dict[str, Any]) -> str:
                normalized = " ".join(value.casefold().split())
                for removable in (details.get("quantity"), details.get("unit")):
                    if removable and str(removable).casefold() not in unspecified:
                        normalized = normalized.replace(str(removable).casefold(), " ")
                return " ".join(normalized.split())

            quantities_by_line: dict[str, set[str]] = {}
            for candidate in source_items:
                details = candidate.get("cost_details") or {}
                key = line_key(str(candidate.get("value", "")), details)
                quantities_by_line.setdefault(key, set()).add(str(details.get("quantity") or "").strip())
            for candidate in source_items:
                details = candidate.get("cost_details") or {}
                key = line_key(str(candidate.get("value", "")), details)
                quantities = {v for v in quantities_by_line.get(key, set()) if v.casefold() not in unspecified}
                add(item, *defaults, source=candidate, description=str(candidate.get("value", "RFP scope")), conflict=len(quantities) > 1)
        if field_ref in {
            "execution_and_technical.scope_of_work",
            "execution_and_technical.major_deliverables",
        }:
            text = str(item.get("confirmed_value", "")).casefold()
            for keywords, category, classification, method, frequency, group in scope_cues:
                if any(keyword in text for keyword in keywords):
                    add(item, category, classification, method, frequency, group)
    return suggestions
