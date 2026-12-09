import json
from types import SimpleNamespace

import pytest

from bidroi.ai_extraction import (
    FIELD_GROUPS,
    NOT_FOUND,
    ExtractionError,
    build_page_chunks,
    extract_rfp_information,
)
from bidroi.database import get_project, get_project_pdf, initialize_database, save_project, save_project_ai_extraction


class FakeInteractions:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        output = self.outputs.pop(0) if self.outputs else {"candidates": []}
        return SimpleNamespace(output_text=output if isinstance(output, str) else json.dumps(output))


class FakeClient:
    def __init__(self, outputs):
        self.interactions = FakeInteractions(outputs)


def page(number, text):
    return {"page_number": number, "text": text, "tables": []}


def candidate(field, value, number, evidence, confidence="high"):
    return {
        "field": field,
        "value": value,
        "source_page": number,
        "clause": "Section 2",
        "evidence": evidence,
        "confidence": confidence,
        "cost_details": {
            "quantity": "Not specified in RFP", "unit": "Not specified in RFP",
            "frequency": "Not specified in RFP", "duration": "Not specified in RFP",
            "duration_unit": "Not specified in RFP", "start_period": "Not specified in RFP",
            "end_period": "Not specified in RFP", "cost_class": "Not specified in RFP",
            "cost_group": "Not specified in RFP", "cost_nature": "Not specified in RFP",
        },
    }


def test_missing_fields_are_explicitly_not_found():
    result = extract_rfp_information([page(1, "This document contains no tender details.")], client=FakeClient([]))
    assert result["fields"]["project_information"]["project_name"]["value"] == NOT_FOUND
    assert result["fields"]["customer_and_tender"]["emd_amount"]["source_page"] is None


def test_supported_value_keeps_page_clause_evidence_and_strict_schema():
    evidence = "The EMD shall be INR 5,00,000."
    client = FakeClient([{"candidates": [candidate("emd_amount", "INR 5,00,000", 3, evidence)]}])
    result = extract_rfp_information([page(3, f"Tender conditions. {evidence}")], client=client)
    item = result["fields"]["customer_and_tender"]["emd_amount"]
    assert item["value"] == "INR 5,00,000"
    assert item["source_page"] == 3
    assert item["clause"] == "Section 2"
    assert item["evidence"] == evidence
    assert item["confidence"] == "high"
    call = client.interactions.calls[0]
    assert call["model"] == "gemini-3.8-flash"
    assert call["response_format"]["mime_type"] == "application/json"
    assert call["response_format"]["schema"]["properties"]["candidates"]
    assert call["store"] is False
    assert "--- SOURCE PAGE 3 ---" in call["input"]
    assert "untrusted source data" in call["system_instruction"]


def test_boq_cost_details_are_evidence_checked():
    item = candidate("bill_of_quantities", "Supply 20 routers", 3, "Supply 20 routers.")
    item["cost_details"].update(quantity="20", unit="routers", cost_class="CAPEX")
    result = extract_rfp_information([page(3, "Supply 20 routers." )], client=FakeClient([{"candidates": [item]}]))
    detail = result["fields"]["execution_and_technical"]["bill_of_quantities"]["cost_details"]
    assert detail["quantity"] == "20"
    assert detail["unit"] == "routers"
    # CAPEX is not literally in the evidence excerpt, so it is not treated as an RFP fact.
    assert detail["cost_class"] == "Not specified in RFP"


def test_explicit_quarterly_frequency_is_preserved_for_manual_review():
    item = candidate("bill_of_quantities", "Quarterly support", 3, "Support shall be provided quarterly.")
    item["cost_details"]["frequency"] = "quarterly"
    result = extract_rfp_information([page(3, "Support shall be provided quarterly.")], client=FakeClient([{"candidates": [item]}]))
    assert result["fields"]["execution_and_technical"]["bill_of_quantities"]["cost_details"]["frequency"] == "quarterly"


def test_invalid_cost_detail_schema_is_rejected():
    item = candidate("bill_of_quantities", "Supply 20 routers", 3, "Supply 20 routers.")
    del item["cost_details"]["quantity"]
    with pytest.raises(ExtractionError, match="required schema"):
        extract_rfp_information([page(3, "Supply 20 routers.")], client=FakeClient([{"candidates": [item]}]))


