"""Ticket extraction and matching against the field-service ticket export."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

from src.privacy import safe_error_message

# Matches formats like SR-40112, SR 40112, sr 40133, SR40133, and partial SR-4011.
_TICKET_ID_PATTERN = re.compile(r"\b(sr)[-\s]?(\d{3,6})\b", re.IGNORECASE)


class DataValidationError(ValueError):
    """Raised when input dataset or ticket export records are malformed."""


@dataclass(frozen=True)
class TicketMatchResult:
    """Result of extracting and matching ticket references for one email."""

    ticket_id: str | None
    extracted_ticket_ids: list[str]
    candidate_ticket_ids: list[str]
    match_status: str  # matched | not_provided | not_found | ambiguous
    matched_ticket: dict[str, Any] | None = None
    ambiguity_reason: str | None = None
    notes: list[str] = field(default_factory=list)


def normalize_ticket_id(raw_digits: str) -> str:
    """Normalize extracted digits into canonical SR-<digits> format."""
    return f"SR-{raw_digits.strip()}"


def extract_ticket_ids(text: str) -> list[str]:
    """Extract unique normalized SR ticket IDs from text in order of appearance."""
    if not isinstance(text, str) or not text:
        return []

    seen: set[str] = set()
    extracted: list[str] = []
    for _, digits in _TICKET_ID_PATTERN.findall(text):
        normalized = normalize_ticket_id(digits)
        if normalized not in seen:
            seen.add(normalized)
            extracted.append(normalized)
    return extracted


def build_ticket_index(tickets: Any) -> dict[str, list[dict[str, Any]]]:
    """Validate ticket export records and index them by normalized ticket ID."""
    if not isinstance(tickets, list):
        raise DataValidationError("Invalid ticket export: 'tickets' must be a list.")

    index: dict[str, list[dict[str, Any]]] = {}
    for idx, record in enumerate(tickets):
        if not isinstance(record, dict):
            raise DataValidationError(
                f"Invalid ticket record at index {idx}: expected object, got {type(record).__name__}."
            )

        raw_ticket = record.get("ticket")
        if not isinstance(raw_ticket, str) or not raw_ticket.strip():
            raise DataValidationError(
                f"Invalid ticket record at index {idx}: missing or invalid 'ticket' field."
            )

        extracted = extract_ticket_ids(raw_ticket)
        if len(extracted) != 1:
            raise DataValidationError(
                safe_error_message(
                    f"Invalid ticket record at index {idx}: malformed ticket identifier '{raw_ticket}'."
                )
            )
        canonical_id = extracted[0]

        product = record.get("product")
        if product is not None and not isinstance(product, str):
            raise DataValidationError(
                f"Invalid ticket record '{canonical_id}': 'product' must be a string or null."
            )

        status = record.get("status")
        if not isinstance(status, str) or not status.strip():
            raise DataValidationError(
                f"Invalid ticket record '{canonical_id}': missing or invalid 'status' field."
            )

        visit_date = record.get("visit_date")
        if visit_date is not None and not isinstance(visit_date, str):
            raise DataValidationError(
                f"Invalid ticket record '{canonical_id}': 'visit_date' must be a string or null."
            )

        slot = record.get("slot")
        if slot is not None and not isinstance(slot, str):
            raise DataValidationError(
                f"Invalid ticket record '{canonical_id}': 'slot' must be a string or null."
            )

        normalized_record = {
            "ticket": canonical_id,
            "product": product,
            "status": status.strip(),
            "visit_date": visit_date,
            "slot": slot,
        }
        index.setdefault(canonical_id, []).append(normalized_record)

    return index


def match_ticket(text: str, ticket_index: dict[str, list[dict[str, Any]]]) -> TicketMatchResult:
    """Match ticket references in an email against the validated ticket index."""
    extracted = extract_ticket_ids(text)

    if not extracted:
        return TicketMatchResult(
            ticket_id=None,
            extracted_ticket_ids=[],
            candidate_ticket_ids=[],
            match_status="not_provided",
        )

    if len(extracted) > 1:
        candidates: list[str] = []
        for tid in extracted:
            if tid in ticket_index:
                candidates.append(tid)
            else:
                candidates.extend(
                    sorted(k for k in ticket_index if k.startswith(tid))
                )
        deduped_candidates = list(dict.fromkeys(candidates or extracted))
        return TicketMatchResult(
            ticket_id=None,
            extracted_ticket_ids=extracted,
            candidate_ticket_ids=deduped_candidates,
            match_status="ambiguous",
            ambiguity_reason="Multiple ticket IDs referenced in a single email",
        )

    candidate = extracted[0]
    exact_records = ticket_index.get(candidate, [])
    if len(exact_records) == 1:
        return TicketMatchResult(
            ticket_id=candidate,
            extracted_ticket_ids=extracted,
            candidate_ticket_ids=[],
            match_status="matched",
            matched_ticket=exact_records[0],
        )

    if len(exact_records) > 1:
        return TicketMatchResult(
            ticket_id=None,
            extracted_ticket_ids=extracted,
            candidate_ticket_ids=[candidate],
            match_status="ambiguous",
            ambiguity_reason="Duplicate ticket records exist in export for ticket ID",
        )

    # Check whether an incomplete/truncated ticket reference prefix-matches existing tickets.
    digits_part = candidate.split("-", 1)[1]
    if len(digits_part) < 5:
        prefix_matches = sorted(
            known_id for known_id in ticket_index if known_id.startswith(candidate)
        )
        if prefix_matches:
            return TicketMatchResult(
                ticket_id=None,
                extracted_ticket_ids=extracted,
                candidate_ticket_ids=prefix_matches,
                match_status="ambiguous",
                ambiguity_reason=(
                    f"Incomplete ticket reference '{candidate}' matches multiple or partial ticket candidates"
                ),
            )

    return TicketMatchResult(
        ticket_id=None,
        extracted_ticket_ids=extracted,
        candidate_ticket_ids=[],
        match_status="not_found",
    )
