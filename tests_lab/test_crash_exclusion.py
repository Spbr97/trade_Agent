"""crash_exclusion: flags are known at the signal close, and the bar names each failing part."""

from __future__ import annotations

import numpy as np
import pandas as pd
from tradedesk_lab import crash_exclusion as ce
from tradedesk_lab import drift_months as dm

DAYS = pd.bdate_range("2020-01-01", periods=12)


def _calls(rows: list[tuple[str, int, int, float]]) -> pd.DataFrame:
    return pd.DataFrame({
        "code": [r[0] for r in rows], "entry_i": [r[1] for r in rows],
        "exit_i": [r[2] for r in rows], "net": [r[3] for r in rows],
        "marked": [False] * len(rows),
        "exit_day": [DAYS[min(r[2], len(DAYS) - 1)] for r in rows],
    })  # fmt: skip


def test_trade_for_trade_needs_no_eq_row_that_day_and_lasts_the_window() -> None:
    rows = pd.DataFrame({
        "day": [DAYS[2], DAYS[2], DAYS[4], DAYS[5]], "name": ["JET", "JET", "JET", "TCS"],
        "series": ["EQ", "BE", "BE", "EQ"],
    })  # fmt: skip
    t2t = ce.trade_for_trade(rows, DAYS)
    assert not t2t.loc[DAYS[2], "JET"] and t2t.loc[DAYS[4], "JET"]
    assert not t2t["TCS"].any()
    held = ce.recently(t2t, window=3)
    assert held["JET"].tolist()[3:8] == [False, True, True, True, False]


def test_broken_compares_with_the_earlier_high_not_today() -> None:
    closes = pd.DataFrame({"A": [100.0] * 25 + [49.0, 60.0], "B": [100.0] * 25 + [51.0, 30.0]})
    flags = ce.broken(closes, window=30)
    assert flags["A"].tolist()[-2:] == [True, False] and flags["B"].tolist()[-2:] == [False, True]
    assert not flags.iloc[:25].to_numpy().any()


def test_flags_are_read_at_the_session_before_entry() -> None:
    calls = _calls([("NSE_1", 5, 8, -0.3), ("NSE_2", 5, 8, 0.05)])
    surv = pd.DataFrame(False, index=range(12), columns=["JET", "TCS"])
    surv.loc[4, "JET"] = True
    broke = pd.DataFrame(False, index=range(12), columns=["NSE_1", "NSE_2"])
    broke.loc[5, "NSE_2"] = True  # the entry session itself: too late to count
    got = ce.flag_calls(calls, surv, broke, {"NSE_1": "JET", "NSE_2": "TCS"})
    assert got["surveillance"].tolist() == [True, False]
    assert got["broken"].tolist() == [False, False]
    assert got["either"].tolist() == [True, False]


def test_the_bar_names_each_failing_part() -> None:
    base = {"rupees": 100.0, "first_half": 50.0, "second_half": 50.0, "worst_fall": 40.0,
            "worst_trade": -3000.0}  # fmt: skip
    good = {"rupees": 120.0, "first_half": 60.0, "second_half": 60.0, "worst_fall": 30.0,
            "worst_trade": -1500.0}  # fmt: skip
    assert ce.judge(-0.05, 0.03, good, base)["passed"]
    fails = ce.judge(0.01, 0.2, {**good, "second_half": 40.0, "worst_fall": 45.0}, base)["fails"]
    assert fails == [
        "flagged calls average +1.00%, not a loss",
        "not ahead in both halves",
        "a deeper worst fall",
        "marks 20% of calls, above 15%",
    ]


def test_study_skips_flagged_calls_and_proposes_the_flag_that_passes() -> None:
    rows = []
    for k in range(40):
        rows.append((f"S{k}", 2 + 3 * k, 4 + 3 * k, 0.03 if k % 4 else 0.01))
    rows.append(("CRASH", 30, 31, -0.35))
    rows.append(("CRASH2", 90, 91, -0.30))
    calls = _calls(rows).sort_values("entry_i", kind="stable").reset_index(drop=True)
    calls["exit_day"] = pd.Timestamp("2020-01-01") + pd.to_timedelta(calls["exit_i"], unit="D")
    calls["surveillance"] = calls["code"].str.startswith("CRASH")
    calls["broken"] = False
    calls["either"] = calls["surveillance"]
    out = ce.study(calls, shuffles=5, book=lambda c: dm.book(c, slots=2))
    sv = out["flags"]["surveillance"]
    assert sv["flagged_calls"] == 2 and sv["verdict"]["passed"]
    assert out["flags"]["broken"]["verdict"]["fails"][0].startswith("flagged calls average")
    assert out["proposed"] in ("surveillance", "either")
    assert np.isclose(sv["book"]["rupees"] - out["base_book"]["rupees"], 6_500, atol=2_000)
