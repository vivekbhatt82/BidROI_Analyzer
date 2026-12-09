"""Bidder edit history helpers for RFP-derived cost suggestions."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from typing import Any


_AUDIT_FIELDS = {
    "category", "description", "quantity", "unit", "unit_rate", "percentage",
    "percentage_base_amount", "percentage_basis_description", "frequency", "duration",
    "duration_unit", "start_period", "end_period", "escalation_percent_per_year", "cost_class", "cost_group",
    "tax_treatment", "tax_rate_percent", "rate_source", "vendor_reference", "assumption_note",
}


def record_bidder_changes(
    previous_items: list[dict[str, Any]], current_items: list[dict[str, Any]], *,
    changed_at: str | None = None,
) -> list[dict[str, Any]]:
    """Preserve RFP snapshots and append bidder edits; edited approvals need re-approval."""
    previous_by_id = {str(row.get("item_id")): row for row in previous_items if row.get("item_id")}
    result: list[dict[str, Any]] = []
    timestamp = changed_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    for raw in current_items:
        row = deepcopy(raw)
        old = previous_by_id.get(str(row.get("item_id")))
        if old and old.get("rfp_snapshot_json"):
            # The RFP-derived snapshot is immutable, even if table state supplies another value.
            row["rfp_snapshot_json"] = old["rfp_snapshot_json"]
            try:
                history = json.loads(old.get("bidder_change_log_json") or "[]")
            except (TypeError, json.JSONDecodeError):
                history = []
            if not isinstance(history, list):
                history = []
            changes = {
                field: {"from": old.get(field), "to": row.get(field)}
                for field in _AUDIT_FIELDS
                if old.get(field) != row.get(field)
            }
            if changes:
                history.append({"changed_at": timestamp, "changes": changes})
                if row.get("review_status") == "Approved" or old.get("review_status") == "Approved":
                    row["review_status"] = "Modified by Bidder"
            row["bidder_change_log_json"] = json.dumps(history, ensure_ascii=False, sort_keys=True)
        else:
            row.setdefault("rfp_snapshot_json", "")
            row.setdefault("bidder_change_log_json", "[]")
        result.append(row)
    return result


def merge_cost_suggestions(
    existing_items: list[dict[str, Any]], suggestions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Append unseen suggestions by stable ID without replacing bidder-reviewed rows."""
    result = deepcopy(existing_items)
    known = {str(row.get("item_id")) for row in existing_items if row.get("item_id")}
    for suggestion in suggestions:
        item_id = str(suggestion.get("item_id") or "")
        if item_id and item_id not in known:
            result.append(deepcopy(suggestion))
            known.add(item_id)
    return result
