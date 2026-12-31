"""Privacy detection and redaction utilities for InboxPilot AI.

Detects Aadhaar-like 12-digit numbers and masks them before writing reports,
logs, exception messages, or passing text toward any external boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

AADHAAR_MASK = "[REDACTED_AADHAAR]"

# Matches 12-digit numbers written contiguously or in 4-4-4 groups separated by spaces or hyphens.
# Negative lookbehind/lookahead avoids matching +91 prefixed phone numbers or longer numeric tokens.
_AADHAAR_PATTERN = re.compile(
    r"(?<!\+)(?<!\d)\b\d{4}(?:[\s-]?\d{4}){2}\b(?!\d)"
)


@dataclass(frozen=True)
class PrivacyScanResult:
    """Outcome of scanning text for sensitive personal identifiers."""

    sensitive_data_detected: bool
    sensitive_data_types: list[str]
    match_count: int


def detect_sensitive_data(text: str) -> PrivacyScanResult:
    """Detect Aadhaar-like 12-digit numbers without storing raw matches."""
    if not isinstance(text, str) or not text:
        return PrivacyScanResult(
            sensitive_data_detected=False,
            sensitive_data_types=[],
            match_count=0,
        )

    matches = _AADHAAR_PATTERN.findall(text)
    if not matches:
        return PrivacyScanResult(
            sensitive_data_detected=False,
            sensitive_data_types=[],
            match_count=0,
        )

    return PrivacyScanResult(
        sensitive_data_detected=True,
        sensitive_data_types=["aadhaar_like_number"],
        match_count=len(matches),
    )


def redact_sensitive_data(text: str) -> tuple[str, PrivacyScanResult]:
    """Mask Aadhaar-like numbers in text and return redacted text plus scan metadata."""
    scan = detect_sensitive_data(text)
    if not scan.sensitive_data_detected:
        return text, scan

    redacted = _AADHAAR_PATTERN.sub(AADHAAR_MASK, text)
    return redacted, scan


def contains_raw_aadhaar(text: str) -> bool:
    """Return True if text still contains an unmasked Aadhaar-like number."""
    return detect_sensitive_data(text).sensitive_data_detected


def sanitize_for_external_model(text: str) -> str:
    """Redact sensitive identifiers before any hypothetical external model call."""
    redacted, _ = redact_sensitive_data(text)
    return redacted


def safe_error_message(message: str) -> str:
    """Ensure exception or log messages never expose raw Aadhaar-like numbers."""
    redacted, _ = redact_sensitive_data(str(message))
    return redacted
