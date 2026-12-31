"""Intent classification for InboxPilot AI (English and Hindi-English)."""

from __future__ import annotations

from dataclasses import dataclass
import re

VALID_CATEGORIES = (
    "service_status",
    "refund",
    "complaint",
    "safety_issue",
    "cancellation",
    "installation_enquiry",
    "warranty",
    "non_support_business_enquiry",
    "other",
)


@dataclass(frozen=True)
class ClassificationResult:
    """Output of intent classification, intentionally separate from operational risk."""

    category: str
    classification_confidence: str  # high | medium | low
    classification_confidence_score: float
    classification_rationale: str
    matched_signals: list[str]


def _has_any(text: str, patterns: tuple[str, ...]) -> list[str]:
    """Return list of regex patterns that match text (case-insensitive)."""
    hits: list[str] = []
    for pattern in patterns:
        if re.search(pattern, text, re.IGNORECASE):
            hits.append(pattern)
    return hits


def classify_email(subject: str, body: str, has_ticket_ref: bool = False) -> ClassificationResult:
    """Classify customer email intent into one of the nine supported categories."""
    combined = f"{subject or ''} {body or ''}".strip()

    # 1. Safety issue takes highest intent priority when hazard indicators exist.
    safety_patterns = (
        r"\bburning smell\b",
        r"\bsmelling of burning\b",
        r"\bjalne ki smell\b",
        r"\bsmoke\b",
        r"\bdhua\b",
        r"\bsparks?\b",
        r"\belectric shock\b",
        r"\bcurrent lag\b",
        r"\bshort circuit\b",
        r"\bfire\b",
        r"\bgas leak\b",
        r"\bsafe to use\b",
        r"\bdisplay went off\b",
        r"\bunplugged it\b",
    )
    safety_hits = _has_any(combined, safety_patterns)
    if safety_hits:
        score = min(0.98, 0.86 + 0.04 * len(safety_hits))
        return ClassificationResult(
            category="safety_issue",
            classification_confidence="high",
            classification_confidence_score=round(score, 2),
            classification_rationale="Detected appliance safety hazard indicators (e.g. burning smell, electrical/use-safety query).",
            matched_signals=["safety_hazard_terms"],
        )

    # 2. Cancellation requests (English & Hinglish).
    cancellation_patterns = (
        r"\bcancel\b",
        r"\bcancellation\b",
        r"\bcancel karna\b",
        r"\bgot it fixed locally\b",
        r"\bband kar do\b",
    )
    cancel_hits = _has_any(combined, cancellation_patterns)
    if cancel_hits:
        score = min(0.96, 0.88 + 0.03 * len(cancel_hits))
        return ClassificationResult(
            category="cancellation",
            classification_confidence="high",
            classification_confidence_score=round(score, 2),
            classification_rationale="Customer explicitly requested service request cancellation.",
            matched_signals=["cancellation_terms"],
        )

    # 3. Non-support / B2B / vendor / partnership enquiries (check before refund/invoice overlap).
    business_patterns = (
        r"\boverdue by \d+ days\b",
        r"\bkindly arrange payment\b",
        r"\baccounts,\b",
        r"\bpvt ltd\b",
        r"\bcompressor spares\b",
        r"\bpartnership\b",
        r"\b200\+ brands\b",
        r"\bcut your ticket volume\b",
        r"\bwould love 15 minutes\b",
        r"\bbusiness enquiry\b",
        r"\bvendor\b",
    )
    business_hits = _has_any(combined, business_patterns)
    if business_hits:
        score = min(0.95, 0.85 + 0.03 * len(business_hits))
        return ClassificationResult(
            category="non_support_business_enquiry",
            classification_confidence="high",
            classification_confidence_score=round(score, 2),
            classification_rationale="Matched vendor billing reminder or B2B sales/partnership outreach signals.",
            matched_signals=["b2b_or_vendor_terms"],
        )

    # 4. Refund requests (English & Hinglish).
    refund_patterns = (
        r"\brefund\b",
        r"\bmoney back\b",
        r"\bpaise wapas\b",
        r"\bpaisa wapas\b",
        r"\breturn(?:ed)?\b.*\b(?:still no|when will i get)\b",
    )
    refund_hits = _has_any(combined, refund_patterns)
    if refund_hits:
        score = min(0.96, 0.88 + 0.03 * len(refund_hits))
        return ClassificationResult(
            category="refund",
            classification_confidence="high",
            classification_confidence_score=round(score, 2),
            classification_rationale="Customer is asking about a product return refund or money-back status.",
            matched_signals=["refund_terms"],
        )

    # 5. Warranty claims / documents.
    warranty_patterns = (
        r"\bwarranty\b",
        r"\bwarranty claim\b",
        r"\bguarantee\b",
    )
    warranty_hits = _has_any(combined, warranty_patterns)
    if warranty_hits:
        score = min(0.95, 0.88 + 0.04 * len(warranty_hits))
        return ClassificationResult(
            category="warranty",
            classification_confidence="high",
            classification_confidence_score=round(score, 2),
            classification_rationale="Customer is submitting or asking about warranty claim coverage or documents.",
            matched_signals=["warranty_terms"],
        )

    # 6. Installation enquiries (English & Hinglish).
    installation_patterns = (
        r"\binstallation\b",
        r"\binstall\b",
        r"\bbook installation\b",
        r"\blagwana\b",
        r"\bfitting\b",
    )
    install_hits = _has_any(combined, installation_patterns)
    if install_hits:
        score = min(0.92, 0.80 + 0.04 * len(install_hits))
        conf = "high" if len(install_hits) >= 2 or "book installation" in combined.lower() else "medium"
        return ClassificationResult(
            category="installation_enquiry",
            classification_confidence=conf,
            classification_confidence_score=round(score, 2),
            classification_rationale="Customer is enquiring about scheduling a new appliance installation.",
            matched_signals=["installation_terms"],
        )

    # 7. Complaints (misconduct, cash demand, repeated unresolved defects, legal escalation).
    complaint_patterns = (
        r"\bwrong technician behaviour\b",
        r"\brude\b",
        r"\bmisbehav",
        r"\bextra in cash\b",
        r"\bextra cash\b",
        r"\bfor parts\b",
        r"\bleaking again\b",
        r"\bthird visit\b",
        r"\bconsumer forum\b",
        r"\blegal\b",
        r"\bcourt\b",
        r"\bcomplaint\b",
        r"\bshikayat\b",
        r"\bnot fixed\b",
        r"\bbad service\b",
    )
    complaint_hits = _has_any(combined, complaint_patterns)
    if complaint_hits:
        score = min(0.97, 0.87 + 0.03 * len(complaint_hits))
        return ClassificationResult(
            category="complaint",
            classification_confidence="high",
            classification_confidence_score=round(score, 2),
            classification_rationale="Detected complaint indicators (recurring defect, technician conduct, or escalation threat).",
            matched_signals=["complaint_terms"],
        )

    # 8. Service status (English & Hinglish).
    status_patterns = (
        r"\bstatus\b",
        r"\bwhere is my technician\b",
        r"\bwhen will my service\b",
        r"\bwhen he will come\b",
        r"\bwhen is the visit\b",
        r"\bwhen .* scheduled\b",
        r"\bis it confirmed\b",
        r"\bis it tomorrow\b",
        r"\bany update\b",
        r"\bconfirm the date\b",
        r"\bkab aayega\b",
        r"\bkab hoga\b",
        r"\bbatao\b",
        r"\bwait kar rahe\b",
        r"\bservice request\b",
        r"\btechnician visit\b",
        r"\bfollowing up on my earlier mail\b",
        r"\bthird mail\b",
    )
    status_hits = _has_any(combined, status_patterns)
    if status_hits or has_ticket_ref:
        # Higher confidence when explicit status/Hinglish phrases are present and ticket ID is complete.
        has_partial_only = bool(re.search(r"\bsr[-\s]?\d{3,4}\b", combined, re.IGNORECASE)) and not bool(
            re.search(r"\bsr[-\s]?\d{5,6}\b", combined, re.IGNORECASE)
        )
        if status_hits and not has_partial_only and len(combined) >= 20:
            conf = "high"
            score = min(0.95, 0.85 + 0.03 * len(status_hits))
        elif status_hits:
            conf = "medium"
            score = 0.75
        else:
            conf = "medium"
            score = 0.68
        return ClassificationResult(
            category="service_status",
            classification_confidence=conf,
            classification_confidence_score=round(score, 2),
            classification_rationale="Customer is checking technician arrival, schedule, or service request progress.",
            matched_signals=["service_status_terms"] if status_hits else ["ticket_reference_only"],
        )

    # 9. Fallback: Other.
    return ClassificationResult(
        category="other",
        classification_confidence="low",
        classification_confidence_score=0.45,
        classification_rationale="No specific support intent keywords or service ticket references matched.",
        matched_signals=[],
    )
