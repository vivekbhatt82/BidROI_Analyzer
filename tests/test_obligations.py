import copy

import pytest

from bidroi.ai_extraction import FIELD_GROUPS, NOT_FOUND
from bidroi.database import (
    get_project,
    get_verified_obligations,
    initialize_database,
    save_project,
    save_project_ai_extraction,
    save_verified_obligations,
)
from bidroi.obligations import (
    REVIEW_STATUSES,
    build_review_document,
    confirmed_obligations_for_financial_assessment,
    review_item,
    rfp_fingerprint,
    suggest_cost_items,
)


def extraction_with(**overrides):
    fields = {group: {field: {"value": NOT_FOUND} for field in names} for group, names in FIELD_GROUPS.items()}
    for field_ref, item in overrides.items():
        group, field = field_ref.split(".", 1)
        fields[group][field] = copy.deepcopy(item)
    return {"status": "completed", "provider": "test", "fields": fields}


def field_item(review, field_ref):
    return next(item for item in review["items"] if item["extraction_field"] == field_ref)


def test_extracted_item_keeps_evidence_and_starts_pending_with_stable_id():
    extraction = extraction_with(**{
        "customer_and_tender.emd_amount": {
            "value": "INR 5 lakh", "source_page": 4, "source_pages": [4],
            "clause": "4.2 Bid Security", "evidence": "EMD shall be INR 5 lakh.",
            "confidence": "high", "conflict": False, "alternatives": [],
        }
    })
    review = build_review_document(extraction, "a" * 64)
    item = field_item(review, "customer_and_tender.emd_amount")
    assert item["status"] == "Pending review"
    assert item["confirmed_value"] is None
    assert item["source_page"] == 4
    assert item["clause"] == "4.2 Bid Security"
    assert item["evidence"] == "EMD shall be INR 5 lakh."
    assert item["confidence"] == "high"
    assert item["obligation_id"] == field_item(build_review_document(extraction, "a" * 64), "customer_and_tender.emd_amount")["obligation_id"]


def test_missing_not_applicable_and_explicit_zero_are_distinct():
    review = build_review_document(extraction_with(), "b" * 64)
    missing = field_item(review, "commercial_and_financial.advance_payment")
    assert missing["status"] == "Not found"
    assert missing["applicability"] == "not_found"
    assert missing["confirmed_value"] is None

    not_applicable = review_item(missing, status="Not applicable", review_value="")
    assert not_applicable["status"] == "Not applicable"
    assert not_applicable["applicability"] == "not_applicable"
    assert not_applicable["confirmed_value"] is None

    zero = review_item(missing, status="Confirmed", review_value="0", amount="0", currency="INR")
    assert zero["status"] == "Corrected"
    assert zero["applicability"] == "applicable"
    assert zero["confirmed_value"] == "0"
    assert confirmed_obligations_for_financial_assessment({"items": [missing, not_applicable, zero]}) == [zero]


def test_conflicting_values_keep_alternatives_until_human_resolves_them():
    alternatives = [
        {"value": "5% of contract value", "source_page": 15, "clause": "9.1", "evidence": "PBG shall be 5%."},
        {"value": "10% of contract value", "source_page": 33, "clause": "12.4", "evidence": "PBG shall be 10%."},
    ]
    extraction = extraction_with(**{
        "commercial_and_financial.performance_bank_guarantee": {
            "value": "Conflicting values found", "source_page": None, "source_pages": [15, 33],
            "clause": "Multiple provisions", "evidence": "", "confidence": "low",
            "conflict": True, "alternatives": alternatives,
        }
    })
    review = build_review_document(extraction, "c" * 64)
    conflict = field_item(review, "commercial_and_financial.performance_bank_guarantee")
    assert conflict["status"] == "Conflict"
    assert conflict["confirmed_value"] is None
    assert conflict["alternatives"] == alternatives
    assert confirmed_obligations_for_financial_assessment(review) == []

    resolved = review_item(conflict, status="Confirmed", review_value=alternatives[1]["value"])
    assert resolved["status"] == "Confirmed"
    assert resolved["confirmed_value"] == "10% of contract value"
    assert resolved["confirmed_at"]
    assert len(resolved["alternatives"]) == 2


