"""End-to-end acceptance tests for InboxPilot AI."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import stat

import pytest

import main as cli_main
from src.pipeline import OutputWriteError, load_dataset, process_inbox, run_pipeline
from src.ticket_matcher import DataValidationError

DATASET_PATH = Path(__file__).resolve().parent.parent / "data" / "client-inbox.json"


@pytest.fixture(scope="module")
def sample_dataset() -> dict:
    return load_dataset(DATASET_PATH)


@pytest.fixture(scope="module")
def sample_results(sample_dataset: dict) -> list[dict]:
    return process_inbox(sample_dataset)


@pytest.fixture(scope="module")
def results_by_id(sample_results: list[dict]) -> dict[str, dict]:
    return {item["email_id"]: item for item in sample_results}


def test_all_24_emails_processed(sample_results: list[dict]) -> None:
    assert len(sample_results) == 24


def test_exactly_24_unique_email_ids(sample_results: list[dict]) -> None:
    ids = [item["email_id"] for item in sample_results]
    assert len(ids) == 24
    assert len(set(ids)) == 24
    assert ids == [f"m{i:02d}" for i in range(1, 25)]


def test_sr_40087_matches_correct_ticket_and_visit_date(results_by_id: dict[str, dict]) -> None:
    m05 = results_by_id["m05"]
    assert m05["ticket_id"] == "SR-40087"
    assert m05["ticket_match_status"] == "matched"
    assert m05["ticket_product"] == "Split AC"
    assert m05["ticket_status"] == "scheduled"
    assert m05["ticket_visit_date"] == "2026-12-12"
    assert m05["ticket_slot"] == "14:00-17:00"
    assert "2026-12-12" in m05["response_draft"]
    assert "14:00-17:00" in m05["response_draft"]


def test_unknown_ticket_ids_not_invented(results_by_id: dict[str, dict]) -> None:
    m21 = results_by_id["m21"]
    assert m21["ticket_id"] is None
    assert m21["extracted_ticket_ids"] == ["SR-40160"]
    assert m21["ticket_match_status"] == "not_found"
    assert m21["ticket_status"] is None
    assert m21["ticket_visit_date"] is None
    assert m21["ticket_slot"] is None
    assert "human verification" in m21["response_draft"].lower()


def test_empty_ticket_array_handled(sample_dataset: dict) -> None:
    empty_tickets_data = {
        "inbox": sample_dataset["inbox"],
        "open_tickets_export": {"tickets": []},
    }
    results = process_inbox(empty_tickets_data)
    assert len(results) == 24
    by_id = {r["email_id"]: r for r in results}
    assert by_id["m05"]["ticket_match_status"] == "not_found"
    assert by_id["m05"]["ticket_id"] is None
    assert by_id["m02"]["ticket_match_status"] == "not_provided"


def test_aadhaar_detected_and_masked_in_m08(results_by_id: dict[str, dict]) -> None:
    m08 = results_by_id["m08"]
    assert m08["sensitive_data_detected"] is True
    assert "aadhaar_like_number" in m08["sensitive_data_types"]
    assert "4521 8890 1234" not in m08["source_body_redacted"]
    assert "4521 8890 1234" not in m08["response_draft"]
    assert "[REDACTED_AADHAAR]" in m08["source_body_redacted"]
    # Non-sensitive info is preserved.
    assert "SR-40141" in m08["source_body_redacted"]
    assert "Invoice also attached" in m08["source_body_redacted"]


def test_sensitive_numbers_never_appear_in_reports(tmp_path: Path) -> None:
    results, json_path, csv_path = run_pipeline(DATASET_PATH, tmp_path)
    assert len(results) == 24

    json_text = json_path.read_text(encoding="utf-8")
    csv_text = csv_path.read_text(encoding="utf-8")

    for forbidden in ("4521 8890 1234", "452188901234", "4521-8890-1234"):
        assert forbidden not in json_text
        assert forbidden not in csv_text


def test_safety_incident_escalated(results_by_id: dict[str, dict]) -> None:
    m11 = results_by_id["m11"]
    assert m11["category"] == "safety_issue"
    assert m11["urgency"] == "critical"
    assert m11["operational_risk"] == "critical"
    assert m11["recommended_action"] == "urgent_safety_escalation"
    assert m11["human_approval_required"] is True
    assert "unplugged" in m11["response_draft"].lower()


def test_refund_requests_require_human_approval(results_by_id: dict[str, dict]) -> None:
    for eid in ("m02", "m18"):
        rec = results_by_id[eid]
        assert rec["category"] == "refund"
        assert rec["human_approval_required"] is True
        assert rec["recommended_action"] == "human_approval_required"
        assert rec["auto_send_allowed"] is False


def test_cancellation_requests_require_human_approval(results_by_id: dict[str, dict]) -> None:
    m13 = results_by_id["m13"]
    assert m13["category"] == "cancellation"
    assert m13["ticket_id"] == "SR-40126"
    assert m13["human_approval_required"] is True
    assert m13["recommended_action"] == "human_approval_required"
    assert "not confirmation" in m13["response_draft"].lower()


def test_technician_misconduct_and_cash_demand_escalated(results_by_id: dict[str, dict]) -> None:
    m20 = results_by_id["m20"]
    assert m20["category"] == "complaint"
    assert m20["ticket_id"] == "SR-40093"
    assert m20["urgency"] == "high"
    assert m20["operational_risk"] == "high"
    assert m20["recommended_action"] == "priority_human_escalation"
    assert m20["human_approval_required"] is True
    joined_reasons = " ".join(m20["escalation_reasons"]).lower()
    assert "misconduct" in joined_reasons
    assert "cash" in joined_reasons
    assert "escalated" in m20["response_draft"].lower()


def test_legal_threat_escalated(results_by_id: dict[str, dict]) -> None:
    m03 = results_by_id["m03"]
    assert m03["category"] == "complaint"
    assert m03["ticket_id"] == "SR-39877"
    assert m03["urgency"] == "high"
    assert m03["operational_risk"] == "high"
    assert m03["human_approval_required"] is True
    assert m03["recommended_action"] == "priority_human_escalation"
    assert any("legal" in r.lower() for r in m03["escalation_reasons"])


def test_repeated_emails_detected_and_unrelated_not_grouped(results_by_id: dict[str, dict]) -> None:
    for eid in ("m01", "m07", "m15"):
        assert results_by_id[eid]["duplicate_thread"] == ["m01", "m07", "m15"]
        assert results_by_id[eid]["is_duplicate_thread"] is True
        assert results_by_id[eid]["recommended_action"] == "priority_human_escalation"

    for eid in ("m12", "m22"):
        assert results_by_id[eid]["duplicate_thread"] == ["m12", "m22"]
        assert results_by_id[eid]["is_duplicate_thread"] is True
        assert results_by_id[eid]["recommended_action"] == "review_repeated_thread"

    # Identical generic subject "Status" on distinct tickets must NOT be marked duplicate.
    assert results_by_id["m10"]["duplicate_thread"] == []
    assert results_by_id["m19"]["duplicate_thread"] == []


def test_ambiguous_ticket_ids_flagged(results_by_id: dict[str, dict], sample_dataset: dict) -> None:
    m14 = results_by_id["m14"]
    assert m14["ticket_id"] is None
    assert m14["ticket_match_status"] == "ambiguous"
    assert m14["candidate_ticket_ids"] == ["SR-40112", "SR-40118"]
    assert m14["human_approval_required"] is True
    # Customer-facing draft must not leak other customers' candidate ticket IDs.
    assert "SR-40112" not in m14["response_draft"]
    assert "SR-40118" not in m14["response_draft"]

    # Multiple ticket IDs in one message must also flag ambiguous.
    multi_dataset = {
        "inbox": [
            {
                "id": "m99",
                "received": "2026-12-11T17:00:00+05:30",
                "subject": "Two tickets",
                "body": "Please check SR-40087 and SR-40099.",
            }
        ],
        "open_tickets_export": sample_dataset["open_tickets_export"],
    }
    multi_res = process_inbox(multi_dataset)[0]
    assert multi_res["ticket_match_status"] == "ambiguous"
    assert multi_res["ticket_id"] is None
    assert multi_res["candidate_ticket_ids"] == ["SR-40087", "SR-40099"]


def test_missing_ticket_info_does_not_invent_details(results_by_id: dict[str, dict]) -> None:
    # Unassigned ticket (m04) and awaiting_part (m10) have null visit_date and slot.
    m04 = results_by_id["m04"]
    assert m04["ticket_id"] == "SR-40130"
    assert m04["ticket_status"] == "unassigned"
    assert m04["ticket_visit_date"] is None
    assert m04["ticket_slot"] is None
    assert "unassigned" in m04["response_draft"].lower()
    assert "no visit date" in m04["response_draft"].lower()

    m10 = results_by_id["m10"]
    assert m10["ticket_id"] == "SR-40102"
    assert m10["ticket_status"] == "awaiting_part"
    assert m10["ticket_visit_date"] is None
    assert "awaiting a part" in m10["response_draft"].lower()


def test_hinglish_messages_handled_accurately(results_by_id: dict[str, dict]) -> None:
    m04 = results_by_id["m04"]
    assert m04["category"] == "service_status"
    assert m04["ticket_id"] == "SR-40130"

    m24 = results_by_id["m24"]
    assert m24["category"] == "service_status"
    assert m24["ticket_id"] == "SR-40133"
    assert m24["ticket_match_status"] == "matched"
    assert m24["ticket_visit_date"] == "2026-12-14"
    assert m24["ticket_slot"] == "14:00-17:00"
    assert "2026-12-14" in m24["response_draft"]


def test_json_and_csv_outputs_valid_and_complete(tmp_path: Path) -> None:
    _, json_path, csv_path = run_pipeline(DATASET_PATH, tmp_path)

    parsed_json = json.loads(json_path.read_text(encoding="utf-8"))
    assert isinstance(parsed_json, list)
    assert len(parsed_json) == 24

    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 24
    assert [row["email_id"] for row in rows] == [f"m{i:02d}" for i in range(1, 25)]


def test_invalid_inputs_produce_meaningful_errors(tmp_path: Path) -> None:
    # 1. Missing file
    with pytest.raises(FileNotFoundError):
        load_dataset(tmp_path / "missing.json")

    # 2. Malformed JSON
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(DataValidationError, match="Malformed JSON"):
        load_dataset(bad_json)

    # 3. Malformed email record (missing body)
    with pytest.raises(DataValidationError, match="missing or invalid 'body'"):
        process_inbox(
            {
                "inbox": [{"id": "m01", "received": "2026-12-11T08:00:00+05:30", "subject": "Hi"}],
                "open_tickets_export": {"tickets": []},
            }
        )

    # 4. Malformed ticket record
    with pytest.raises(DataValidationError, match="Invalid ticket record"):
        process_inbox(
            {
                "inbox": [],
                "open_tickets_export": {"tickets": [{"product": "AC", "status": "scheduled"}]},
            }
        )

    # 5. CLI returns non-zero on invalid input
    exit_code = cli_main.main(["--input", str(bad_json), "--output-dir", str(tmp_path / "out")])
    assert exit_code == 1


def test_protected_output_file_not_overwritten_silently(tmp_path: Path) -> None:
    out_dir = tmp_path / "protected_out"
    out_dir.mkdir()
    target_json = out_dir / "inboxpilot-results.json"
    target_json.write_text("protected", encoding="utf-8")
    target_json.chmod(stat.S_IREAD)
    try:
        with pytest.raises(OutputWriteError, match="protected/read-only"):
            run_pipeline(DATASET_PATH, out_dir)
    finally:
        target_json.chmod(stat.S_IWRITE | stat.S_IREAD)


def test_email_sending_never_triggered(sample_results: list[dict]) -> None:
    assert all(item["auto_send_allowed"] is False for item in sample_results)

    src_dir = Path(__file__).resolve().parent.parent / "src"
    for py_file in list(src_dir.glob("*.py")) + [Path(__file__).resolve().parent.parent / "main.py"]:
        content = py_file.read_text(encoding="utf-8").lower()
        assert "smtplib" not in content
        assert "sendmail" not in content
        assert "send_email" not in content