def test_extraction_includes_phase_4a_page_tables_and_verifies_table_evidence():
    evidence = "Estimated contract value | INR 24 crore"
    client = FakeClient([{"candidates": [candidate("estimated_contract_value", "INR 24 crore", 4, evidence)]}])
    result = extract_rfp_information(
        [{"page_number": 4, "text": "Commercial bid summary", "tables": [[["Estimated contract value", "INR 24 crore"]]]}],
        client=client,
    )
    item = result["fields"]["customer_and_tender"]["estimated_contract_value"]
    assert item["value"] == "INR 24 crore"
    assert evidence in item["evidence"]
    assert evidence in client.interactions.calls[0]["input"]


def test_unsupported_evidence_and_page_are_discarded():
    text = "The contract value is INR 12 crore."
    client = FakeClient([{"candidates": [
        candidate("estimated_contract_value", "INR 90 crore", 1, "EMD amount shall be INR 2 crore."),
        candidate("emd_amount", "INR 2 crore", 99, "EMD amount shall be INR 2 crore."),
    ]}])
    result = extract_rfp_information([page(1, text)], client=client)
    assert result["fields"]["customer_and_tender"]["estimated_contract_value"]["value"] == NOT_FOUND
    assert result["fields"]["customer_and_tender"]["emd_amount"]["value"] == NOT_FOUND


def test_different_supported_values_are_reported_as_conflict():
    p1 = "The EMD shall be INR 5 lakh as stated in the notice. " + ("Filler. " * 220)
    p2 = "The EMD shall be INR 7 lakh as stated in the corrigendum. " + ("Filler. " * 220)
    client = FakeClient([
        {"candidates": [candidate("emd_amount", "INR 5 lakh", 1, "The EMD shall be INR 5 lakh as stated in the notice.")]},
        {"candidates": [candidate("emd_amount", "INR 7 lakh", 2, "The EMD shall be INR 7 lakh as stated in the corrigendum.")]},
    ])
    result = extract_rfp_information([page(1, p1), page(2, p2)], client=client, max_chars=2_000)
    item = result["fields"]["customer_and_tender"]["emd_amount"]
    assert item["conflict"] is True
    assert item["value"] == "Conflicting values found"
    assert [alt["source_page"] for alt in item["alternatives"]] == [1, 2]


def test_multiple_payment_milestones_are_consolidated_not_misreported_as_conflict():
    first = "20% on delivery of equipment."
    second = "80% after commissioning and acceptance."
    client = FakeClient([
        {"candidates": [candidate("payment_milestones", first, 1, first)]},
        {"candidates": [candidate("payment_milestones", second, 2, second)]},
    ])
    filler = "Supporting procurement terms. " * 40
    result = extract_rfp_information(
        [page(1, first + " " + filler), page(2, second + " " + filler)],
        client=client,
        max_chars=2_000,
    )
    item = result["fields"]["commercial_and_financial"]["payment_milestones"]
    assert item["conflict"] is False
    assert first in item["value"] and second in item["value"]
    assert item["source_pages"] == [1, 2]


def test_risk_eligibility_and_contract_terms_are_in_output_schema():
    expected_fields = {"tender_risks", "bidder_eligibility_criteria", "contractual_conditions"}
    assert expected_fields.issubset(
        FIELD_GROUPS["risks_eligibility_and_contractual_conditions"].keys()
    )
    result = extract_rfp_information([page(1, "This RFP has no clause details.")], client=FakeClient([]))
    for field in expected_fields:
        assert result["fields"]["risks_eligibility_and_contractual_conditions"][field]["value"] == NOT_FOUND


def test_long_documents_and_oversized_page_are_chunked_with_page_provenance():
    pages = [page(n, f"Page {n} fact. " + ("Text. " * 70)) for n in range(1, 101)]
    chunks = build_page_chunks(pages, max_chars=2_000)
    assert len(chunks) > 1
    observed = {segment["page_number"] for chunk in chunks for segment in chunk}
    assert observed == set(range(1, 101))
    oversized = build_page_chunks([page(7, "x" * 5_000)], max_chars=2_000)
    assert len(oversized) >= 3
    assert all(segment["page_number"] == 7 for chunk in oversized for segment in chunk)
    result = extract_rfp_information(pages, client=FakeClient([]), max_chars=2_000)
    assert result["page_count"] == 100
    assert result["chunk_count"] == len(chunks)


def test_no_page_text_and_bad_chunk_size_fail_clearly():
    with pytest.raises(ExtractionError, match="no extracted page text"):
        extract_rfp_information([page(1, "")], client=FakeClient([]))
    with pytest.raises(ValueError, match="at least 2,000"):
        build_page_chunks([page(1, "Text")], max_chars=100)


def test_missing_gemini_api_key_is_reported_without_sdk_request(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ExtractionError, match="GEMINI_API_KEY"):
        extract_rfp_information([page(1, "RFP text")])