def test_edit_confirm_and_exclude_are_audited_and_only_confirmed_items_export():
    original = {
        "value": "5%", "source_page": 7, "source_pages": [7],
        "clause": "Section 5", "evidence": "PBG shall be 5% of contract value.",
        "confidence": "medium", "conflict": False, "alternatives": [],
    }
    review = build_review_document(extraction_with(**{"commercial_and_financial.performance_bank_guarantee": original}), "d" * 64)
    item = field_item(review, "commercial_and_financial.performance_bank_guarantee")
    corrected = review_item(
        item,status="Confirmed",review_value="10%",amount="10",percentage="10",unit="percent",
        reviewer_source_page="9",reviewer_clause="8.2",reviewer_evidence="Corrected guarantee clause states 10%.",
    )
    assert corrected["status"] == "Corrected"
    assert corrected["confirmed_value"] == "10%"
    assert corrected["review_history"][-1]["changes"]["review_value"] == {"from": "5%", "to": "10%"}
    assert corrected["reviewer_source_page"] == "9"
    assert corrected["reviewer_clause"] == "8.2"
    assert corrected["reviewer_evidence"] == "Corrected guarantee clause states 10%."
    assert "reviewer_evidence" in corrected["review_history"][-1]["changes"]
    assert corrected["confirmed_at"]

    excluded = review_item(corrected, status="Excluded", review_value="10%", amount="10", percentage="10", unit="percent")
    assert excluded["confirmed_value"] is None
    assert excluded["applicability"] == "excluded"
    assert confirmed_obligations_for_financial_assessment({"items": [excluded]}) == []
    assert set(REVIEW_STATUSES) == {
        "Pending review", "Confirmed", "Corrected", "Not found", "Not applicable",
        "Ambiguous", "Conflict", "Excluded", "Manual review required",
    }


def test_rerun_keeps_human_decision_and_records_later_ai_snapshot():
    rfp_sha = "e" * 64
    first = extraction_with(**{
        "customer_and_tender.emd_amount": {
            "value": "INR 1 lakh", "source_page": 2, "source_pages": [2],
            "clause": "Bid security", "evidence": "EMD is INR 1 lakh.",
            "confidence": "high", "conflict": False, "alternatives": [],
        }
    })
    review = build_review_document(first, rfp_sha)
    item = field_item(review, "customer_and_tender.emd_amount")
    decision = review_item(item, status="Confirmed", review_value="INR 1 lakh", currency="INR")
    review["items"] = [decision if old["obligation_id"] == decision["obligation_id"] else old for old in review["items"]]

    second = extraction_with(**{
        "customer_and_tender.emd_amount": {
            "value": "INR 2 lakh", "source_page": 3, "source_pages": [3],
            "clause": "Corrigendum", "evidence": "EMD is revised to INR 2 lakh.",
            "confidence": "high", "conflict": False, "alternatives": [],
        }
    })
    merged = build_review_document(second, rfp_sha, review)
    merged_item = field_item(merged, "customer_and_tender.emd_amount")
    assert merged_item["status"] == "Confirmed"
    assert merged_item["confirmed_value"] == "INR 1 lakh"
    assert merged_item["ai_snapshot"]["value"] == "INR 1 lakh"
    assert merged_item["latest_ai_snapshot"]["value"] == "INR 2 lakh"
    assert merged_item["later_ai_observations"][-1]["snapshot"]["value"] == "INR 2 lakh"


def test_cost_suggestions_require_confirmed_scope_and_never_add_rates():
    extraction = extraction_with(**{
        "execution_and_technical.hardware_equipment_requirements": {
            "value": "Supply of network switches", "source_page": 20, "source_pages": [20],
            "clause": "3.1", "evidence": "The bidder shall supply network switches.",
            "confidence": "high", "conflict": False, "alternatives": [],
        },
        "execution_and_technical.software_licensing_requirements": {
            "value": "Provide database licenses", "source_page": 21, "source_pages": [21],
            "clause": "3.2", "evidence": "Database licenses shall be provided.",
            "confidence": "high", "conflict": False, "alternatives": [],
        },
    })
    review = build_review_document(extraction, "f" * 64)
    hardware = field_item(review, "execution_and_technical.hardware_equipment_requirements")
    review["items"] = [
        review_item(item,status="Confirmed",review_value=item["review_value"])
        if item["obligation_id"]==hardware["obligation_id"] else item
        for item in review["items"]
    ]
    suggestions = suggest_cost_items(review)
    assert len(suggestions) == 1
    assert suggestions[0]["category"] == "Hardware and equipment"
    assert suggestions[0]["source_page"] == 20
    assert suggestions[0]["clause"] == "3.1"
    assert suggestions[0]["source_evidence"] == "The bidder shall supply network switches."
    assert suggestions[0]["quantity"] is None
    assert suggestions[0]["unit_rate"] is None
    assert suggestions[0]["review_status"] == "Bidder Estimate Required"
    assert suggestions[0]["cost_class"] == "Unclassified"
    assert suggestions[0]["rfp_snapshot_json"]


