from __future__ import annotations

import importlib.util
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from tradedesk.data.models import ResultsEvent
from tradedesk.data.results_calendar import parse_nse_board_meetings_csv

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "push_results", ROOT / "deploy" / "laptop" / "push_results.py"
)
assert _spec and _spec.loader
push = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(push)

NOW = datetime(2026, 12, 14, 2, 10, tzinfo=UTC)


def _events() -> list[ResultsEvent]:
    return [
        ResultsEvent(
            symbol="TCS", event_date=date(2027, 1, 9), purpose="Financial Results", source="nse-api"
        ),
        ResultsEvent(symbol="M&M", event_date=date(2027, 2, 5), purpose="", source="nse-api"),
    ]


def test_the_csv_reads_back_as_the_same_results_events() -> None:
    back = parse_nse_board_meetings_csv(push.to_csv(_events()))
    assert [(e.symbol, e.event_date, e.purpose) for e in back] == [
        ("TCS", date(2027, 1, 9), "Financial Results"),
        ("M&M", date(2027, 2, 5), "Financial Results"),
    ]


def test_push_pipes_the_csv_and_imports_it_on_the_server() -> None:
    seen: dict[str, object] = {}

    def run(args, **kw):  # noqa: ANN001, ANN003 - stands in for subprocess.run
        seen.update(args=args, input=kw["input"])
        return subprocess.CompletedProcess(args, 0, "2 results events stored\n", "")

    assert push.push("SYMBOL,PURPOSE\n", run) == "2 results events stored"
    assert seen["input"] == "SYMBOL,PURPOSE\n"
    command = seen["args"][-1]
    assert "tradedesk-cli data import-results" in command and "rm -f" in command
    assert "BatchMode=yes" in seen["args"]


def test_a_failed_import_raises_with_the_servers_message() -> None:
    def run(args, **kw):  # noqa: ANN001, ANN003
        return subprocess.CompletedProcess(args, 1, "", "IO Error: Could not set lock")

    with pytest.raises(RuntimeError, match="Could not set lock"):
        push.push("x", run)


def test_one_failure_waits_two_in_a_row_alert_once_then_recovery_is_told() -> None:
    state, msg = push.step({"last_ok": "2026-12-12T02:10:00+00:00"}, "403", NOW)
    assert msg is None and state["fails"] == 1
    state, msg = push.step(state, "403", NOW)
    assert msg and msg.startswith("RESULTS DATES NOT UPDATING|2 laptop pushes")
    state, msg = push.step(state, "403", NOW)
    assert msg is None and state["fails"] == 3
    state, msg = push.step(state, None, NOW)
    assert msg and msg.startswith("results dates flowing again")
    assert state == {"last_ok": NOW.isoformat(), "fails": 0}


def test_a_quiet_success_sends_nothing() -> None:
    state, msg = push.step({"fails": 1, "last_error": "timeout"}, None, NOW)
    assert msg is None and state["fails"] == 0
