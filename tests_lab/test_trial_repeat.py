"""A day trade's first pass counts only after one repeat on later trades; a slow trial's at once."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from tradedesk_lab import trial_repeat as tr

START = date(2027, 1, 4)  # a Monday


def _days(n: int, first: date = START) -> list[date]:
    out, day = [], first
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def _trades(days: list[date], leads: list[float]) -> list[dict[str, Any]]:
    return [{"day": str(d), "net": x, "excess": x} for d, x in zip(days, leads, strict=True)]


def _five_trades(rows: list[Any]) -> bool:
    """Stands in for a trial's own bar: met from the fifth trade on."""

    return len(rows) >= 5


GOOD = [0.01, 0.02] * 10
BAD = [-0.01, 0.01] * 10


def test_nothing_is_said_until_the_trial_first_meets_its_own_bar() -> None:
    days = _days(4)
    assert tr.day_trades(_trades(days, [0.01] * 4), _five_trades, days[-1]) == {}


def test_only_trades_after_the_first_pass_count_towards_the_repeat() -> None:
    days = _days(12)
    got = tr.day_trades(_trades(days, [0.01] * 12), _five_trades, days[-1])
    assert got == {"status": "repeating", "passed_on": str(days[4]), "fresh": 7, "needed": 20}


def test_a_full_fresh_block_that_makes_money_confirms_the_trial() -> None:
    days = _days(26)
    rows = _trades(days[:25], [-0.05] * 5 + GOOD)  # what came before the pass is not re-counted
    assert tr.day_trades(rows, _five_trades, days[24])["status"] == "repeating"  # day not over
    got = tr.day_trades(rows, _five_trades, days[25])
    assert got["status"] == "confirmed" and got["trades"] == 20
    assert got["mean_net"] > 0 and got["t_excess"] >= 1.0


def test_a_block_that_does_not_repeat_is_final_whatever_comes_later() -> None:
    days = _days(45)
    rows = _trades(days, [0.01] * 5 + BAD + GOOD)
    assert tr.day_trades(rows, _five_trades, days[44])["status"] == "did not repeat"


def test_a_thin_lead_does_not_repeat() -> None:
    days = _days(26)
    thin = [0.0101, -0.0099] * 10  # above zero on average, but a t far under 1
    got = tr.day_trades(_trades(days[:25], [0.01] * 5 + thin), _five_trades, days[25])
    assert got["status"] == "did not repeat" and 0 < got["t_excess"] < 1


def _call(week: int, lead: float, *, open_: bool = False) -> dict[str, Any]:
    entry = START + timedelta(weeks=week)
    call = {"key": f"C{week}", "entry_on": str(entry)}
    if open_:
        return call
    return {**call, "exit_on": str(entry + timedelta(days=28)), "net": lead, "excess": lead}


def test_a_slow_trial_passes_the_first_night_enough_of_its_calls_have_closed() -> None:
    closed = [_call(w, 0.01) for w in range(4)]
    waiting = [_call(w, 0.0, open_=True) for w in range(4, 9)]
    assert tr.held_calls([*closed, *waiting], _five_trades) == {}
    night = str(START + timedelta(weeks=4, days=28))
    got = tr.held_calls([*closed, _call(4, 0.01), *waiting[1:]], _five_trades)
    assert got == {"status": "passed", "passed_on": night, "holds": True}


def test_a_slow_trial_that_slips_back_under_its_bar_says_so() -> None:
    def making_money(rows: list[Any]) -> bool:
        return len(rows) >= 5 and sum(r["net"] for r in rows) > 0

    rows = [_call(w, 0.01) for w in range(5)] + [_call(5, -0.2)]
    got = tr.held_calls(rows, making_money)
    assert got["status"] == "passed" and got["holds"] is False