def test_older_review_gains_new_cost_fields_without_replacing_confirmed_decisions():
    extraction = extraction_with(**{
        "execution_and_technical.hardware_equipment_requirements": {
            "value": "Network switches", "source_page": 8, "source_pages": [8],
            "clause": "BOQ", "evidence": "Network switches shall be supplied.",
            "confidence": "high", "conflict": False, "alternatives": [],
        }
    })
    old_review = build_review_document(extraction, "d" * 64)
    field = "execution_and_technical.hardware_equipment_requirements"
    previous = field_item(old_review, field)
    confirmed = review_item(previous, status="Confirmed", review_value=previous["review_value"])
    old_review["items"] = [confirmed if item["obligation_id"] == confirmed["obligation_id"] else item for item in old_review["items"] if item["extraction_field"] != "execution_and_technical.bill_of_quantities"]
    upgraded = build_review_document(extraction, "d" * 64, old_review)
    assert field_item(upgraded, field)["status"] == "Confirmed"
    assert field_item(upgraded, field)["confirmed_value"] == "Network switches"
    assert field_item(upgraded, "execution_and_technical.bill_of_quantities")["status"] == "Not found"


def test_confirmed_boq_generates_explicit_quantity_and_flags_same_line_conflict():
    extraction = extraction_with(**{
        "execution_and_technical.bill_of_quantities": {
            "value": "12 routers\n15 routers", "source_page": None, "source_pages": [8, 19],
            "clause": "Multiple sections", "evidence": "", "confidence": "medium",
            "conflict": False, "alternatives": [
                {"value": "Supply 12 routers", "source_page": 8, "clause": "BOQ 1", "evidence": "Supply 12 routers", "confidence": "high", "cost_details": {"quantity": "12", "unit": "routers"}},
                {"value": "Supply 15 routers", "source_page": 19, "clause": "Corrigendum", "evidence": "Supply 15 routers", "confidence": "high", "cost_details": {"quantity": "15", "unit": "routers"}},
            ],
        }
    })
    review = build_review_document(extraction, "a" * 64)
    boq = field_item(review, "execution_and_technical.bill_of_quantities")
    review["items"] = [
        review_item(item, status="Confirmed", review_value=item["review_value"])
        if item["obligation_id"] == boq["obligation_id"] else item
        for item in review["items"]
    ]
    suggestions = suggest_cost_items(review)
    assert [item["source_page"] for item in suggestions] == [8, 19]
    assert [item["review_status"] for item in suggestions] == ["Manual Clarification Required"] * 2
    assert all(item["quantity"] is None and item["unit_rate"] is None for item in suggestions)


def test_cost_suggestion_uses_only_explicit_supported_quantity_and_unit():
    extraction = extraction_with(**{
        "execution_and_technical.bill_of_quantities": {
            "value": "Supply 20 routers", "source_page": 8, "source_pages": [8],
            "clause": "BOQ", "evidence": "Supply 20 routers.", "confidence": "high",
            "conflict": False, "alternatives": [{
                "value": "Supply 20 routers", "source_page": 8, "clause": "BOQ",
                "evidence": "Supply 20 routers.", "confidence": "high",
                "cost_details": {"quantity": "20", "unit": "routers"},
            }],
        }
    })
    review = build_review_document(extraction, "b" * 64)
    boq = field_item(review, "execution_and_technical.bill_of_quantities")
    review["items"] = [review_item(item, status="Confirmed", review_value=item["review_value"]) if item["obligation_id"] == boq["obligation_id"] else item for item in review["items"]]
    item = suggest_cost_items(review)[0]
    assert item["quantity"] == 20.0
    assert item["unit"] == "routers"
    assert item["unit_rate"] is None
    assert item["review_status"] == "Rate Pending"


