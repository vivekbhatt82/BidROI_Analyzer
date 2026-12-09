import os
import subprocess
import sys

from bidroi.demo_data import demo_pdf_bytes, demo_payload
from bidroi.finance import calculate_summary
from bidroi.pdf_processing import extract_pdf


def test_demo_project_is_synthetic_and_reconciles():
    payload = demo_payload()
    summary = calculate_summary(payload)
    assert "Demonstration" in payload["project"]["name"]
    assert summary["cashflow_reconciliation"]["matches"] is True
    assert summary["gross_contribution"] > 0
    assert summary["payback_status"] == "Month 5"
    assert all(item["review_status"] == "Approved" for item in payload["cost_items"])
    assert all("not a market quote" in (item.get("assumption_note") or "") or "Fictional" in (item.get("vendor_reference") or "") for item in payload["cost_items"])


def test_demo_rfp_is_generated_synthetic_pdf():
    extraction = extract_pdf("Illustrative_Fictional_RFP.pdf", demo_pdf_bytes(), enable_ocr=False)
    assert extraction.status == "extracted"
    assert extraction.page_count == 2
    assert all("fictional" in page.text.casefold() or "synthetic" in page.text.casefold() for page in extraction.pages)


def test_demo_app_isolated_from_database_upload_and_gemini(tmp_path):
    db_path = tmp_path / "must-not-be-created.sqlite3"
    env = os.environ.copy()
    env["BIDROI_DEMO_MODE"] = "1"
    env["BIDROI_DB_PATH"] = str(db_path)
    script = """
from streamlit.testing.v1 import AppTest
app = AppTest.from_file('app.py').run(timeout=60)
print('exceptions=', len(app.exception))
print('uploads=', len(app.get('file_uploader')))
print('save_labels=', [button.label for button in app.button if 'Save project' in button.label])
print('demo_metrics=', [metric.label for metric in app.metric][:4])
"""
    process = subprocess.run(
        [sys.executable, "-c", script], cwd=os.getcwd(), env=env,
        text=True, capture_output=True, timeout=90,
    )
    assert process.returncode == 0, process.stderr
    assert "exceptions= 0" in process.stdout
    assert "uploads= 0" in process.stdout
    assert "save_labels= []" in process.stdout
    assert "ILLUSTRATIVE" in process.stdout.upper()
    assert not db_path.exists()


def test_app_card_editors_persist_cost_audit_and_cash_period(tmp_path):
    db_path = tmp_path / "editor-smoke.sqlite3"
    env = os.environ.copy()
    env["BIDROI_DEMO_MODE"] = "0"
    env["BIDROI_DB_PATH"] = str(db_path)
    script = """
from bidroi.database import save_project, get_project
from bidroi.demo_data import demo_payload
from streamlit.testing.v1 import AppTest
pid = save_project('Card editor smoke', demo_payload())
app = AppTest.from_file('app.py').run(timeout=60)
next(item for item in app.selectbox if item.label == 'Workspace').select(pid).run(timeout=60)
next(item for item in app.text_input if item.label == 'Description').set_value('Edited illustrative router line')
next(item for item in app.button if item.label == 'Apply cost line changes').click().run(timeout=60)
next(item for item in app.text_input if item.label == 'Period label').set_value('Pre-operations edited')
next(item for item in app.button if item.label == 'Apply period changes').click().run(timeout=60)
next(item for item in app.button if item.label == 'Save project & update analysis').click().run(timeout=60)
saved = get_project(pid)['payload']
print('exceptions=', len(app.exception))
print('cost_description=', saved['cost_items'][0]['description'])
print('cost_status=', saved['cost_items'][0]['review_status'])
print('audit_entries=', len(__import__('json').loads(saved['cost_items'][0]['bidder_change_log_json'])))
print('period=', saved['monthly_cashflow'][0]['month'])
"""
    process = subprocess.run(
        [sys.executable, "-c", script], cwd=os.getcwd(), env=env,
        text=True, capture_output=True, timeout=90,
    )
    assert process.returncode == 0, process.stderr
    assert "exceptions= 0" in process.stdout
    assert "cost_description= Edited illustrative router line" in process.stdout
    assert "cost_status= Modified by Bidder" in process.stdout
    assert "audit_entries= 1" in process.stdout
    assert "period= Pre-operations edited" in process.stdout
