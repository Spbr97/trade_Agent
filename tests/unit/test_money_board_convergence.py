"""money_board: the convergence trial's paper calls in rupees; the trial's own report judges it."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pandas as pd
import pytest

from tradedesk import earnings_drift as ed
from tradedesk import money_board as mb

DAYS = [date(2026, 11, 11), date(2026, 11, 12), date(2026, 11, 13), date(2026, 11, 16)]
NIFTY = pd.Series([100.0, 100.0, 101.0, 102.0], index=DAYS)


def call(i: int, entry_on: str = "2026-11-12") -> dict[str, Any]:
    return {"event": "call", "key": f"K{i}", "code": f"NSE_{i}", "entry_on": entry_on,
            "entry": 200.0, "kinds": ["both_up", "fund_bulk"]}  # fmt: skip


def closed(i: int, net: float) -> dict[str, Any]:
    return {"event": "closed", "key": f"K{i}", "exit_on": "2026-11-13", "exit": 210.0, "net": net}


def row(ledger: list[dict[str, Any]], report: dict[str, Any] | None = None) -> dict[str, Any]:
    board = mb.build([], [], {"NSE_0": 220.0, "NSE_1": 220.0}, NIFTY, DAYS[-1],
                     datetime(2026, 11, 16, 21, 10), (), ledger, report)  # fmt: skip
    return {r["name"]: r for r in board["rows"]}["Convergence"]


def test_open_calls_count_at_the_latest_close_after_charges() -> None:
    got = row([call(0)])
    assert got["rupees"] == pytest.approx((0.10 - ed.HISTORY["round_trip"]) * 10_000)
    assert (got["closed"], got["open"]) == (0, 1)
    assert got["nifty_per_lakh"] == pytest.approx(0.02 * 100_000)
    assert got["verdict"] == "Too early: 0 of 30 paper calls closed"


def test_a_closed_call_counts_its_own_net_result() -> None:
    got = row([call(0), call(1), closed(0, -0.05)])
    assert got["loss_inr"] == pytest.approx(-500) and got["closed"] == 1 and got["open"] == 1


def test_rs_one_lakh_holds_ten_calls() -> None:
    got = row([call(i) for i in range(12)])
    assert got["open"] == 10 and "2 skipped with every slot full" in got["note"]


def test_only_the_trials_own_report_can_say_it_passed() -> None:
    ledger = [r for i in range(31) for r in (call(i), closed(i, 0.10))]
    assert row(ledger)["verdict"] == "Not passing its bar: 31 paper calls closed"
    passed = {"repeat": {"status": "passed", "holds": True}}
    assert row(ledger, passed)["verdict"] == "Bar PASSED: a proposal, not an order"
    passed["repeat"]["holds"] = False
    assert "slipped" in row(ledger, passed)["verdict"]


def test_no_row_before_the_first_call() -> None:
    board = mb.build([], [], {}, NIFTY, DAYS[-1], datetime(2026, 11, 16, 21, 10))
    assert "Convergence" not in [r["name"] for r in board["rows"]]
