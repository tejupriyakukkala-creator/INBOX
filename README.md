# InboxPilot AI

Human-in-the-Loop Customer Support Triage and Grounded Draft-Generation Pipeline.

## Project Overview

InboxPilot AI is a modular Python application built for customer support operations triage. Given an incoming support inbox export and a field-service ticket snapshot (`data/client-inbox.json`), it validates all records, masks sensitive personal identifiers (Aadhaar-like 12-digit numbers), classifies customer intent (supporting English and simple Hindi-English), matches ticket IDs across varied formatting, detects duplicate follow-up threads, scores urgency and operational risk separately from classifier confidence, and generates strictly grounded response drafts for human review.

**Automatic email sending is intentionally disabled.** No SMTP client or outbound email integration exists in this codebase.

## Problem Statement

High-volume customer support inboxes (~1,800 emails/week for a 3-person team in the client brief) mix routine status checks with high-risk messages: appliance safety hazards, legal threats, technician misconduct and unauthorized cash-demand allegations, refund/cancellation requests, duplicate follow-up threads, and emails containing sensitive personal information (such as Aadhaar numbers). Sending an entire raw inbox directly to an external model or enabling unreviewed auto-replies introduces severe privacy, safety, hallucination, and financial risks.

## Proposed Solution

InboxPilot AI implements a deterministic, inspectable **human-in-the-loop (HITL)** triage layer:

1. **Privacy-first redaction** detects and masks Aadhaar-like 12-digit numbers before classification, matching, reporting, logging, or error serialization.
2. **Intent classification** categorizes every email into one of 9 explicit categories across English and Hindi-English (Hinglish) text, outputting a distinct `classification_confidence` score and rationale.
3. **Strict ticket matching** normalizes ticket formats (`SR-40112`, `SR 40112`, `sr 40133`) and flags exact matches, missing IDs, unknown IDs, and ambiguous/incomplete IDs (`SR-4011`) without inventing unavailable ticket fields.
4. **Duplicate thread detection** groups repeated emails referencing the same matched ticket (`m01`/`m07`/`m15` on `SR-40112`; `m12`/`m22` on `SR-40099`) without falsely grouping unrelated emails with similar generic subjects.
5. **Explainable risk & escalation** separates `operational_risk` and `urgency` from classifier confidence, requiring explicit human approval for safety, legal, misconduct/cash-demand, PII, refund, cancellation, financial routing, repeated threads, and ambiguous/unknown tickets.
6. **Grounded response drafting** generates polite customer-facing drafts using only verified fields from the supplied export, explicitly noting where human verification is required.

## Architecture

```text
inboxpilot-ai/
├── main.py                     # CLI & Vercel WSGI entrypoint (`app`, `application`, `--serve`)
├── src/
│   ├── __init__.py
│   ├── privacy.py              # Aadhaar detection, redaction, safe log/error filtering
│   ├── ticket_matcher.py       # Ticket extraction, validation, exact/ambiguous/missing matching
│   ├── classifier.py           # 9-category English & Hinglish intent classifier + confidence
│   ├── risk.py                 # Operational risk, urgency, and HITL escalation rules
│   ├── response_generator.py   # Strictly grounded response draft generation + PII guard
│   ├── pipeline.py             # Input validation, duplicate grouping, JSON/CSV report writers
│   └── web.py                  # Standard-library WSGI HITL review dashboard & read-only API
├── tests/
│   ├── test_inboxpilot.py      # End-to-end acceptance tests across all 24 emails & edge cases
│   ├── test_modules.py         # Unit tests for privacy, extraction, categories, confidence vs risk
│   └── test_web.py             # WSGI dashboard, API, and privacy tests
├── data/
│   └── client-inbox.json       # Sample dataset (24 emails, 13 service tickets)
├── output/
│   ├── inboxpilot-results.json # Structured JSON report (24 records)
│   └── inboxpilot-report.csv   # Tabular CSV report (24 records)
├── requirements.txt
├── README.md
├── client_note.md
└── FINAL_AUDIT.md
```

## Technology Stack

- **Language:** Python 3.10+ (verified on Python 3.14.3)
- **Runtime Dependencies:** Python standard library (`argparse`, `csv`, `dataclasses`, `json`, `os`, `pathlib`, `re`, `sys`, `typing`)
- **Testing:** `pytest` (verified on `pytest 8.4.2`)

## Installation Instructions

1. Ensure Python 3.10 or newer is installed.
2. (Recommended) Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # macOS / Linux:
   source .venv/bin/activate
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Execution Instructions

Run the pipeline with default paths (`data/client-inbox.json` -> `output/`):

```bash
python main.py
```

Or specify a custom input file and/or output directory (via CLI flags or environment variables `INBOXPILOT_INPUT_PATH` and `INBOXPILOT_OUTPUT_DIR`):

```bash
python main.py --input data/client-inbox.json --output-dir output
```

