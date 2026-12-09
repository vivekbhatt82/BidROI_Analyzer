# BidROI Analyzer

A Streamlit dashboard for manually modeling telecom and ICT tender economics. Projects, uploaded RFP PDFs, page-level PDF extraction results and (when requested) AI-extracted RFP information are stored in local SQLite. AI results are read-only and do not populate or affect the financial model.

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
streamlit run app.py
```

## Run automated tests

```powershell
python -m pytest -q
```

## Public read-only demonstration

The demonstration mode contains only a generated, fictional RFP and an illustrative project. It bypasses project database initialization, never invokes Gemini, hides user uploads and disables project save controls. It is intended for public exploration, not production multi-user storage.

PowerShell:

```powershell
$env:BIDROI_DEMO_MODE = "1"
streamlit run app.py
```

To return to normal local mode, run `$env:BIDROI_DEMO_MODE = "0"` (or open a new PowerShell session). Normal mode uses the local SQLite database and requires `GEMINI_API_KEY` only when the user explicitly requests AI extraction.

Do not deploy the workspace's local SQLite database or its RFP records. The current repository has no user authentication or per-user project isolation. Streamlit Community Cloud does not guarantee persistence for files written to its local filesystem; use a managed database and private object storage with authentication and tenant isolation for production persistence. [Streamlit's data connection guidance](https://docs.streamlit.io/develop/concepts/connections/connecting-to-data) describes the local-file persistence limitation.

The local environment was inspected with Python 3.10.6. Select and test a Python runtime explicitly for deployment, and keep credentials in the host's secret manager (for example Streamlit secrets or environment variables), never in the repository. The repository `.gitignore` excludes local databases, virtual environments, `.idea`, and Streamlit secrets.

## PDF text, table and OCR extraction

PyMuPDF extracts text and tables page by page. Pages with little extractable text and at least one embedded image are marked as scanned/image-based. OCR is attempted on those pages through PyMuPDF's Tesseract integration.

OCR requires the **Tesseract OCR executable** and the relevant language data to be installed separately and available on `PATH`. English OCR uses the `eng` language pack. If Tesseract is absent, page text and table extraction still run, and scanned pages are reported with an OCR-unavailable status rather than failing the upload.

- **Windows:** install Tesseract OCR and ensure `tesseract.exe` is available on `PATH`; restart the terminal/application after changing `PATH`.
- **macOS:** install Tesseract with Homebrew (`brew install tesseract`).
- **Debian/Ubuntu:** install `tesseract-ocr` and, for English, `tesseract-ocr-eng` with apt.

Uploaded PDF bytes remain stored with the project. Extracted page text, page numbers, table rows, scanned-page flags, and OCR status are persisted separately in the SQLite project record. Password-protected PDFs are identified but must be unlocked before their text can be extracted.

## Phase 4B AI-based RFP information extraction

The optional AI extraction module consumes complete page-level text from Phase 4A, divides it into bounded page-aware chunks with overlap, requests strict JSON-schema output, verifies cited source pages and supporting text, and consolidates evidence deterministically. Distinct supported values are marked as conflicts. Missing fields use `Not found in RFP`. AI output is stored separately from PDF extraction and finance inputs.

The configured provider is Google's Gemini Developer API using the official `google-genai` 2.x SDK and JSON-schema response format. The 2.x SDK is required for the current Interactions API schema. The default model is `gemini-3.8-flash`; set `GEMINI_MODEL` to another compatible Flash model when needed. Set `GEMINI_API_KEY` in the environment before starting Streamlit. Never add API credentials to source files. Requests use the Gemini Developer API directly, not Vertex AI, and are stateless; extraction results remain stored in the existing local project record.

Install the added Python SDK dependency with `python -m pip install -r requirements.txt`. AI requests start only after clicking **Extract RFP information with AI**, so upload and local PDF extraction do not use Gemini quota. Text is sent in chunks of up to approximately 18,000 characters, with overlap for text split within a long page. One model request is made per chunk; no second consolidation call is made. The default model currently has a Gemini API free tier; quotas and rate limits apply. The application does not enable billing, grounding, paid fallback, or a second provider. Check the model's availability and quota in AI Studio. The API key must have access to the selected model.

PowerShell setup from the project directory:

```powershell
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:GEMINI_API_KEY = "your-api-key"
$env:GEMINI_MODEL = "gemini-3.8-flash"  # optional
streamlit run app.py
```

Invalid keys, quota/rate limits, malformed responses and network errors are shown as safe user-facing messages; raw provider error details and API keys are not displayed. Free-tier limits are account/project dependent, and Google may use free-tier submissions to improve its products. Do not use a free-tier key for confidential tender material unless your organization's data policy permits it.

Extraction is evidence-oriented but still requires human review. Structured output and local evidence checks reduce unsupported results but cannot guarantee that every relevant clause is found or interpreted correctly. Phase 4C stores review decisions and evidence separately from the original AI extraction. Phase 4D financial transfer is not implemented.

## Phase 5B RFP-driven cost suggestions

After confirming RFP scope in the human review section, select **Suggest cost items from confirmed RFP scope**. Suggestions are generated from confirmed hardware, software, BOQ, implementation, manpower, training, mobilization, testing, warranty, support and O&M obligations. Quantities, units, periods and classifications are copied only when present in evidence-backed extraction details. Missing quantities remain blank and require bidder input; conflicting quantities or unsupported recurring periods are marked for manual clarification.

RFP-derived facts are retained in the immutable **Original RFP facts** column with source page, clause, evidence and confidence. Bidder edits are appended to **Bidder edit history**; changing an approved line sets it back to **Modified by Bidder** pending re-approval. Enter rates and vendor references manually. No market-price library or generated price is used. Only rows marked **Approved** are included by the existing deterministic Decimal calculator. The existing calculator supports fixed, quantity-rate, manpower-monthly, monthly/annual recurring, percentage, escalation and tax treatments; unsupported frequency formulas require clarification before approval.

## Phase 8 visual interface

The dashboard uses stacked cost-line and cash-flow period editors so phone users do not have to operate a many-column grid. Sidebar anchor links jump to the main workflow sections. The financial dashboard visualizes only calculated results and approved detailed cost lines. Incomplete analyses and legacy cost classification gaps show explanatory empty states. A JSON financial summary can be downloaded from an active saved project.

## Financial model and input treatment

- Forecast revenue is the sum of month-wise customer collections.
- Gross contribution is forecast revenue less CAPEX, mobilisation, manpower, O&M and other direct costs. Gross margin is gross contribution divided by forecast revenue.
- Total project cost adds indirect overheads, contingency on direct costs and bank guarantee commission to direct project costs. Net contribution is forecast revenue less total project cost; net margin uses forecast revenue as its denominator.
- PBG face value is reported as exposure and is not charged to project cost. BG commission is calculated separately from the guarantee amount.
- Recoverable GST can be entered as an informational amount. It is excluded from project costs and margins. GST recovery timing is not modeled.
- Monthly cash-flow rows are the timing source for initial funding, monthly net cash flow, cumulative cash flow, peak working capital and payback. Enter initial CAPEX, mobilisation and pre-operational payments in a row marked **Pre-operational**. Existing saved schedules without a pre-operational row show initial funding as not modeled until one is added.
- Cost build-up amounts drive profitability; cash-flow outflows drive cash timing. The two schedules are not added together, so entering the same project cost in both views does not double-count it in any one result.
- Cash movements are netted by modeled period. The app does not assume intra-period recovery or calculate payback fractions.
- Missing required cost, assumption, or cash-flow values raise a validation message rather than being silently replaced with zero.

## Modules

- `app.py` — Streamlit dashboard, manual input workflow and financial result presentation.
- `bidroi/database.py` — SQLite schema and project persistence.
- `bidroi/pdf_utils.py` — upload validation.
- `bidroi/pdf_processing.py` — page-aware PDF text/table extraction, scanned-page detection and optional OCR.
- `bidroi/ai_extraction.py` — chunked, structured, evidence-checked AI extraction, separate from finance calculations.
- `bidroi/obligations.py` — Phase 4C evidence review and generation of unpriced cost suggestions from confirmed obligations.
- `bidroi/cost_intelligence.py` — cost suggestion merging and append-only bidder change history helpers.
- `bidroi/ui_theme.py` — shared product styles, sidebar anchors, and brand hero.
- `bidroi/ui_editors.py` — compact single-item cost and cash-flow editors.
- `bidroi/ui_charts.py` — Altair visualizations from deterministic finance results.
- `bidroi/demo_data.py` / `bidroi/demo_app.py` — synthetic demo fixtures and isolated read-only rendering.
- `bidroi/finance.py` — deterministic `Decimal` calculations, independent from UI/storage.
- `tests/` — automated tests for finance, PDF handling/storage and Gemini extraction behavior (API calls mocked).

