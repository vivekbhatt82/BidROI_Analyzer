# BidROI Analyzer — Project Plan and Architecture

## 1. Project brief

BidROI Analyzer helps telecom and ICT infrastructure bid teams turn an RFP into a reviewed commercial model. Users upload an RFP PDF, inspect extracted commercial and contractual terms, correct them, and evaluate contribution, bank guarantee exposure, working capital, and payback before deciding whether and how to bid.

The application is decision support. It must show the source and status of material inputs, expose its calculation assumptions, and leave the bid decision with the user.

## 2. Environment inspected

- The workspace contains only `.git` metadata; it has no application files, README, dependency manifest, or existing project guidance.
- The repository has no commits yet (`master` is unborn).
- There is no existing stack or architecture to preserve. The proposal below is a greenfield baseline, not a description of implemented code.

## 3. Product boundaries and principles

1. **AI may assist extraction; it must not calculate financial outputs.** Extraction can suggest structured values and supporting evidence. All money, percentage, date, duration, and exposure calculations run through versioned deterministic Python functions.
2. **Users verify before analysis.** Keep extracted, user-edited, and confirmed values distinguishable. Show evidence (page and excerpt, and ideally a document highlight) for extracted fields. Require explicit confirmation for key assumptions before presenting a decision-ready result.
3. **Reproducibility.** Persist the input snapshot, formula version, assumptions, and result snapshot used for each analysis. The same normalized inputs and formula version must produce the same outputs.
4. **Explainability.** Show calculation breakdowns and units, not only headline metrics. Surface missing inputs and warnings rather than silently substituting zero.
5. **Security and privacy.** RFPs may contain confidential commercial and personal information. Restrict access by organization/project, encrypt transport and stored files, log access and edits, and define retention/deletion behavior before production.

## 4. Proposed MVP scope

### In scope

- User authentication and basic organization/workspace membership.
- Create a tender/bid workspace and upload a PDF RFP.
- Extract text from text-based PDFs; provide an OCR path for scanned pages.
- Propose structured commercial/contractual fields with page-level evidence and confidence/status.
- Let a user review, edit, confirm, or mark a field unknown/not applicable.
- Calculate gross and net contribution, PBG exposure, working capital, and project payback from confirmed inputs.
- Present assumptions, warnings, line-item breakdowns, and an analysis history.
- Export a concise analysis report (PDF or spreadsheet can be chosen after the data model stabilizes).

### Defer until validated

- Multi-currency conversion and tax/jurisdiction-specific rules beyond explicitly configured inputs.
- Automated integrations with ERP, CRM, banking, e-tender portals, or bid submission systems.
- Portfolio forecasting, advanced scenario optimization, and organization-wide benchmarking.
- Autonomous bid/no-bid recommendations. The product can present threshold comparisons, but the decision remains a user action.

## 5. Proposed architecture

Use a **modular monolith** for the first release: one API/application deployment, one relational database, and a separate worker process for document jobs. This keeps deployment and transaction boundaries simple while isolating the heavier, retryable PDF/OCR/extraction workflow. Keep module interfaces clean enough to split a worker or service later if actual scale requires it.

```text
Browser UI (React + TypeScript)
        │ HTTPS / JSON API
FastAPI application ───────── PostgreSQL
        │                           └─ users, bids, inputs, audit, analysis snapshots
        ├── object storage (original PDFs and generated exports)
        └── job queue (Redis) → document worker
                                 ├─ PDF text extraction
                                 ├─ OCR for scanned pages
                                 └─ optional LLM extraction adapter → candidate fields + evidence

Confirmed input snapshot → deterministic Python calculation package → persisted result snapshot
```

### Backend modules

- **Identity/access:** user, organization, membership, authorization checks.
- **Bids:** tender workspace metadata and lifecycle.
- **Documents:** upload metadata, storage keys, processing state, page text, retention/deletion.
- **Extraction:** schema, OCR/text adapters, candidate values, evidence, confidence, retries. Treat model output as untrusted input and validate it against a strict schema.
- **Review:** field-level provenance/status, user edits, confirmation, and audit history.
- **Financial model:** pure deterministic functions and formula/version metadata. No network, model, database, or current-time dependency inside calculation functions.
- **Analysis:** validated input snapshot, calculation orchestration, results, warnings, and immutable run history.
- **Reporting:** render a report from a saved analysis snapshot; never recalculate differently during export.

