"""Lightweight WSGI human-in-the-loop review dashboard and API for InboxPilot AI.

Uses Python's standard library only (PEP 3333 WSGI) so it runs on Vercel's
Python runtime or locally via `python main.py --serve` without external web
framework dependencies. Strictly read-only/draft-only: never sends emails.
"""

from __future__ import annotations

from html import escape
import json
from pathlib import Path
from typing import Any, Callable
from wsgiref.util import setup_testing_defaults

from src.pipeline import load_dataset, process_inbox
from src.privacy import contains_raw_aadhaar, safe_error_message
from src.ticket_matcher import DataValidationError

_HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>InboxPilot AI – Human-in-the-Loop Triage Dashboard</title>
  <style>
    :root {
      --bg: #0f172a;
      --panel: #1e293b;
      --panel-alt: #162032;
      --border: #334155;
      --text: #e2e8f0;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --critical: #ef4444;
      --high: #f97316;
      --medium: #eab308;
      --low: #22c55e;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    header {
      background: var(--panel);
      border-bottom: 1px solid var(--border);
      padding: 1.25rem 1.5rem;
    }
    .container { max-width: 1200px; margin: 0 auto; padding: 1.25rem 1.5rem 3rem; }
    h1 { margin: 0 0 0.25rem; font-size: 1.5rem; }
    .subtitle { color: var(--muted); font-size: 0.95rem; margin: 0; }
    .banner {
      margin-top: 0.85rem;
      padding: 0.6rem 0.9rem;
      background: rgba(56, 189, 248, 0.12);
      border: 1px solid rgba(56, 189, 248, 0.35);
      border-radius: 8px;
      font-size: 0.88rem;
      color: #bae6fd;
    }
    .stats {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 0.9rem;
      margin: 1rem 0 1.25rem;
    }
    .stat-card {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 0.9rem 1rem;
    }
    .stat-label { color: var(--muted); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.04em; }
    .stat-val { font-size: 1.5rem; font-weight: 700; margin-top: 0.2rem; }
    .controls {
      display: flex;
      flex-wrap: wrap;
      gap: 0.75rem;
      margin-bottom: 1rem;
      align-items: center;
    }
    select, input, textarea, button {
      background: var(--panel);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 0.5rem 0.75rem;
      font: inherit;
    }
    button {
      background: #0284c7;
      border-color: #0284c7;
      color: #fff;
      font-weight: 600;
      cursor: pointer;
    }
    button:hover { background: #0369a1; }
    .grid { display: grid; gap: 0.9rem; }
    .card {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.1rem;
    }
    .card-head {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 0.5rem;
      align-items: center;
      margin-bottom: 0.6rem;
    }
    .badges { display: flex; flex-wrap: wrap; gap: 0.4rem; }
    .badge {
      display: inline-block;
      padding: 0.18rem 0.55rem;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
      background: var(--panel-alt);
      border: 1px solid var(--border);
    }
    .risk-critical { border-color: var(--critical); color: #fecaca; background: rgba(239,68,68,0.16); }
    .risk-high { border-color: var(--high); color: #fed7aa; background: rgba(249,115,22,0.16); }
    .risk-medium { border-color: var(--medium); color: #fef08a; background: rgba(234,179,8,0.14); }
    .risk-low { border-color: var(--low); color: #bbf7d0; background: rgba(34,197,94,0.12); }
    .meta { color: var(--muted); font-size: 0.85rem; margin-bottom: 0.55rem; }
    .box {
      background: var(--panel-alt);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 0.65rem 0.8rem;
      margin-top: 0.5rem;
      font-size: 0.9rem;
    }
    .box-label { color: var(--muted); font-size: 0.75rem; font-weight: 600; text-transform: uppercase; margin-bottom: 0.2rem; }
    .try-box {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.1rem;
      margin-bottom: 1.25rem;
    }
    .try-form { display: grid; gap: 0.6rem; }
    .hidden { display: none; }
  </style>
</head>
<body>
  <header>
    <div class="container" style="padding:0;">
      <h1>InboxPilot AI – Human-in-the-Loop Triage Queue</h1>
      <p class="subtitle">Kelvin Home Appliances Sample Inbox (24 Emails, 13 Service Tickets) &bull; Draft-Only Review Mode</p>
      <div class="banner">
        <strong>Human-in-the-Loop Guardrail Active:</strong> <code>auto_send_allowed = false</code>. Drafts require human review/approval; Aadhaar-like identifiers are masked before reporting.
      </div>
    </div>
  </header>
  <main class="container">
    <section class="stats">
      <div class="stat-card"><div class="stat-label">Emails Processed</div><div class="stat-val" id="stat-total">24</div></div>
      <div class="stat-card"><div class="stat-label">Approval / Escalation</div><div class="stat-val" id="stat-escalated">__ESCALATED__</div></div>
      <div class="stat-card"><div class="stat-label">PII Redacted</div><div class="stat-val" id="stat-pii">__PII__</div></div>
      <div class="stat-card"><div class="stat-label">Duplicate Thread Emails</div><div class="stat-val" id="stat-dup">__DUP__</div></div>
    </section>

    <section class="try-box">
      <h2 style="margin:0 0 0.5rem; font-size:1.05rem;">Test Live Triage (Draft-Only, No Email Sent)</h2>
      <form class="try-form" id="triage-form">
        <input id="try-subject" type="text" placeholder="Subject (e.g. Where is my technician?)" required />
        <textarea id="try-body" rows="2" placeholder="Body (e.g. SR-40087 status please / Aadhaar test)" required></textarea>
        <div><button type="submit">Run Triage Preview</button></div>
      </form>
      <div id="try-output" class="box hidden"></div>
    </section>

    <section class="controls">
      <label>Filter by Risk:
        <select id="filter-risk">
          <option value="all">All Risks</option>
          <option value="critical">Critical</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>
      </label>
      <label>Filter by Category:
        <select id="filter-cat">
          <option value="all">All Categories</option>
        </select>
      </label>
      <a href="/api/results" style="color:#38bdf8; margin-left:auto; font-size:0.9rem;">View JSON API (/api/results)</a>
    </section>

    <section class="grid" id="cards"></section>
  </main>
  <script>
    const RECORDS = __RECORDS_JSON__;
    const catSelect = document.getElementById('filter-cat');
    [...new Set(RECORDS.map(r => r.category))].sort().forEach(c => {
      const opt = document.createElement('option');
      opt.value = c;
      opt.textContent = c;
      catSelect.appendChild(opt);
    });

    function esc(s) {
      return String(s ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
    }

    function render() {
      const rf = document.getElementById('filter-risk').value;
      const cf = catSelect.value;
      const host = document.getElementById('cards');
      const items = RECORDS.filter(r => (rf === 'all' || r.operational_risk === rf) && (cf === 'all' || r.category === cf));
      host.innerHTML = items.map(r => `
        <article class="card">
          <div class="card-head">
            <strong>${esc(r.email_id.toUpperCase())} &mdash; ${esc(r.subject)}</strong>
            <div class="badges">
              <span class="badge">${esc(r.category)}</span>
              <span class="badge">conf: ${esc(r.classification_confidence)} (${esc(r.classification_confidence_score)})</span>
              <span class="badge risk-${esc(r.operational_risk)}">risk: ${esc(r.operational_risk)} | urgency: ${esc(r.urgency)}</span>
              <span class="badge">${esc(r.recommended_action)}</span>
            </div>
          </div>
          <div class="meta">
            Ticket: <strong>${esc(r.ticket_id || 'None')}</strong> (${esc(r.ticket_match_status)})
            ${r.ticket_status ? `| Status: <strong>${esc(r.ticket_status)}</strong>` : ''}
            ${r.ticket_visit_date ? `| Date: ${esc(r.ticket_visit_date)} ${esc(r.ticket_slot || '')}` : ''}
            ${r.is_duplicate_thread ? `| Thread: ${esc(r.duplicate_thread.join(', '))}` : ''}
            ${r.sensitive_data_detected ? `| <strong style="color:#fca5a5;">PII Redacted</strong>` : ''}
          </div>
          <div class="box"><div class="box-label">Customer Message (Redacted)</div>${esc(r.source_body_redacted)}</div>
          <div class="box"><div class="box-label">Grounded Response Draft (Human Approval Required: ${r.human_approval_required})</div>${esc(r.response_draft)}</div>
          ${r.escalation_reasons.length ? `<div class="meta" style="margin-top:0.5rem;">Escalation Reasons: ${esc(r.escalation_reasons.join('; '))}</div>` : ''}
        </article>
      `).join('');
    }

    document.getElementById('filter-risk').addEventListener('change', render);
    catSelect.addEventListener('change', render);
    render();

    document.getElementById('triage-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const out = document.getElementById('try-output');
      out.classList.remove('hidden');
      out.textContent = 'Running triage...';
      try {
        const res = await fetch('/api/triage', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            subject: document.getElementById('try-subject').value,
            body: document.getElementById('try-body').value
          })
        });
        const data = await res.json();
        out.innerHTML = `<div class="box-label">Triage Result (${esc(data.category)} | risk: ${esc(data.operational_risk)} | action: ${esc(data.recommended_action)})</div>
          <div><strong>Redacted Body:</strong> ${esc(data.source_body_redacted)}</div>
          <div style="margin-top:0.35rem;"><strong>Draft:</strong> ${esc(data.response_draft)}</div>`;
      } catch (err) {
        out.textContent = 'Error running triage preview.';
      }
    });
  </script>
</body>
</html>
"""


def _json_response(
    start_response: Callable[..., Any],
    status: str,
    payload: Any,
) -> list[bytes]:
    body = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    start_response(
        status,
        [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
        ],
    )
    return [body]


def _html_response(
    start_response: Callable[..., Any],
    status: str,
    html: str,
) -> list[bytes]:
    body = html.encode("utf-8")
    start_response(
        status,
        [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Content-Length", str(len(body))),
        ],
    )
    return [body]


def create_wsgi_app(dataset_path: str | Path) -> Callable[..., list[bytes]]:
    """Create a PEP 3333 WSGI application backed by the validated dataset."""
    resolved_path = Path(dataset_path)

    def wsgi_app(environ: dict[str, Any], start_response: Callable[..., Any]) -> list[bytes]:
        setup_testing_defaults(environ)
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "/") or "/"

        try:
            dataset = load_dataset(resolved_path)
        except (FileNotFoundError, DataValidationError, OSError) as exc:
            return _json_response(
                start_response,
                "500 Internal Server Error",
                {"error": safe_error_message(str(exc))},
            )

        if method == "GET" and path == "/api/health":
            return _json_response(
                start_response,
                "200 OK",
                {
                    "status": "ok",
                    "auto_send_allowed": False,
                    "emails_count": len(dataset["inbox"]),
                    "tickets_count": len(dataset["open_tickets_export"]["tickets"]),
                },
            )

        if method == "GET" and path == "/api/results":
            results = process_inbox(dataset)
            return _json_response(start_response, "200 OK", results)

        if method == "POST" and path == "/api/triage":
            try:
                content_length = int(environ.get("CONTENT_LENGTH") or 0)
            except ValueError:
                return _json_response(
                    start_response,
                    "400 Bad Request",
                    {"error": "Invalid Content-Length header."},
                )

            raw_bytes = environ["wsgi.input"].read(content_length) if content_length > 0 else b""
            try:
                payload = json.loads(raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return _json_response(
                    start_response,
                    "400 Bad Request",
                    {"error": "Request body must be valid JSON."},
                )

            if not isinstance(payload, dict):
                return _json_response(
                    start_response,
                    "400 Bad Request",
                    {"error": "JSON payload must be an object."},
                )

            subject = payload.get("subject")
            body_text = payload.get("body")
            if not isinstance(subject, str) or not isinstance(body_text, str):
                return _json_response(
                    start_response,
                    "400 Bad Request",
                    {"error": "Both 'subject' and 'body' strings are required."},
                )

            single_dataset = {
                "inbox": [
                    {
                        "id": "preview-01",
                        "received": "2026-12-11T00:00:00+05:30",
                        "subject": subject,
                        "body": body_text,
                    }
                ],
                "open_tickets_export": dataset["open_tickets_export"],
            }
            record = process_inbox(single_dataset)[0]
            if contains_raw_aadhaar(json.dumps(record, ensure_ascii=False)):
                return _json_response(
                    start_response,
                    "500 Internal Server Error",
                    {"error": "Privacy guard blocked unmasked sensitive output."},
                )
            return _json_response(start_response, "200 OK", record)

        if method == "GET" and path in ("/", "/index.html"):
            results = process_inbox(dataset)
            escalated = sum(1 for r in results if r["human_approval_required"])
            pii_count = sum(1 for r in results if r["sensitive_data_detected"])
            dup_count = sum(1 for r in results if r["is_duplicate_thread"])
            safe_json = json.dumps(results, ensure_ascii=False).replace("</", "<\\/")
            html = (
                _HTML_PAGE.replace("__ESCALATED__", escape(str(escalated)))
                .replace("__PII__", escape(str(pii_count)))
                .replace("__DUP__", escape(str(dup_count)))
                .replace("__RECORDS_JSON__", safe_json)
            )
            return _html_response(start_response, "200 OK", html)

        return _json_response(
            start_response,
            "404 Not Found",
            {"error": f"Route not found: {method} {path}"},
        )

    return wsgi_app
