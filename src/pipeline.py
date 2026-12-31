"""End-to-end InboxPilot AI triage and draft-generation pipeline."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from typing import Any

from src.classifier import classify_email
from src.privacy import (
    PrivacyScanResult,
    contains_raw_aadhaar,
    redact_sensitive_data,
    safe_error_message,
)
from src.response_generator import generate_response_draft
from src.risk import assess_risk
from src.ticket_matcher import DataValidationError, build_ticket_index, match_ticket

CSV_FIELDNAMES = [
    "email_id",
    "received",
    "subject",
    "category",
    "classification_confidence",
    "classification_confidence_score",
    "classification_rationale",
    "ticket_id",
    "extracted_ticket_ids",
    "candidate_ticket_ids",
    "ticket_match_status",
    "ticket_product",
    "ticket_status",
    "ticket_visit_date",
    "ticket_slot",
    "urgency",
    "operational_risk",
    "risk_level",
    "risk_rationale",
    "duplicate_thread",
    "is_duplicate_thread",
    "sensitive_data_detected",
    "sensitive_data_types",
    "human_approval_required",
    "auto_send_allowed",
    "recommended_action",
    "escalation_reasons",
    "response_draft",
    "source_body_redacted",
]


class OutputWriteError(OSError):
    """Raised when output reports cannot be written safely."""


def load_dataset(input_path: str | Path) -> dict[str, Any]:
    """Load and validate the top-level InboxPilot JSON dataset."""
    path = Path(input_path)
    if not path.exists():
        raise FileNotFoundError(f"Input dataset not found: {path}")

    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise OSError(f"Unable to read input dataset '{path}': {safe_error_message(str(exc))}") from exc

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise DataValidationError(
            safe_error_message(f"Malformed JSON in '{path}': {exc.msg} at line {exc.lineno}")
        ) from exc

    if not isinstance(data, dict):
        raise DataValidationError("Dataset root must be a JSON object.")

    inbox = data.get("inbox")
    if not isinstance(inbox, list):
        raise DataValidationError("Dataset must contain an 'inbox' list.")

    tickets_export = data.get("open_tickets_export")
    if not isinstance(tickets_export, dict):
        raise DataValidationError("Dataset must contain an 'open_tickets_export' object.")

    if "tickets" not in tickets_export or not isinstance(tickets_export["tickets"], list):
        raise DataValidationError(
            "Dataset 'open_tickets_export' must contain a 'tickets' list."
        )

    return data


def _validate_emails(inbox: list[Any]) -> list[dict[str, Any]]:
    """Validate every email record in the inbox without silently skipping malformed entries."""
    validated: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, item in enumerate(inbox):
        if not isinstance(item, dict):
            raise DataValidationError(
                f"Invalid email record at index {idx}: expected object, got {type(item).__name__}."
            )

        email_id = item.get("id")
        if not isinstance(email_id, str) or not email_id.strip():
            raise DataValidationError(
                f"Invalid email record at index {idx}: missing or invalid 'id' field."
            )
        email_id = email_id.strip()
        if email_id in seen_ids:
            raise DataValidationError(f"Duplicate email id detected in input: '{email_id}'.")
        seen_ids.add(email_id)

        received = item.get("received")
        if not isinstance(received, str) or not received.strip():
            raise DataValidationError(
                f"Invalid email record '{email_id}': missing or invalid 'received' timestamp."
            )

        subject = item.get("subject")
        if not isinstance(subject, str):
            raise DataValidationError(
                f"Invalid email record '{email_id}': missing or invalid 'subject' field."
            )

        body = item.get("body")
        if not isinstance(body, str):
            raise DataValidationError(
                f"Invalid email record '{email_id}': missing or invalid 'body' field."
            )

        validated.append(
            {
                "id": email_id,
                "received": received.strip(),
                "subject": subject,
                "body": body,
            }
        )

    return validated


def process_inbox(dataset: dict[str, Any]) -> list[dict[str, Any]]:
    """Process every email in the dataset and return structured, redacted triage results."""
    if not isinstance(dataset, dict):
        raise DataValidationError("Dataset must be a dictionary.")

    inbox = dataset.get("inbox")
    if not isinstance(inbox, list):
        raise DataValidationError("Dataset must contain an 'inbox' list.")

    tickets_export = dataset.get("open_tickets_export")
    if not isinstance(tickets_export, dict) or "tickets" not in tickets_export:
        raise DataValidationError("Dataset must contain 'open_tickets_export.tickets'.")

    emails = _validate_emails(inbox)
    ticket_index = build_ticket_index(tickets_export["tickets"])

    # Pass 1: Privacy scan/redaction, ticket matching, and intent classification.
    pre_results: list[dict[str, Any]] = []
    ticket_groups: dict[str, list[str]] = {}

    for email in emails:
        subject = email["subject"]
        body = email["body"]
        redacted_subject, subject_scan = redact_sensitive_data(subject)
        redacted_body, body_scan = redact_sensitive_data(body)

        combined_sensitive = subject_scan.sensitive_data_detected or body_scan.sensitive_data_detected
        combined_types = list(
            dict.fromkeys(subject_scan.sensitive_data_types + body_scan.sensitive_data_types)
        )

        # Use redacted text for downstream matching/classification so raw Aadhaar never propagates.
        safe_combined = f"{redacted_subject} {redacted_body}"
        ticket_match = match_ticket(safe_combined, ticket_index)
        classification = classify_email(
            redacted_subject,
            redacted_body,
            has_ticket_ref=bool(ticket_match.extracted_ticket_ids),
        )

        # Only group duplicates on exact matched/exact-format ticket IDs (never generic wording).
        if ticket_match.match_status == "matched" and ticket_match.ticket_id:
            ticket_groups.setdefault(ticket_match.ticket_id, []).append(email["id"])

        pre_results.append(
            {
                "email": email,
                "redacted_subject": redacted_subject,
                "redacted_body": redacted_body,
                "privacy_detected": combined_sensitive,
                "privacy_types": combined_types,
                "ticket_match": ticket_match,
                "classification": classification,
            }
        )

    # Pass 2: Duplicate-thread assignment, risk/escalation assessment, and grounded response drafting.
    final_results: list[dict[str, Any]] = []
    for item in pre_results:
        email = item["email"]
        ticket_match: TicketMatchResult = item["ticket_match"]
        classification = item["classification"]

        duplicate_thread: list[str] = []
        if ticket_match.match_status == "matched" and ticket_match.ticket_id:
            group = ticket_groups.get(ticket_match.ticket_id, [])
            if len(group) > 1:
                duplicate_thread = list(group)

        privacy_scan = PrivacyScanResult(
            sensitive_data_detected=item["privacy_detected"],
            sensitive_data_types=item["privacy_types"],
            match_count=1 if item["privacy_detected"] else 0,
        )

        risk = assess_risk(
            subject=item["redacted_subject"],
            body=item["redacted_body"],
            classification=classification,
            ticket_match=ticket_match,
            privacy=privacy_scan,
            duplicate_thread=duplicate_thread,
        )

        response_draft = generate_response_draft(
            subject=item["redacted_subject"],
            body=item["redacted_body"],
            classification=classification,
            ticket_match=ticket_match,
            privacy=privacy_scan,
            risk=risk,
        )

        matched_ticket = ticket_match.matched_ticket
        record = {
            "email_id": email["id"],
            "received": email["received"],
            "subject": item["redacted_subject"],
            "category": classification.category,
            "classification_confidence": classification.classification_confidence,
            "classification_confidence_score": classification.classification_confidence_score,
            "classification_rationale": classification.classification_rationale,
            "ticket_id": ticket_match.ticket_id,
            "extracted_ticket_ids": ticket_match.extracted_ticket_ids,
            "candidate_ticket_ids": ticket_match.candidate_ticket_ids,
            "ticket_match_status": ticket_match.match_status,
            "ticket_product": matched_ticket.get("product") if matched_ticket else None,
            "ticket_status": matched_ticket.get("status") if matched_ticket else None,
            "ticket_visit_date": matched_ticket.get("visit_date") if matched_ticket else None,
            "ticket_slot": matched_ticket.get("slot") if matched_ticket else None,
            "urgency": risk.urgency,
            "operational_risk": risk.operational_risk,
            "risk_level": risk.operational_risk,
            "risk_rationale": risk.risk_rationale,
            "duplicate_thread": duplicate_thread,
            "is_duplicate_thread": bool(duplicate_thread),
            "sensitive_data_detected": privacy_scan.sensitive_data_detected,
            "sensitive_data_types": privacy_scan.sensitive_data_types,
            "human_approval_required": risk.human_approval_required,
            "auto_send_allowed": risk.auto_send_allowed,
            "recommended_action": risk.recommended_action,
            "escalation_reasons": risk.escalation_reasons,
            "response_draft": response_draft,
            "source_body_redacted": item["redacted_body"],
        }

        # Defense-in-depth check: verify zero raw Aadhaar numbers remain in serialized output.
        serialized_check = json.dumps(record, ensure_ascii=False)
        if contains_raw_aadhaar(serialized_check):
            raise RuntimeError(
                f"Privacy guard failed for email '{email['id']}': unmasked Aadhaar detected in output."
            )

        final_results.append(record)

    return final_results


def write_reports(
    results: list[dict[str, Any]],
    output_dir: str | Path,
) -> tuple[Path, Path]:
    """Write validated results to JSON and CSV files with explicit error handling."""
    out_path = Path(output_dir)
    try:
        out_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OutputWriteError(
            f"Cannot create output directory '{out_path}': {safe_error_message(str(exc))}"
        ) from exc

    if not os.access(out_path, os.W_OK):
        raise OutputWriteError(f"Output directory is not writable: '{out_path}'")

    json_path = out_path / "inboxpilot-results.json"
    csv_path = out_path / "inboxpilot-report.csv"

    for target in (json_path, csv_path):
        if target.exists() and not os.access(target, os.W_OK):
            raise OutputWriteError(
                f"Target report file is protected/read-only and cannot be overwritten: '{target}'"
            )

    try:
        json_payload = json.dumps(results, indent=2, ensure_ascii=False) + "\n"
        json_path.write_text(json_payload, encoding="utf-8")
    except OSError as exc:
        raise OutputWriteError(
            f"Failed to write JSON report '{json_path}': {safe_error_message(str(exc))}"
        ) from exc

    try:
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDNAMES)
            writer.writeheader()
            for record in results:
                row = dict(record)
                for list_col in (
                    "extracted_ticket_ids",
                    "candidate_ticket_ids",
                    "duplicate_thread",
                    "sensitive_data_types",
                    "escalation_reasons",
                ):
                    row[list_col] = json.dumps(row[list_col], ensure_ascii=False)
                writer.writerow(row)
    except OSError as exc:
        raise OutputWriteError(
            f"Failed to write CSV report '{csv_path}': {safe_error_message(str(exc))}"
        ) from exc

    return json_path, csv_path


def run_pipeline(
    input_path: str | Path,
    output_dir: str | Path,
) -> tuple[list[dict[str, Any]], Path, Path]:
    """Load dataset, process all emails, and write JSON and CSV reports."""
    dataset = load_dataset(input_path)
    results = process_inbox(dataset)
    json_path, csv_path = write_reports(results, output_dir)
    return results, json_path, csv_path