### Data and processing flow

1. Upload and validate the PDF; store it privately and create a document record.
2. Enqueue a processing job and extract page text; OCR pages where text extraction is insufficient.
3. Optionally ask an extraction provider to return candidate fields in a versioned schema. Store each candidate with page, supporting excerpt/location, and extraction metadata.
4. Validate candidate types and ranges; present them for review. A user can correct, confirm, or explicitly leave a value unavailable.
5. Build a normalized, confirmed input snapshot. Validate required fields and show unresolved assumptions.
6. Call pure Python calculation functions with that snapshot and an explicit formula version. Persist inputs, outputs, warnings, and version together.
7. Display and export the persisted run, including a traceable breakdown back to input fields.

## 6. Financial calculation design

Implement the financial model as ordinary Python functions that accept explicit normalized inputs and return typed outputs. Use `Decimal` for monetary and rate calculations, with a documented currency precision and rounding mode. Do not use binary floating point for money. Keep parsing, extraction, persistence, and UI concerns outside the calculation package.

Recommended first-pass concepts to define with domain stakeholders:

- **Gross contribution:** contract revenue less direct project costs, using a documented treatment for taxes, pass-throughs, and contingencies.
- **Net contribution:** gross contribution less the explicitly modeled indirect/financing/compliance costs; state clearly which cost categories are included.
- **PBG exposure:** guarantee amount, percentage/base, effective period, expiry/claim buffer, and any fee or collateral treatment. Distinguish contingent exposure from cash cost.
- **Working capital:** periodized cash inflows/outflows and payment/retention/milestone assumptions; provide peak funding requirement and timing, not just a single unexplained ratio.
- **Payback:** define whether this means recovery of project investment, peak working capital, or another measure; calculate from dated or periodized cash flows and disclose the convention.

These are domain definitions, not assumptions to hard-code silently. Before implementation, agree the formula glossary, required inputs, missing-data behavior, rounding, negative-value handling, and representative examples with finance/bid stakeholders. Each formula should have unit tests against reviewed examples and edge cases when implementation begins.

## 7. Proposed technology stack

| Area | Proposal | Reason / notes |
|---|---|---|
| Frontend | React, TypeScript, Vite | Common web stack; typed forms and review workflow |
| UI | Accessible component system (for example, shadcn/ui with Radix primitives) | Fast composable controls; validate accessibility in implementation |
| API | Python 3.12+, FastAPI, Pydantic 2 | Typed request/response schemas and a natural home for calculation code |
| Persistence | PostgreSQL; SQLAlchemy 2 and Alembic | Relational integrity, JSON support where useful, explicit schema migrations |
| Background jobs | Celery + Redis (or equivalent queue selected for deployment) | Retryable PDF/OCR tasks outside request latency |
| PDF text | PyMuPDF | Page-aware text extraction and rendering support |
| OCR | Tesseract via an adapter for local/self-hosted deployments; allow a managed OCR adapter later | Keeps vendor choice replaceable; benchmark on real tender scans |
| File storage | Private S3-compatible object storage | Separates large confidential files from relational records |
| Financial arithmetic | Python `Decimal`, standard library | Explicit precision and deterministic calculations |
| Testing/tooling | pytest, Ruff, mypy, frontend ESLint/Prettier, Playwright for key UI flows | Quality checks for schemas, calculations, and review journey |
| Deployment | Docker Compose for local development; containerized managed deployment for production | Reproducible local environment; final hosting choice depends on data residency/security needs |

Extraction LLM provider is intentionally not fixed. Select one only after comparing data handling, retention, regional processing, structured-output reliability, and cost. The adapter must be optional and replaceable; the system should support a text/OCR-only workflow with manual entry.

## 8. Proposed repository structure

