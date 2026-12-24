import json
from datetime import date, datetime, timedelta

import pytest

from tradedesk.broker.indstocks.models import IST
from tradedesk.data import results_calendar as rc
from tradedesk.data.models import ResultsEvent
from tradedesk.data.results_calendar import parse_nse_board_meetings_json


def _row(symbol: str, when: str, purpose: str, desc: str = "") -> dict[str, str]:
    return {"bm_symbol": symbol, "bm_date": when, "bm_purpose": purpose, "bm_desc": desc}


def test_intimation_rows_about_results_are_kept_and_normalised() -> None:
    rows = [
        _row("WIPRO", "15-Oct-2026", "Board Meeting Intimation",
             "to consider the Unaudited Financial results for the quarter"),
        _row("WIPRO", "15-Oct-2026", "Financial Results"),
        _row("XYZ", "16-Oct-2026", "Fund Raising"),
        _row("ABC", "17-Oct-2026", "Board Meeting Intimation", "to consider a buyback"),
        _row("", "17-Oct-2026", "Financial Results"),
    ]
    events = parse_nse_board_meetings_json(rows)
    assert [(e.symbol, e.event_date, e.purpose) for e in events] == [
        ("WIPRO", date(2026, 10, 15), "Financial Results")
    ]
    assert events[0].source == "nse-api"


def _at(day: str, clock: str = "07:31") -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}:00+05:30")


@pytest.mark.parametrize(("day", "season"), [
    ("2027-01-10", False), ("2027-01-11", True), ("2027-02-15", True), ("2027-02-16", False),
    ("2027-04-11", True), ("2027-05-31", True), ("2027-06-01", False), ("2027-08-15", True),
    ("2027-12-25", False),
])  # fmt: skip
def test_results_season_runs_from_day_11_to_the_filing_deadline(day: str, season: bool) -> None:
    assert rc.in_results_season(date.fromisoformat(day)) is season


def test_a_good_read_counts_each_company_once_from_today_on() -> None:
    def event(symbol: str, day: int) -> ResultsEvent:
        return ResultsEvent(symbol=symbol, event_date=date(2027, 1, day), purpose="r", source="s")

    read = rc.last_read([event("A", 18), event("A", 18), event("B", 18), event("C", 14)],
                        _at("2027-01-15"))  # fmt: skip
    assert read["companies"] == {"2027-01-18": 2} and read["read_at"].startswith("2027-01-15")


def test_the_season_alarm_speaks_only_when_dates_are_old_or_empty() -> None:
    holidays = {date(2027, 1, 26)}
    good = {"read_at": _at("2027-01-22").isoformat(), "companies": {"2027-01-25": 30}}
    assert rc.season_alarm(good, _at("2027-01-22", "07:32"), holidays) is None
    old = rc.season_alarm(good, _at("2027-01-25", "07:31"), holidays)  # Monday's read failed
    assert old is not None and "last answered on Fri 22 Jan at 07:31" in old
    assert "no good read" in (rc.season_alarm({}, _at("2027-01-22"), holidays) or "")
    assert rc.season_alarm({}, _at("2027-03-01"), holidays) is None  # outside the season


def test_the_next_three_sessions_skip_a_holiday() -> None:
    read = {"read_at": _at("2027-01-22").isoformat(), "companies": {"2027-01-28": 40}}
    now = _at("2027-01-22", "07:32")
    assert "Wed 27 Jan" in (rc.season_alarm(read, now, set()) or "")
    beyond = {**read, "companies": {"2027-01-27": 5}}
    assert rc.season_alarm(beyond, now, {date(2027, 1, 26)}) is None  # Mon 25, Wed 27, Thu 28


def test_refreshing_the_calendar_leaves_a_note_of_the_read(tmp_path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from tradedesk.cli import app

    soon = datetime.now(IST).date() + timedelta(days=3)
    event = ResultsEvent(symbol="A", event_date=soon, purpose="Financial Results", source="t")
    monkeypatch.setattr(rc, "fetch_nse_board_meetings", lambda *_: [event])
    db = tmp_path / "data" / "t.duckdb"
    db.parent.mkdir()
    done = CliRunner().invoke(app, ["data", "refresh-results", "--db", str(db)])
    assert done.exit_code == 0, done.output
    note = json.loads((db.parent / rc.LAST_READ).read_text(encoding="utf-8"))
    assert note["companies"] == {soon.isoformat(): 1}