On success, the command writes:
- `output/inboxpilot-results.json`
- `output/inboxpilot-report.csv`

### Local Web Review Dashboard / Vercel WSGI Entrypoint

`main.py` also exports a standard-library PEP 3333 WSGI `app` (and `application`) for Vercel's Python runtime (`GET /`, `GET /api/results`, `GET /api/health`, `POST /api/triage`). To preview the read-only HITL review dashboard locally:

```bash
python main.py --serve --port 8000
```

## Testing Instructions

Run the full automated test suite:

```bash
python -m pytest -q
```

## Input and Output Descriptions

### Input (`data/client-inbox.json`)
- `inbox`: List of 24 incoming email objects (`id`, `received`, `subject`, `body`).
- `open_tickets_export.tickets`: List of 13 service ticket records (`ticket`, `product`, `status`, `visit_date`, `slot`).

Malformed JSON, missing required fields, duplicate email IDs, or invalid ticket records raise explicit `DataValidationError` errors rather than being silently skipped. Empty ticket arrays (`"tickets": []`) are handled gracefully (`not_found` / `not_provided`).

### Output (`output/inboxpilot-results.json` and `output/inboxpilot-report.csv`)
Both reports contain one record per email (24 records total) with a consistent schema including:
- `email_id`, `received`, `subject`, `source_body_redacted`
- `category`, `classification_confidence`, `classification_confidence_score`, `classification_rationale`
- `ticket_id`, `extracted_ticket_ids`, `candidate_ticket_ids`, `ticket_match_status`, `ticket_product`, `ticket_status`, `ticket_visit_date`, `ticket_slot`
- `urgency`, `operational_risk`, `risk_level`, `risk_rationale`
- `duplicate_thread`, `is_duplicate_thread`
- `sensitive_data_detected`, `sensitive_data_types`
- `human_approval_required`, `auto_send_allowed` (always `false`), `recommended_action`, `escalation_reasons`
- `response_draft`

## Classification Logic

Supported categories:
1. `service_status`
2. `refund`
3. `complaint`
4. `safety_issue`
5. `cancellation`
6. `installation_enquiry`
7. `warranty`
8. `non_support_business_enquiry`
9. `other`

Rules combine English and Hindi-English (Hinglish) patterns (e.g., `"technician kab aayega"`, `"kab hoga please batao"`, `"kal se wait kar rahe hain"`). `classification_confidence` measures intent certainty independently of `operational_risk` (for example, a routine status enquiry has `high` classification confidence and `low` operational risk, whereas a safety hazard has `high` classification confidence and `critical` operational risk).

## Privacy Protection

- `src/privacy.py` detects Aadhaar-like 12-digit numbers (spaced, hyphenated, or contiguous) while avoiding false positives on `+91` phone numbers (`+91 90000 11223`).
- Detected numbers are replaced with `[REDACTED_AADHAAR]` before classification, matching, report writing, and error/log formatting.
- `src/pipeline.py` runs an output-level guard (`contains_raw_aadhaar`) to verify no unmasked Aadhaar numbers exist in serialized results.
- `m08`'s Aadhaar number is detected, masked as `[REDACTED_AADHAAR]` in `source_body_redacted`, excluded from `response_draft`, and flagged for `privacy_review_required`.

## Human-Review Workflow

Every email generates a draft only (`auto_send_allowed: false`). Explicit `human_approval_required: true` escalation is enforced for:
- Appliance safety hazards (`urgent_safety_escalation`)
- Legal/consumer-forum threats (`priority_human_escalation`)
- Technician misconduct and extra cash demand allegations (`priority_human_escalation`)
- Repeated unresolved complaints / 3+ follow-up threads (`priority_human_escalation`)
- Sensitive personal information / Aadhaar detection (`privacy_review_required`)
- Refunds and cancellations (`human_approval_required`)
- Overdue supplier invoices (`financial_routing_human_review`)
- Repeated follow-up threads (`review_repeated_thread`)
- Ambiguous or unknown ticket references (`clarification_required`)

## Limitations

- Uses deterministic rules and grounded templates rather than a deployed LLM; novel phrasing or languages outside supported English/Hinglish patterns may fall back to `other` or lower confidence.
- Relies on a static service-ticket export snapshot; it has no live CRM/OMS access for refund status, order management, live technician GPS location, or booking creation.
- Privacy masking currently targets Aadhaar-like 12-digit identifiers; other PII (e.g., customer phone numbers in `m03`) is retained so support agents can call customers back, though external LLM integration would require broader PII minimization.

## Future Improvements

- Integrate live OMS/refund and field-service APIs so agents see real-time dispatch and refund status inside the review queue.
- Add configurable PII redaction policies (phone, email, address) and an audited human-approval UI queue before any external LLM summarization is introduced.
- Expand multilingual Hinglish/regional vocabulary coverage and log agent edit rates to measure draft acceptance.