```text
Bid_ROI_Analyzer/
├── PROJECT_PLAN.md
├── README.md
├── .env.example
├── compose.yaml
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── migrations/
│   ├── src/bidroi/
│   │   ├── main.py
│   │   ├── api/                 # routers, dependencies, API schemas
│   │   ├── identity/
│   │   ├── bids/
│   │   ├── documents/           # storage, PDF text, OCR adapters
│   │   ├── extraction/          # provider interface and schema validation
│   │   ├── review/              # field provenance and edits
│   │   ├── finance/             # pure formulas, typed inputs/outputs, versions
│   │   ├── analysis/            # snapshots and orchestration
│   │   ├── reporting/
│   │   ├── db/                  # models and session setup
│   │   └── workers/             # queued document jobs
│   └── tests/
│       ├── finance/
│       ├── extraction/
│       └── api/
├── frontend/
│   ├── package.json
│   ├── src/
│   │   ├── app/
│   │   ├── features/            # bids, document review, analysis
│   │   ├── components/
│   │   ├── api/
│   │   └── types/
│   └── e2e/
├── docs/
│   ├── domain-glossary.md
│   ├── formula-specification.md
│   ├── security-and-data-retention.md
│   └── decisions/               # architecture decision records
└── infra/                       # deployment configuration, added with hosting choice
```

## 9. Initial dependency proposal

Keep dependencies minimal and pinned through lockfiles. Backend runtime candidates: `fastapi`, `uvicorn`, `pydantic`, `sqlalchemy`, `alembic`, a PostgreSQL driver (`psycopg`), `celery`, `redis`, `pymupdf`, and an S3 client if S3-compatible storage is selected. Add an OCR engine binding only if local Tesseract is selected. Development candidates: `pytest`, `httpx`, `ruff`, and `mypy`.

Frontend runtime candidates: `react`, `react-dom`, `typescript`, `vite`, `react-router`, `@tanstack/react-query`, and a form/schema pair such as `react-hook-form` plus `zod`. Add the selected UI primitives and charting library only when the UX needs are defined. Exact versions should be selected and locked when bootstrapping, since this workspace currently has no manifests.

## 10. Delivery plan and decision gates

### Phase 0 — Domain and risk definition

- Agree the formula glossary, currency/rounding policy, required fields, and treatment of unknowns.
- Gather representative redacted RFPs (including scanned and table-heavy examples) and finance-reviewed expected results.
- Confirm user roles, organization boundaries, retention, data residency, and whether an external extraction model is acceptable.

**Exit:** signed-off input schema and formula examples; security/data handling constraints recorded.

### Phase 1 — Foundation

- Create backend/frontend skeleton, local development services, migrations, API conventions, and authentication/access model.
- Implement bid/document records and private upload flow.

**Exit:** a user can create a workspace and securely upload/view document processing status.

### Phase 2 — Extraction and review

- Implement PDF text/OCR pipeline, candidate schema, provenance, and review/edit/confirm UI.
- Evaluate extraction quality against the representative document set; expose low-confidence or unsupported fields for manual review.

**Exit:** every accepted extracted field is traceable to evidence and user confirmation state.

### Phase 3 — Deterministic financial model

- Implement pure `Decimal` functions from the approved formula specification.
- Add reviewed example and edge-case tests, input validation, formula versioning, and explainable breakdowns.

**Exit:** finance stakeholders reconcile outputs for agreed examples; repeated runs with identical inputs/version match exactly.

### Phase 4 — Analysis workflow and reporting

- Persist immutable analysis snapshots; build dashboard, warnings, scenarios if prioritized, and report export.
- Add authorization, audit, retention/deletion, monitoring, backup, and operational runbooks.

**Exit:** end-to-end acceptance on representative bids and operational/security review complete.

## 11. Key risks and mitigations

- **Ambiguous tender language or poor scans:** preserve page evidence, confidence, and a manual correction path; never treat an unverified extraction as fact.
- **Formula disagreement:** settle definitions with stakeholders and version formulas; show a visible breakdown and assumptions.
- **False precision from incomplete costs/cash flows:** represent missing values explicitly, block or qualify affected metrics, and show sensitivity where useful.
- **Confidential documents sent to an external model:** make extraction provider configurable, document data handling, minimize transmitted content, and provide a manual/local path.
- **Changing formulas after bids are evaluated:** retain immutable input/result snapshots and formula versions so historical outputs remain interpretable.

## 12. Open decisions before implementation

1. Which contribution, working-capital, PBG, and payback definitions will finance approve?
2. Which currencies, tax treatments, and payment/cash-flow periods must the MVP support?
3. Is external LLM extraction allowed for confidential RFPs, and under what retention/region terms?
4. What hosting/data residency and identity provider are required?
5. Which reports and export formats are essential for the first pilot?

No application code or dependencies have been implemented as part of this planning step.
