"""Convergence with the vanished companies put back: the same rule, on every company of the time."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from tradedesk_lab import bhavcopy as bc
from tradedesk_lab import convergence_survivors as vs
from tradedesk_lab import drift_survivors as ds
from tradedesk_lab import new_listings as nl

DAYS = [date(2024, 1, 1) + timedelta(days=i) for i in range(120)]
BUY, STOP = 40, 70  # the second signal's entry, and the last session GONE trades
CHANGES = [("OLD", "TODAY", date(2024, 1, 3)), ("BEFORE", "GONE", date(2024, 1, 3))]


def saved(store: Path, day: date, rows: list[tuple[str, str, str]]) -> None:
    bc._write_day([
        {"day": day, "symbol": s, "series": series, "isin": isin, "open": 100.0, "high": 101.0,
         "low": 99.0, "close": 100.0, "prevclose": 100.0, "volume": 1e6, "turnover": 1e8}
        for s, series, isin in rows
    ], bc.day_path(day, store))  # fmt: skip


def test_only_companies_missing_today_are_read_under_their_latest_name(tmp_path: Path):
    listed = [("TODAY", "EQ", "INE1"), ("GONE", "BE", "INE2"), ("GOLD", "EQ", "INF3")]
    saved(tmp_path, date(2024, 1, 1), [("OLD", "EQ", "INE1"), ("BEFORE", "EQ", "INE2")])
    saved(tmp_path, date(2024, 1, 3), listed)
    saved(tmp_path, date(2027, 1, 4), listed)  # after the last day of the check
    rows = vs.vanished_rows(["TODAY"], CHANGES, tmp_path)
    assert rows["name"].tolist() == ["GONE", "GONE"]  # no renamed survivor, no fund
    assert rows["symbol"].tolist() == ["BEFORE", "GONE"]


def test_deals_and_filings_follow_the_company_to_its_latest_name():
    rows = [{"symbol": "OLD", "day": date(2024, 1, 2)}, {"symbol": "OLD", "day": date(2024, 2, 2)},
            {"symbol": "KEEP", "day": date(2024, 1, 2)}]  # fmt: skip
    assert [r["symbol"] for r in vs.renamed(rows, CHANGES, "day")] == ["TODAY", "OLD", "KEEP"]
    filed = [{"symbol": "OLD", "published": "2024-01-02T18:00:00+05:30"}]
    assert vs.renamed(filed, CHANGES, "published")[0]["symbol"] == "TODAY"
    assert rows[0]["symbol"] == "OLD"  # the caller's rows are left as they were


def flat(price: float, n: int = len(DAYS)) -> list[float]:
    return [price] * n


def study_panels() -> nl.Panels:
    """TODAY is liquid and never moves; ten small companies give the peers their five groups."""

    index = pd.Index(DAYS)
    names = ["TODAY", *(f"S{i}" for i in range(10))]
    price = pd.DataFrame({n: flat(100.0 + i) for i, n in enumerate(names)}, index=index)
    volume = pd.DataFrame({n: flat(1e6) for n in names}, index=index)
    return nl.Panels(price, price, price, volume)


def vanished() -> pd.DataFrame:
    """GONE rises from 100 to 120 on session 50 and trades last on session 70, at 90."""

    rows = []
    for i in range(STOP + 1):
        close = 100.0 if i < 50 else (120.0 if i < STOP else 90.0)
        rows.append({"day": pd.Timestamp(DAYS[i]), "symbol": "GONE", "name": "GONE",
                     "series": "EQ", "open": close, "high": close, "low": close, "close": close,
                     "prevclose": close, "volume": 1e6, "turnover": 1e8})  # fmt: skip
        rows.append({**rows[-1], "symbol": "TINY", "name": "TINY", "turnover": 1e6})
    return pd.DataFrame(rows)


def test_the_added_columns_line_up_and_carry_the_last_close():
    p, codes, traded = vs.with_vanished(study_panels(), vanished(), {})
    assert codes == {"GONE": ds.PREFIX + "GONE"}  # TINY never traded Rs 5 crore in a day
    for k in vs.FIELDS:
        assert list(getattr(p, k).columns) == list(p.close.columns)
        assert list(getattr(p, k).index) == DAYS
    gone = p.close[codes["GONE"]]
    assert gone.iloc[STOP] == gone.iloc[-1] == 90.0 and np.isnan(p.open[codes["GONE"]].iloc[-1])
    assert traded[codes["GONE"]].tolist() == [i <= STOP for i in range(len(DAYS))]


def evidence(symbol: str) -> tuple[list[Any], list[Any]]:
    """A fund's bulk buy on session 29, then both kinds of institution up on session 39."""

    deal = {"kind": "bulk", "day": DAYS[29], "symbol": symbol, "client": "A MUTUAL FUND",
            "side": "BUY", "value": 1e8}  # fmt: skip
    published = f"{DAYS[BUY - 1]}T11:00:00+05:30"
    stake = {"symbol": symbol, "inst": 20.0, "mf_holders": 5, "revised": False}
    stakes = [
        {**stake, "quarter": "2023-09-30", "published": "2023-10-15T11:00:00+05:30",
         "submitted": "2023-10-15", "fpi": 10.0, "mf": 5.0, "record_id": "1"},
        {**stake, "quarter": "2023-12-31", "published": published,
         "submitted": str(DAYS[BUY - 1]), "fpi": 11.0, "mf": 6.0, "record_id": "2"},
    ]
    return [deal], stakes


