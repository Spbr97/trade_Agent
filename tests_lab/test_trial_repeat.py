"""A trial's first pass counts only after one repeat on trades entered later."""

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


def test_held_calls_wait_for_every_call_of_the_block_to_close() -> None:
    # five closed by week 8 (entered in weeks 0-4): the fresh block is entered in weeks 9-20
    rows = [_call(w, 0.01 + 0.001 * (w % 3)) for w in range(20)]
    late = START + timedelta(weeks=40)
    waiting = tr.held_calls([*rows, _call(20, 0.0, open_=True)], _five_trades, late)
    assert waiting["passed_on"] == str(START + timedelta(weeks=4, days=28))
    assert waiting["status"] == "repeating" and waiting["fresh"] == 12
    done = tr.held_calls([*rows, _call(20, 0.01)], _five_trades, late)
    assert done["status"] == "confirmed" and done["trades"] == 12