def test_unsupported_recurring_period_is_retained_and_requires_clarification():
    extraction = extraction_with(**{
        "execution_and_technical.bill_of_quantities": {
            "value": "Provide support quarterly", "source_page": 5, "source_pages": [5],
            "clause": "Support", "evidence": "Support shall be provided quarterly.", "confidence": "high",
            "conflict": False, "alternatives": [{
                "value": "Provide support", "source_page": 5, "clause": "Support",
                "evidence": "Support shall be provided quarterly.", "confidence": "high",
                "cost_details": {"quantity": "Not specified in RFP", "unit": "Not specified in RFP", "frequency": "quarterly"},
            }],
        }
    })
    review = build_review_document(extraction, "c" * 64)
    boq = field_item(review, "execution_and_technical.bill_of_quantities")
    review["items"] = [review_item(item, status="Confirmed", review_value=item["review_value"]) if item["obligation_id"] == boq["obligation_id"] else item for item in review["items"]]
    item = suggest_cost_items(review)[0]
    assert item["frequency"] == "quarterly"
    assert item["review_status"] == "Manual Clarification Required"


def test_confirmed_hardware_candidate_transfers_explicit_quantity_provenance():
    extraction = extraction_with(**{
        "execution_and_technical.hardware_equipment_requirements": {
            "value": "Install 4 switches", "source_page": 12, "source_pages": [12],
            "clause": "4.2", "evidence": "Install 4 switches.", "confidence": "high",
            "conflict": False, "alternatives": [{
                "value": "Install 4 switches", "source_page": 12, "clause": "4.2",
                "evidence": "Install 4 switches.", "confidence": "high",
                "cost_details": {"quantity": "4", "unit": "switches", "frequency": "one-time"},
            }],
        }
    })
    review = build_review_document(extraction, "e" * 64)
    hardware = field_item(review, "execution_and_technical.hardware_equipment_requirements")
    review["items"] = [review_item(item, status="Confirmed", review_value=item["review_value"]) if item["obligation_id"] == hardware["obligation_id"] else item for item in review["items"]]
    suggestion = suggest_cost_items(review)[0]
    assert suggestion["category"] == "Hardware and equipment"
    assert suggestion["quantity"] == 4.0
    assert suggestion["unit"] == "switches"
    assert suggestion["frequency"] == "one_time"
    assert suggestion["source_page"] == 12
    assert suggestion["extraction_confidence"] == "high"


def test_database_migration_and_project_rfp_scoped_review_round_trip(tmp_path):
    db = tmp_path / "bidroi.db"
    project_id = save_project("Existing Fire Safety project", {"project": {"name": "Existing Fire Safety project"}}, db_path=db)
    original_ai = extraction_with(**{
        "commercial_and_financial.payment_terms": {
            "value": "Monthly in arrears", "source_page": 10, "source_pages": [10],
            "clause": "Payment", "evidence": "Payments will be monthly in arrears.",
            "confidence": "high", "conflict": False, "alternatives": [],
        }
    })
    save_project_ai_extraction(project_id, original_ai, db_path=db)
    rfp_sha = rfp_fingerprint(b"pdf-one", "one.pdf")
    review = build_review_document(original_ai, rfp_sha)
    target = field_item(review, "commercial_and_financial.payment_terms")
    confirmed = review_item(target, status="Confirmed", review_value=target["review_value"])
    review["items"] = [confirmed if item["obligation_id"] == confirmed["obligation_id"] else item for item in review["items"]]
    save_verified_obligations(project_id, rfp_sha, review, db_path=db)

    reopened = get_verified_obligations(project_id, rfp_sha, db_path=db)
    assert field_item(reopened, "commercial_and_financial.payment_terms")["status"] == "Confirmed"
    assert field_item(reopened, "commercial_and_financial.payment_terms")["confirmed_value"] == "Monthly in arrears"
    assert get_verified_obligations(project_id, rfp_fingerprint(b"other-pdf"), db_path=db) is None
    assert get_project(project_id, db)["rfp_ai_extraction"] == original_ai

    # Another project with the same PDF hash cannot see or overwrite this project's review.
    other_project = save_project("Other project", {"project": {}}, db_path=db)
    assert get_verified_obligations(other_project, rfp_sha, db_path=db) is None
    other_review = build_review_document(extraction_with(), rfp_sha)
    save_verified_obligations(other_project, rfp_sha, other_review, db_path=db)
    assert get_verified_obligations(project_id, rfp_sha, db_path=db) == reopened

    # A replacement PDF gets its own review record; the prior record remains intact.
    replacement_sha = rfp_fingerprint(b"pdf-two", "two.pdf")
    replacement_review = build_review_document(extraction_with(), replacement_sha)
    save_verified_obligations(project_id, replacement_sha, replacement_review, db_path=db)
    assert get_verified_obligations(project_id, rfp_sha, db_path=db) == reopened
    assert get_verified_obligations(project_id, replacement_sha, db_path=db) is not None
    initialize_database(db)