def test_a_vanished_companys_call_is_sold_at_its_last_traded_close():
    p, codes, _ = vs.with_vanished(study_panels(), vanished(), {})
    deals, stakes = evidence("GONE")
    assert vs.calls_of(study_panels(), {"TODAY": "TODAY"}, deals, stakes, []).empty  # as the study
    (call,) = vs.calls_of(p, {**codes, "TODAY": "TODAY"}, deals, stakes, []).to_dict("records")
    assert call["day"] == DAYS[BUY] and call["kinds"] == "both_up+fund_bulk"
    assert call["net"] == pytest.approx(90 / 100 - 1, abs=0.01)  # its charges are inside 1%
    # twelve liquid shares: eleven flat, GONE itself down 10%
    assert call["net"] - call["excess"] == pytest.approx(-0.10 / 12, abs=1e-9)


def test_later_calls_belong_to_the_forward_trial():
    p, codes, _ = vs.with_vanished(study_panels(), vanished(), {})
    deals, stakes = evidence("GONE")
    assert vs.calls_of(p, codes, deals, stakes, [], before=DAYS[BUY]).empty


def made(n: int, net: float, lead: float, first: int = 0) -> pd.DataFrame:
    """`n` calls, one a week, whose results swing two points around `net` and `lead`."""

    swing = [0.02 if i % 2 else -0.02 for i in range(n)]
    return pd.DataFrame({
        "code": [f"C{i}" for i in range(n)],
        "day": [date(2022, 1, 3) + timedelta(days=7 * (first + i)) for i in range(n)],
        "net": [net + s for s in swing], "excess": [lead + s for s in swing],
        "peer": [lead + s for s in swing], "days": 60, "kinds": "both_up+fund_bulk",
    })  # fmt: skip


def test_every_part_of_the_bar_can_fail_it():
    def failed(calls: pd.DataFrame) -> list[str]:
        return [name[0] for name, ok in vs.judge(calls)["parts"].items() if not ok]

    assert failed(made(72, 0.05, 0.05)) == []
    assert failed(made(72, -0.01, 0.05)) == ["1"]
    assert failed(made(72, 0.05, 0.0045)) == ["2"]  # t 1.9; halves of 36, so each swing cancels
    assert failed(made(72, 0.05, 0.0050)) == []  # t 2.1
    assert failed(pd.concat([made(36, 0.05, 0.10), made(36, 0.05, -0.01, first=36)])) == ["3"]
    assert vs.judge(made(0, 0, 0))["passed"] is False


def test_the_summary_holds_what_a_profit_estimate_needs():
    found = vs.summary(made(72, 0.05, 0.05))
    assert found["calls"] == 72 and found["mean_excess"] == pytest.approx(0.05)
    assert found["by_year"]["2022"]["calls"] == 52 and found["mean_net_without_best_five"] < 0.05
    assert vs.summary(made(0, 0, 0)) == {"calls": 0}
