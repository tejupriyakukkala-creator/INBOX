# Client Delivery Note – InboxPilot AI

Hello,

Thank you for sharing the sample inbox and field-service ticket export. Below is a summary of the completed **InboxPilot AI** triage and draft-generation prototype, along with key engineering and operational recommendations before piloting with your support team.

## What Was Implemented

- **Complete 24-email triage pipeline (`main.py`, `src/`)**: Processes all 24 incoming emails against the 13 field-service ticket records and exports consistent, structured reports to `output/inboxpilot-results.json` and `output/inboxpilot-report.csv`.
- **English and Hindi-English intent classification (`src/classifier.py`)**: Categorizes every email across 9 categories (`service_status`, `refund`, `complaint`, `safety_issue`, `cancellation`, `installation_enquiry`, `warranty`, `non_support_business_enquiry`, and `other`), reporting `classification_confidence` separately from `operational_risk`.
- **Flexible ticket extraction and validation (`src/ticket_matcher.py`)**: Extracts ticket references across formats (`SR-40112`, `SR 40112`, `sr 40133`), handles exact matches, flags unknown IDs (`SR-40160`) and ambiguous/incomplete references (`SR-4011`), handles empty ticket arrays cleanly, and raises explicit validation errors on malformed records.
- **Duplicate thread detection (`src/pipeline.py`)**: Links repeated follow-ups on the same ticket (`m01`/`m07`/`m15` for `SR-40112`, and `m12`/`m22` for `SR-40099`) without merging unrelated emails that share generic subjects like `"Status"`.
- **Privacy detection and masking (`src/privacy.py`)**: Detects Aadhaar-like 12-digit numbers (such as the Aadhaar number submitted in `m08`), masks them as `[REDACTED_AADHAAR]` across reports, logs, and error messages, preserves non-sensitive context, and advises customers not to email identity numbers.
- **Explainable risk and grounded drafting (`src/risk.py`, `src/response_generator.py`)**: Flags safety hazards, legal threats, technician misconduct and unauthorized cash demands, repeated unresolved issues, refunds, cancellations, overdue B2B invoices, and PII exposures, while generating response drafts grounded strictly in verified export fields.
- **Automated verification (`tests/`)**: Includes a pytest suite verifying all 24 emails, ticket matches, privacy guarantees, escalation rules, error handling, and output schema integrity.

## Important Engineering Decisions

1. **Deterministic rules and grounded templates instead of sending raw data to an external LLM**: This prototype does **not** connect to an external LLM or run in production. Deterministic logic makes triage reproducible, auditable, and testable without exposing customer PII to third-party APIs.
2. **Separation of classification confidence and operational risk**: Knowing *what* a customer wrote with high confidence (e.g., an appliance burning smell or a refund request) is distinct from the business/safety impact (`operational_risk`) of mishandling it. Both are reported independently.
3. **Strict anti-hallucination boundaries**: Response drafts never invent technician names, live locations, refund dates, company policies, or missing visit slots. When information is outside the ticket export (e.g., refund status in `m02`/`m18`, unknown `SR-40160` in `m21`, or ambiguous `SR-4011` in `m14`), the draft explicitly defers to human verification without leaking other customers' ticket numbers.

## Why Automatic Email Sending Was Disabled

We strongly recommend **against** automatic outbound replies from day one (`auto_send_allowed: false` across all records, with no email-sending integration built):

- **Safety incidents (`m11`)**: Microwave burning-plastic smell and display failure require urgent safety triage, not automated closure.
- **Technician misconduct & extra cash demand (`m20`)**: Allegations of rude behavior and ₹500 extra cash requests require management verification and must never receive a generic "ticket closed" reply.
- **Legal threats & repeated failures (`m03`, `m01`/`m07`/`m15`)**: Consumer-forum threats and repeated missed visits require senior human intervention.
- **Financial & irreversible actions (`m02`, `m13`, `m18`, `m06`)**: Refunds, cancellations, and overdue vendor invoices cannot be verified from a field-service ticket snapshot alone.
- **Sensitive personal data (`m08`)**: Aadhaar submissions require privacy review and secure handling instructions.

## Privacy and Safety Considerations

- Sending the full raw inbox directly to an external AI model—as initially suggested—would expose customer PII (including the Aadhaar number in `m08` and phone numbers like in `m03`) and risk ungrounded promises.
- Any future LLM integration must run behind a mandatory PII redaction gateway (`sanitize_for_external_model`), strict output validation, and human approval gates.

## Known Limitations

- The service-ticket export is a static snapshot (`2026-12-11T07:00:00+05:30`); it does not provide live technician GPS status, OMS refund records, or installation booking creation.
- Rule-based Hinglish and English matching covers common support patterns, but unanticipated phrasing or regional scripts will require human review (`other` / lower confidence).
- No production deployment, web review UI, or external ticketing integration is included in this take-home deliverable.

## Recommended Client Pilot

1. **Phase 1 (Shadow / Draft-Only Pilot, 2 weeks)**: Run InboxPilot AI alongside the 3-person support team in draft-only mode. Measure intent accuracy, ticket match accuracy, escalation recall, and agent edit rate on routine `service_status` drafts.
2. **Phase 2 (Prioritized Queue Routing)**: Use the triage tags (`urgent_safety_escalation`, `priority_human_escalation`, `privacy_review_required`, `human_approval_required`) to route high-risk emails to senior agents first while agents review and send routine drafts with one-click edits.
3. **Phase 3 (Selective Integration)**: Only after connecting live OMS/field-service APIs and achieving consistently high agent acceptance should low-risk, non-PII status drafts be considered for semi-automated workflows—keeping safety, legal, misconduct, PII, refund, and cancellation emails strictly human-approved.

Regards,  
Customer Support Automation Engineering
