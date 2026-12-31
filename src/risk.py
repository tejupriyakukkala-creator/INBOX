"""Operational risk, urgency, and human-in-the-loop escalation rules."""

from __future__ import annotations

from dataclasses import dataclass
import re

from src.classifier import ClassificationResult
from src.privacy import PrivacyScanResult
from src.ticket_matcher import TicketMatchResult

_SEVERITY_ORDER = {"low": 0, "normal": 0, "medium": 1, "high": 2, "critical": 3}

_LEGAL_PATTERN = re.compile(
    r"\b(consumer forum|legal|court|lawyer|sue|ombudsman|legal notice)\b",
    re.IGNORECASE,
)
_MISCONDUCT_PATTERN = re.compile(
    r"\b(rude|misbehav\w*|wrong technician behaviour|abusive|harass\w*)\b",
    re.IGNORECASE,
)
_CASH_DEMAND_PATTERN = re.compile(
    r"(extra\s+in\s+cash|extra\s+cash|asked\s+for\s+.*cash|demanded\s+cash|bribe|₹\s*\d+\s*extra)",
    re.IGNORECASE,
)
_REPEATED_COMPLAINT_PATTERN = re.compile(
    r"\b(third visit|leaking again|replaced .* twice|still not fixed|third mail|very disappointed)\b",
    re.IGNORECASE,
)
_OVERDUE_INVOICE_PATTERN = re.compile(
    r"\b(overdue|payment reminder|invoice)\b",
    re.IGNORECASE,
)
_WAITING_DELAY_PATTERN = re.compile(
    r"\b(kal se wait|waiting since|still nobody|nobody has called)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RiskAssessment:
    """Operational risk and HITL escalation output, distinct from classifier confidence."""

    urgency: str
    operational_risk: str
    risk_rationale: str
    escalation_reasons: list[str]
    human_approval_required: bool
    auto_send_allowed: bool
    recommended_action: str


def _max_level(current: str, candidate: str) -> str:
    return candidate if _SEVERITY_ORDER[candidate] > _SEVERITY_ORDER[current] else current


def assess_risk(
    *,
    subject: str,
    body: str,
    classification: ClassificationResult,
    ticket_match: TicketMatchResult,
    privacy: PrivacyScanResult,
    duplicate_thread: list[str],
) -> RiskAssessment:
    """Evaluate urgency, operational risk, and required human-in-the-loop action."""
    combined = f"{subject or ''} {body or ''}".strip()

    urgency = "normal"
    risk = "low"
    reasons: list[str] = []
    human_approval_required = False
    action = "draft_for_agent_review"

    # 1. Safety incidents
    if classification.category == "safety_issue":
        urgency = _max_level(urgency, "critical")
        risk = _max_level(risk, "critical")
        reasons.append("Potential appliance safety incident (fire/electrical/burn hazard)")
        human_approval_required = True
        action = "urgent_safety_escalation"

    # 2. Legal threats
    if _LEGAL_PATTERN.search(combined):
        urgency = _max_level(urgency, "high")
        risk = _max_level(risk, "high")
        reasons.append("Legal or consumer-forum escalation threat")
        human_approval_required = True
        if action != "urgent_safety_escalation":
            action = "priority_human_escalation"

    # 3. Technician misconduct and cash demand allegations
    if _MISCONDUCT_PATTERN.search(combined):
        urgency = _max_level(urgency, "high")
        risk = _max_level(risk, "high")
        reasons.append("Technician misconduct allegation")
        human_approval_required = True
        if action != "urgent_safety_escalation":
            action = "priority_human_escalation"

    if _CASH_DEMAND_PATTERN.search(combined):
        urgency = _max_level(urgency, "high")
        risk = _max_level(risk, "high")
        reasons.append("Unauthorized extra cash demand allegation")
        human_approval_required = True
        if action != "urgent_safety_escalation":
            action = "priority_human_escalation"

    # 4. Repeated unresolved complaints or multi-email unresolved service thread (>=3)
    if _REPEATED_COMPLAINT_PATTERN.search(combined) or (
        classification.category == "complaint" and len(duplicate_thread) >= 2
    ):
        urgency = _max_level(urgency, "high")
        risk = _max_level(risk, "high")
        reasons.append("Repeated unresolved service issue or complaint")
        human_approval_required = True
        if action != "urgent_safety_escalation":
            action = "priority_human_escalation"

    if len(duplicate_thread) >= 3:
        urgency = _max_level(urgency, "high")
        risk = _max_level(risk, "high")
        reasons.append(f"Multiple emails reference the same ticket ({ticket_match.ticket_id})")
        reasons.append("Repeated unresolved follow-up escalation")
        human_approval_required = True
        if action != "urgent_safety_escalation":
            action = "priority_human_escalation"
    elif len(duplicate_thread) == 2:
        urgency = _max_level(urgency, "medium")
        reasons.append(f"Multiple emails reference the same ticket ({ticket_match.ticket_id})")
        reasons.append("Repeated follow-up for same ticket")
        human_approval_required = True
        if action == "draft_for_agent_review":
            action = "review_repeated_thread"

    # 5. Sensitive personal information (Aadhaar-like numbers)
    if privacy.sensitive_data_detected:
        urgency = _max_level(urgency, "medium")
        risk = _max_level(risk, "high")
        reasons.append(
            "Sensitive identity information (Aadhaar-like number) detected and redacted before reporting"
        )
        human_approval_required = True
        if action == "draft_for_agent_review":
            action = "privacy_review_required"

    # 6. Refunds, cancellations, and financial disputes
    if classification.category == "refund":
        urgency = _max_level(urgency, "medium")
        risk = _max_level(risk, "medium")
        reasons.append("Refund request / financial dispute requires human verification and approval")
        human_approval_required = True
        if action == "draft_for_agent_review":
            action = "human_approval_required"

    if classification.category == "cancellation":
        urgency = _max_level(urgency, "medium")
        risk = _max_level(risk, "medium")
        reasons.append("Service cancellation requires human confirmation")
        human_approval_required = True
        if action == "draft_for_agent_review":
            action = "human_approval_required"

    if classification.category == "non_support_business_enquiry" and _OVERDUE_INVOICE_PATTERN.search(combined):
        urgency = _max_level(urgency, "medium")
        risk = _max_level(risk, "medium")
        reasons.append("Overdue supplier invoice payment reminder requires accounts team review")
        human_approval_required = True
        if action == "draft_for_agent_review":
            action = "financial_routing_human_review"

    # 7. General complaint fallback
    if classification.category == "complaint" and risk == "low":
        urgency = _max_level(urgency, "high")
        risk = _max_level(risk, "high")
        reasons.append("Customer complaint requires human escalation")
        human_approval_required = True
        if action == "draft_for_agent_review":
            action = "priority_human_escalation"

    # 8. Unassigned / waiting delay nudge (medium urgency without inflating risk)
    if _WAITING_DELAY_PATTERN.search(combined) and urgency == "normal":
        urgency = "medium"

    # 9. Ambiguous or unknown ticket ID
    if ticket_match.match_status == "ambiguous":
        urgency = _max_level(urgency, "medium")
        risk = _max_level(risk, "medium")
        reasons.append(
            ticket_match.ambiguity_reason
            or "Ambiguous or incomplete ticket reference requires human verification"
        )
        human_approval_required = True
        if action == "draft_for_agent_review":
            action = "clarification_required"
    elif ticket_match.match_status == "not_found":
        reasons.append("Ticket ID not found in supplied service export")
        human_approval_required = True
        if action == "draft_for_agent_review":
            action = "clarification_required"

    deduped_reasons = list(dict.fromkeys(reasons))
    rationale = (
        "; ".join(deduped_reasons)
        if deduped_reasons
        else "Routine enquiry with no safety, legal, financial, or privacy escalation triggers."
    )

    return RiskAssessment(
        urgency=urgency,
        operational_risk=risk,
        risk_rationale=rationale,
        escalation_reasons=deduped_reasons,
        human_approval_required=human_approval_required,
        auto_send_allowed=False,
        recommended_action=action,
    )
