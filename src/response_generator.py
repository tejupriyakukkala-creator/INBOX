"""Grounded customer response draft generator for InboxPilot AI.

Generates polite, strictly grounded response drafts using only verified fields
from the supplied ticket export. Never invents technician details, refund dates,
company policies, or unavailable appointment schedules, and never outputs raw PII.
"""

from __future__ import annotations

import re

from src.classifier import ClassificationResult
from src.privacy import PrivacyScanResult, contains_raw_aadhaar, redact_sensitive_data
from src.risk import RiskAssessment
from src.ticket_matcher import TicketMatchResult

_ORDER_ID_PATTERN = re.compile(r"\b(KH-\d{4,8})\b", re.IGNORECASE)


def _extract_order_id(text: str) -> str | None:
    match = _ORDER_ID_PATTERN.search(text or "")
    return match.group(1).upper() if match else None


def generate_response_draft(
    *,
    subject: str,
    body: str,
    classification: ClassificationResult,
    ticket_match: TicketMatchResult,
    privacy: PrivacyScanResult,
    risk: RiskAssessment,
) -> str:
    """Create a grounded customer-facing draft for human review."""
    combined = f"{subject or ''} {body or ''}"
    order_id = _extract_order_id(combined)
    ticket = ticket_match.matched_ticket

    # 1. Safety issue always gets immediate hazard-first guidance.
    if classification.category == "safety_issue":
        draft = (
            "Thank you for alerting us immediately. Please stop using the appliance and keep it "
            "unplugged. Do not attempt to inspect, open, or repair it yourself. Our safety and "
            "support team is reviewing this urgently and will contact you to confirm the next step."
        )
        return _enforce_no_raw_pii(draft)

    # 2. Sensitive personal info (Aadhaar) must advise against sharing via email.
    if privacy.sensitive_data_detected:
        if ticket is not None:
            product = ticket.get("product") or "appliance"
            status = ticket.get("status")
            draft = (
                f"Thank you for reaching out regarding {ticket['ticket']} ({product}). "
                f"Our service export currently lists the status as '{status}' with no visit date scheduled. "
                "For your privacy and security, please do not share your Aadhaar number or sensitive "
                "identity documents over email. A support agent will verify your record and confirm "
                "which documents are needed and how to submit them securely."
            )
        else:
            draft = (
                "Thank you for contacting us. For your privacy and security, please do not share "
                "your Aadhaar number or sensitive identity documents over email. A support agent "
                "will review your request and confirm the required verification steps."
            )
        return _enforce_no_raw_pii(draft)

    # 3. Technician misconduct / cash demand allegations.
    if any(
        "misconduct" in r.lower() or "cash demand" in r.lower()
        for r in risk.escalation_reasons
    ):
        ticket_ref = f" regarding {ticket['ticket']}" if ticket else ""
        status_note = (
            f" Our service export currently lists {ticket['ticket']} ({ticket.get('product')}) "
            f"as '{ticket.get('status')}' (visit date {ticket.get('visit_date')})."
            if ticket
            else ""
        )
        draft = (
            f"Thank you for reporting this concern{ticket_ref}. We take allegations of rude "
            "technician behaviour and extra cash requests very seriously.{status_note} "
            "Your report has been escalated for urgent human and management verification, and a "
            "team member will follow up with you directly after reviewing the record."
        ).format(status_note=status_note)
        return _enforce_no_raw_pii(draft)

    # 4. General / repeated unresolved complaints (e.g. consumer forum threat on closed ticket).
    if classification.category == "complaint":
        if ticket is not None:
            product = ticket.get("product") or "appliance"
            status = ticket.get("status")
            visit_date = ticket.get("visit_date")
            date_note = f" from {visit_date}" if visit_date else ""
            draft = (
                f"We sincerely apologize for the ongoing trouble with your {product} ({ticket['ticket']}). "
                f"Our current service export lists {ticket['ticket']} as '{status}'{date_note}. "
                "Because the issue is still unresolved, your case has been escalated for priority "
                "human review so a senior support specialist can verify the history and follow up with you."
            )
        else:
            draft = (
                "We sincerely apologize for the ongoing issue. Your complaint has been escalated "
                "for priority human review so a support specialist can verify the full details and "
                "follow up with you."
            )
        return _enforce_no_raw_pii(draft)

    # 5. Refund requests (never invent refund date or status).
    if classification.category == "refund":
        order_phrase = f" for order {order_id}" if order_id else ""
        draft = (
            f"Thank you for contacting us regarding your refund{order_phrase}. "
            "The service-ticket export available here does not contain order payment or refund-processing "
            "details, so we cannot confirm a refund status or date automatically. A support agent "
            "will verify your return and refund record and update you after review."
        )
        return _enforce_no_raw_pii(draft)

    # 6. Cancellation requests (require human confirmation).
    if classification.category == "cancellation":
        if ticket is not None:
            product = ticket.get("product") or "appliance"
            visit_date = ticket.get("visit_date")
            slot = ticket.get("slot")
            schedule_note = (
                f" (currently listed as '{ticket.get('status')}' for {visit_date}, {slot})"
                if visit_date and slot
                else f" (currently listed as '{ticket.get('status')}')"
            )
            draft = (
                f"We have received your request to cancel {ticket['ticket']} for your {product}"
                f"{schedule_note}. Cancellation requires confirmation by our support team; "
                "this message is not confirmation that the service request has been cancelled. "
                "An agent will review and confirm once processed."
            )
        else:
            draft = (
                "We have received your cancellation request. Cancellation requires confirmation by "
                "our support team; this message is not confirmation that the request has been cancelled. "
                "An agent will verify the ticket details and follow up."
            )
        return _enforce_no_raw_pii(draft)

    # 7. Non-support / B2B / vendor enquiries.
    if classification.category == "non_support_business_enquiry":
        if "overdue" in combined.lower() or "invoice" in combined.lower():
            draft = (
                "Thank you for your message. This appears to be a vendor accounts/invoice enquiry "
                "rather than a customer service request. It has been flagged for human routing to "
                "our accounts team for verification."
            )
        else:
            draft = (
                "Thank you for reaching out. This appears to be a business/partnership enquiry "
                "rather than a customer support request, and it will be routed to the appropriate team for review."
            )
        return _enforce_no_raw_pii(draft)

    # 8. Installation enquiries.
    if classification.category == "installation_enquiry":
        draft = (
            "Thank you for contacting us about booking an installation. Our service export does not "
            "create new installation bookings directly, so a support agent will review your request. "
            "Please share your product model, purchase invoice/order details, and service address "
            "through our official support channel so the team can verify the booking steps."
        )
        return _enforce_no_raw_pii(draft)

    # 9. Ambiguous or not-found ticket IDs (never invent details or leak other ticket IDs).
    if ticket_match.match_status == "ambiguous":
        if len(ticket_match.extracted_ticket_ids) > 1:
            refs = ", ".join(ticket_match.extracted_ticket_ids)
            draft = (
                f"Thank you for reaching out. Your message references multiple ticket numbers ({refs}). "
                "Please confirm which service request ID you would like us to check, and a support "
                "agent will verify the exact record for you."
            )
        else:
            ref = ticket_match.extracted_ticket_ids[0]
            draft = (
                f"Thank you for reaching out. The ticket reference '{ref}' appears incomplete or "
                "ambiguous against our service export. Please share your complete 5-digit service "
                "ticket number (for example, SR-XXXXX) so our support team can verify the exact record."
            )
        return _enforce_no_raw_pii(draft)

    if ticket_match.match_status == "not_found":
        ref = ticket_match.extracted_ticket_ids[0] if ticket_match.extracted_ticket_ids else "your ticket"
        draft = (
            f"Thank you for contacting us. We could not locate {ref} in the currently available "
            "service-ticket export, so human verification is needed. Please confirm your ticket "
            "number or booking details so a support agent can check the system."
        )
        return _enforce_no_raw_pii(draft)

    # 10. Matched service_status / warranty / general ticket-backed enquiry.
    if ticket is not None:
        tid = ticket["ticket"]
        product = ticket.get("product") or "appliance"
        status = ticket.get("status")
        visit_date = ticket.get("visit_date")
        slot = ticket.get("slot")

        if status == "scheduled" and visit_date and slot:
            escalation_note = (
                " Because you have followed up multiple times on this request, we have also flagged "
                "your message for priority human review."
                if len(risk.escalation_reasons) > 0 and risk.recommended_action == "priority_human_escalation"
                else ""
            )
            draft = (
                f"Thank you for reaching out. Our latest service export shows ticket {tid} ({product}) "
                f"as scheduled for {visit_date} during the {slot} slot. Please note that this is a "
                f"snapshot from the service export and not a live technician-location update.{escalation_note}"
            )
        elif status == "unassigned":
            draft = (
                f"Thank you for your patience. Our service export shows ticket {tid} ({product}) is "
                "currently unassigned, and no visit date or time slot is listed yet. A support agent "
                "will review this and confirm the next scheduling step."
            )
        elif status == "awaiting_part":
            draft = (
                f"Thank you for checking in on ticket {tid} ({product}). Our service export shows "
                "this request is currently awaiting a part, and no visit date or time slot is listed "
                "in the available record. A support agent will verify the latest update for you."
            )
        elif status == "awaiting_documents":
            draft = (
                f"Our service export shows ticket {tid} ({product}) is currently awaiting documents, "
                "with no visit date listed. A support agent will confirm the required documents."
            )
        else:
            date_info = f" (listed visit date: {visit_date}, slot: {slot})" if visit_date else ""
            draft = (
                f"Our service export lists ticket {tid} ({product}) with status '{status}'{date_info}. "
                "A support agent will review your message and confirm any additional details."
            )
        return _enforce_no_raw_pii(draft)

    # 11. Generic fallback when no ticket is provided and category is 'other' or general.
    draft = (
        "Thank you for contacting customer support. A support agent will review your message "
        "and verify the details needed to assist you."
    )
    return _enforce_no_raw_pii(draft)


def _enforce_no_raw_pii(text: str) -> str:
    """Safety net ensuring no raw Aadhaar-like number ever appears in a response draft."""
    if contains_raw_aadhaar(text):
        redacted, _ = redact_sensitive_data(text)
        return redacted
    return text
