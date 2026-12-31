"""CLI and WSGI entrypoint for InboxPilot AI."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
from wsgiref.simple_server import make_server

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.pipeline import OutputWriteError, run_pipeline
from src.privacy import safe_error_message
from src.ticket_matcher import DataValidationError
from src.web import create_wsgi_app

DEFAULT_INPUT = BASE_DIR / "data" / "client-inbox.json"
DEFAULT_OUTPUT_DIR = BASE_DIR / "output"

# Top-level WSGI entrypoint exported for Vercel Python runtime.
app = create_wsgi_app(os.environ.get("INBOXPILOT_INPUT_PATH", str(DEFAULT_INPUT)))
application = app


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="InboxPilot AI - Human-in-the-Loop Customer Support Triage & Draft Generator"
    )
    parser.add_argument(
        "-i",
        "--input",
        default=os.environ.get("INBOXPILOT_INPUT_PATH", str(DEFAULT_INPUT)),
        help="Path to the input JSON dataset (default: data/client-inbox.json).",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        default=os.environ.get("INBOXPILOT_OUTPUT_DIR", str(DEFAULT_OUTPUT_DIR)),
        help="Directory where JSON and CSV reports will be written (default: output).",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Start the local read-only HITL review web dashboard instead of running batch export.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host for --serve mode (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port for --serve mode (default: 8000).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.serve:
        wsgi_app = create_wsgi_app(args.input)
        print(f"Serving InboxPilot AI HITL Review Dashboard on http://{args.host}:{args.port}")
        with make_server(args.host, args.port, wsgi_app) as server:
            server.serve_forever()
        return 0

    try:
        results, json_path, csv_path = run_pipeline(args.input, args.output_dir)
    except (FileNotFoundError, DataValidationError, OutputWriteError, OSError) as exc:
        print(f"ERROR: {safe_error_message(str(exc))}", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - defensive boundary
        print(f"UNEXPECTED ERROR: {safe_error_message(str(exc))}", file=sys.stderr)
        return 1

    escalated_count = sum(1 for r in results if r["human_approval_required"])
    sensitive_count = sum(1 for r in results if r["sensitive_data_detected"])
    duplicate_count = sum(1 for r in results if r["is_duplicate_thread"])

    print(
        f"InboxPilot AI completed: {len(results)} emails processed | "
        f"human_approval_required={escalated_count} | "
        f"sensitive_data_redacted={sensitive_count} | "
        f"duplicate_thread_emails={duplicate_count} | "
        f"auto_send_allowed=False"
    )
    print(f"JSON report: {json_path}")
    print(f"CSV report:  {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