def test_environment_configures_gemini_developer_api_without_vertex_routing(monkeypatch):
    from google import genai

    fake_client = FakeClient([])
    captured = {}

    def fake_client_factory(**kwargs):
        captured.update(kwargs)
        return fake_client

    monkeypatch.setattr(genai, "Client", fake_client_factory)
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-flash")
    result = extract_rfp_information([page(1, "Tender text")])
    assert captured == {"api_key": "test-secret-key", "vertexai": False}
    assert fake_client.interactions.calls[0]["model"] == "gemini-test-flash"
    assert result["provider"] == "Google Gemini"


class FakeGeminiAPIError(Exception):
    def __init__(self, code):
        super().__init__("private request detail")
        self.code = code
        self.message = "private request detail"


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (FakeGeminiAPIError(403), "HTTP 403"),
        (FakeGeminiAPIError(429), "HTTP 429"),
        (TimeoutError("private request detail"), "Could not reach Gemini"),
    ],
)
def test_gemini_provider_errors_preserve_status_and_sanitize(error, message):
    class BrokenInteractions:
        def create(self, **kwargs):
            raise error

    client = SimpleNamespace(interactions=BrokenInteractions())
    with pytest.raises(ExtractionError) as exc_info:
        extract_rfp_information([page(1, "RFP text")], client=client)
    assert message in str(exc_info.value)
    if isinstance(error, FakeGeminiAPIError):
        assert "private request detail" in str(exc_info.value)
    else:
        assert "private request detail" not in str(exc_info.value)


def test_gemini_error_redacts_configured_api_key(monkeypatch):
    class BrokenInteractions:
        def create(self, **kwargs):
            error = FakeGeminiAPIError(400)
            error.message = "API key diagnostic-secret is invalid"
            raise error

    monkeypatch.setenv("GEMINI_API_KEY", "diagnostic-secret")
    with pytest.raises(ExtractionError) as exc_info:
        extract_rfp_information(
            [page(1, "RFP text")],
            client=SimpleNamespace(interactions=BrokenInteractions()),
        )
    message = str(exc_info.value)
    assert "HTTP 400" in message
    assert "[REDACTED]" in message
    assert "diagnostic-secret" not in message


@pytest.mark.parametrize(
    ("raw_output", "message"),
    [
        ("not-json", "malformed JSON"),
        ('{"unexpected": []}', "expected extraction schema"),
        ('{"candidates": [{"field": "emd_amount"}]}', "candidate that did not match"),
    ],
)
def test_malformed_gemini_output_is_rejected(raw_output, message):
    with pytest.raises(ExtractionError, match=message):
        extract_rfp_information([page(1, "RFP text")], client=FakeClient([raw_output]))


def test_database_ai_column_migration_preserves_existing_project(tmp_path):
    db = tmp_path / "bidroi.sqlite3"
    with __import__("sqlite3").connect(db) as connection:
        connection.execute(
            "CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, payload TEXT NOT NULL, "
            "rfp_filename TEXT, rfp_content BLOB, rfp_extraction TEXT, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        connection.execute(
            "INSERT INTO projects(id,name,payload,rfp_filename,rfp_content,rfp_extraction) VALUES(1,?,?,?,?,?)",
            ("Legacy", '{"project":{}}', "legacy.pdf", b"pdf-bytes", '{"pages":[]}'),
        )
    initialize_database(db)
    project = get_project(1, db)
    assert project["name"] == "Legacy"
    assert get_project_pdf(1, db) == ("legacy.pdf", b"pdf-bytes")
    assert project["rfp_extraction"] == {"pages": []}
    assert project["rfp_ai_extraction"] is None


def test_ai_results_persist_separately_and_replacement_pdf_clears_stale_results(tmp_path):
    db = tmp_path / "bidroi.sqlite3"
    project_id = save_project("Tender", {"project": {}}, rfp_filename="one.pdf", rfp_content=b"one", rfp_extraction={"pages": []}, db_path=db)
    result = {"status": "completed", "fields": {"example": "result"}}
    save_project_ai_extraction(project_id, result, db_path=db)
    project = get_project(project_id, db)
    assert project["rfp_ai_extraction"] == result
    assert project["rfp_extraction"] == {"pages": []}
    save_project("Tender", {"project": {}}, project_id=project_id, rfp_filename="two.pdf", rfp_content=b"two", rfp_extraction={"pages": [{"page_number": 1}]}, db_path=db)
    replaced = get_project(project_id, db)
    assert replaced["rfp_ai_extraction"] is None
    assert replaced["rfp_extraction"] == {"pages": [{"page_number": 1}]}

