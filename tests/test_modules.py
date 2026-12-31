"""Unit tests for privacy, ticket matching, classification, and risk separation."""

from __future__ import annotations

import pytest

from src.classifier import VALID_CATEGORIES, classify_email
from src.privacy import (
    AADHAAR_MASK,
    contains_raw_aadhaar,
    detect_sensitive_data,
    redact_sensitive_data,
    safe_error_message,
    sanitize_for_external_model,
)
from src.risk import assess_risk
from src.ticket_matcher import DataValidationError, build_ticket_index, extract_ticket_ids, match_ticket


def test_aadhaar_detection_formats_and_phone_non_collision() -> None:
    for sample in ("4521 8890 1234", "4521-8890-1234", "452188901234"):
        scan = detect_sensitive_data(f"My Aadhaar is {sample}")
        assert scan.sensitive_data_detected is True
        assert scan.sensitive_data_types == ["aadhaar_like_number"]
        redacted, _ = redact_sensitive_data(f"My Aadhaar is {sample}")
        assert sample not in redacted
        assert AADHAAR_MASK in redacted
        assert not contains_raw_aadhaar(redacted)

    # Phone numbers must not trigger Aadhaar false positives.
    phone_scan = detect_sensitive_data("Call me on +91 90000 11223 or +919000011223.")
    assert phone_scan.sensitive_data_detected is False


def test_safe_error_message_and_external_sanitizer_mask_aadhaar() -> None:
    raw = "Failure processing Aadhaar 4521 8890 1234 in payload"
    assert "4521 8890 1234" not in safe_error_message(raw)
    assert "4521 8890 1234" not in sanitize_for_external_model(raw)


def test_ticket_extraction_formats() -> None:
    assert extract_ticket_ids("SR-40112") == ["SR-40112"]
    assert extract_ticket_ids("SR 40112") == ["SR-40112"]
    assert extract_ticket_ids("sr 40133 kab hoga") == ["SR-40133"]
    assert extract_ticket_ids("Check SR40087 and sr-40099") == ["SR-40087", "SR-40099"]


def test_ticket_index_rejects_malformed_records() -> None:
    with pytest.raises(DataValidationError):
        build_ticket_index(["not-a-dict"])
    with pytest.raises(DataValidationError):
        build_ticket_index([{"ticket": "INVALID", "status": "scheduled"}])
    with pytest.raises(DataValidationError):
        build_ticket_index([{"ticket": "SR-40087", "status": ""}])


def test_all_nine_categories_reachable() -> None:
    samples = [
        ("Status", "SR-40087 status please", True, "service_status"),
        ("Refund", "Returned mixer, still no refund", False, "refund"),
        ("Complaint", "Technician was rude and demanded extra cash", True, "complaint"),
        ("Safety", "Burning smell from microwave and sparks", False, "safety_issue"),
        ("Cancel", "Please cancel SR-40126", True, "cancellation"),
        ("Install", "Want to book geyser installation", False, "installation_enquiry"),
        ("Warranty", "Documents for warranty claim", True, "warranty"),
        ("Partnership", "Would love 15 minutes to show our AI platform", False, "non_support_business_enquiry"),
        ("Hello", "Just saying hello", False, "other"),
    ]
    seen = set()
    for subject, body, has_ref, expected in samples:
        res = classify_email(subject, body, has_ticket_ref=has_ref)
        assert res.category == expected
        seen.add(res.category)
    assert seen == set(VALID_CATEGORIES)


def test_classification_confidence_distinct_from_operational_risk() -> None:
    # Clear routine query: high classification confidence, low operational risk.
    routine_cls = classify_email("Status", "Could you share the status of SR-40087?", has_ticket_ref=True)
    index = build_ticket_index(
        [{"ticket": "SR-40087", "product": "Split AC", "status": "scheduled", "visit_date": "2026-12-12", "slot": "14:00-17:00"}]
    )
    match = match_ticket("Could you share the status of SR-40087?", index)
    privacy = detect_sensitive_data("Could you share the status of SR-40087?")
    routine_risk = assess_risk(
        subject="Status",
        body="Could you share the status of SR-40087?",
        classification=routine_cls,
        ticket_match=match,
        privacy=privacy,
        duplicate_thread=[],
    )
    assert routine_cls.classification_confidence == "high"
    assert routine_risk.operational_risk == "low"

    # High-risk safety query: high classification confidence AND critical operational risk.
    safety_cls = classify_email("Burning smell", "Burning smell from microwave, is it safe to use?")
    safety_risk = assess_risk(
        subject="Burning smell",
        body="Burning smell from microwave, is it safe to use?",
        classification=safety_cls,
        ticket_match=match_ticket("no ticket", index),
        privacy=detect_sensitive_data("no pii"),
        duplicate_thread=[],
    )
    assert safety_cls.classification_confidence == "high"
    assert safety_risk.operational_risk == "critical"
