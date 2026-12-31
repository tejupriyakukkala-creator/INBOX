"""Tests for the Vercel-compatible WSGI entrypoint and HITL review dashboard."""

from __future__ import annotations

import io
import json
from typing import Any

import main as cli_main


def _call_wsgi(
    method: str,
    path: str,
    body: bytes = b"",
    content_type: str = "application/json",
) -> tuple[str, dict[str, str], bytes]:
    captured: dict[str, Any] = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        captured["status"] = status
        captured["headers"] = {k.lower(): v for k, v in headers}

    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_TYPE": content_type,
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": io.BytesIO(body),
    }
    chunks = cli_main.app(environ, start_response)
    return captured["status"], captured["headers"], b"".join(chunks)


def test_top_level_app_and_application_exported() -> None:
    assert callable(cli_main.app)
    assert cli_main.application is cli_main.app


def test_web_health_endpoint() -> None:
    status, headers, raw = _call_wsgi("GET", "/api/health")
    assert status == "200 OK"
    assert "application/json" in headers["content-type"]
    payload = json.loads(raw.decode("utf-8"))
    assert payload == {
        "status": "ok",
        "auto_send_allowed": False,
        "emails_count": 24,
        "tickets_count": 13,
    }


def test_web_results_endpoint_matches_24_emails_without_raw_pii() -> None:
    status, _, raw = _call_wsgi("GET", "/api/results")
    assert status == "200 OK"
    text = raw.decode("utf-8")
    assert "4521 8890 1234" not in text
    assert "452188901234" not in text
    records = json.loads(text)
    assert len(records) == 24
    assert all(r["auto_send_allowed"] is False for r in records)


def test_web_dashboard_html_renders_without_raw_pii() -> None:
    status, headers, raw = _call_wsgi("GET", "/")
    assert status == "200 OK"
    assert "text/html" in headers["content-type"]
    html = raw.decode("utf-8")
    assert "InboxPilot AI" in html
    assert "4521 8890 1234" not in html


def test_web_triage_preview_masks_aadhaar_and_matches_ticket() -> None:
    payload = json.dumps(
        {
            "subject": "Warranty docs",
            "body": "My Aadhaar is 9876 5432 1098 for ticket sr 40133.",
        }
    ).encode("utf-8")
    status, _, raw = _call_wsgi("POST", "/api/triage", body=payload)
    assert status == "200 OK"
    text = raw.decode("utf-8")
    assert "9876 5432 1098" not in text
    data = json.loads(text)
    assert data["sensitive_data_detected"] is True
    assert "[REDACTED_AADHAAR]" in data["source_body_redacted"]
    assert data["ticket_id"] == "SR-40133"
    assert data["auto_send_allowed"] is False


def test_web_bad_requests_and_not_found() -> None:
    status_bad, _, _ = _call_wsgi("POST", "/api/triage", body=b"{invalid")
    assert status_bad == "400 Bad Request"

    status_missing, _, _ = _call_wsgi("POST", "/api/triage", body=b'{"subject": "Hi"}')
    assert status_missing == "400 Bad Request"

    status_404, _, _ = _call_wsgi("GET", "/unknown")
    assert status_404 == "404 Not Found"
