"""cash_buffer: money in the fund comes back late, calls without cash are missed, and the bar."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
from tradedesk_lab import cash_buffer as cb
from tradedesk_lab import drift_months as dm


def _calls(rows: list[tuple[str, int, int, float]]) -> pd.DataFrame:
    first = pd.Timestamp("2020-01-01")
    return pd.DataFrame({
        "code": [r[0] for r in rows], "entry_i": [r[1] for r in rows],
        "exit_i": [r[2] for r in rows], "net": [r[3] for r in rows],
        "marked": [False] * len(rows),
        "exit_day": [first + pd.Timedelta(days=r[2]) for r in rows],
    })  # fmt: skip


def _check_money_is_kept(calls: pd.DataFrame, got: dict, n: int) -> None:
    """Fund + calls held never exceed the ten slots."""

    held = cb.free_slots(calls.loc[got["taken"]], n)
    assert np.all(got["in_fund"] + (cb.SLOTS - held) <= cb.SLOTS + 1e-9)


def test_with_all_cash_kept_the_book_is_the_plain_book() -> None:
    calls = _calls([("A", 1, 4, 0.05), ("B", 1, 3, -0.02), ("A", 2, 5, 0.01), ("C", 6, 8, 0.03)])
    got = cb.simulate(calls, np.full(10, float(cb.SLOTS)), lag=2)
    assert got["taken"] == list(dm.book(calls).index)
    assert got["missed"] == [] and got["in_fund"].sum() == 0


def test_cash_in_the_fund_misses_a_call_until_it_comes_back() -> None:
    n = 12
    calls = _calls([("A", 3, 6, 0.04), ("B", 3, 6, 0.02)])
    got = cb.simulate(calls, np.full(n, 1.0), lag=2)
    # one slot of cash on hand: the first call is taken, the second is missed for cash
    assert got["taken"] == [0] and got["missed"] == [1]
    assert got["in_fund"][1] == 9.0  # invested the first evening, earning from session 1
    _check_money_is_kept(calls, got, n)


def test_a_redemption_is_usable_only_lag_sessions_later() -> None:
    n = 12
    calls = _calls([("A", 2, 4, 0.0), ("B", 3, 5, 0.0), ("C", 4, 6, 0.0)])
    got = cb.simulate(calls, np.full(n, 1.0), lag=2)
    # A takes the one slot of cash at session 2; that evening a slot is redeemed, usable at 4.
    assert got["redeemed"][2] == 1.0
    assert got["taken"] == [0, 2] and got["missed"] == [1]
    slow = cb.simulate(calls, np.full(n, 1.0), lag=3)
    assert slow["missed"] == [1, 2]


def test_interest_and_redemption_charges_are_counted() -> None:
    calls = _calls([("A", 1, 2, 0.10)])
    taken, in_fund, redeemed = [0], np.array([0.0, 9.0, 9.0]), np.array([0.0, 1.0, 0.0])
    got = cb.daily_rupees(calls, taken, in_fund, redeemed, rate=0.0496)
    assert round(got[1], 6) == round(9 * 10_000 * 0.0496 / 248 - 10_000 * cb.REDEEM_CHARGE, 6)
    assert round(got[2], 6) == round(9 * 10_000 * 0.0496 / 248 + 1_000, 6)


def test_results_season_follows_the_deadlines_and_starts_a_week_early() -> None:
    assert cb.in_season(date(2025, 1, 5)) and cb.in_season(date(2025, 2, 14))
    assert not cb.in_season(date(2025, 2, 15)) and not cb.in_season(date(2025, 1, 4))
    assert cb.in_season(date(2025, 5, 30)) and not cb.in_season(date(2025, 6, 2))
    assert cb.in_season(date(2025, 11, 14)) and not cb.in_season(date(2025, 12, 20))
    days = [date(2024, 12, 20) + timedelta(days=k) for k in range(20)]
    targets = cb.season_targets(days)
    start = days.index(date(2025, 1, 5))
    assert targets[start - cb.WEEK] == cb.SLOTS and targets[start - cb.WEEK - 1] == 1.0
    assert targets[start] == cb.SLOTS


def test_the_bar_names_each_failing_part() -> None:
    years = np.repeat(np.arange(2017, 2027), 248)
    good = pd.DataFrame({"year": years, "gain": 5.0})
    assert cb.judge(good, 1.0)["passed"]
    bad_years = good.copy()
    bad_years.loc[bad_years["year"] < 2020, "gain"] = -1.0
    assert cb.judge(bad_years, 1.0)["fails"] == ["ahead in only 7 of 10 full years"]
    early = good.copy()
    early.loc[early["year"] < 2022, "gain"] = -1.0
    assert cb.judge(early, 1.0)["fails"] == ["ahead in only 5 of 10 full years",
                                             "halves ahead [False, True]"]  # fmt: skip
    assert cb.judge(good, 0.9)["fails"] == ["ahead over the whole period in only 90% of the runs"]


def test_study_runs_end_to_end_on_synthetic_calls() -> None:
    rng = np.random.default_rng(7)
    days = list(pd.bdate_range("2019-01-01", "2021-12-31").date)
    rows = []
    for k in range(240):
        entry = int(rng.integers(0, len(days) - 25))
        rows.append((f"S{k % 60}", entry, entry + int(rng.integers(1, 20)),
                     float(rng.normal(0.01, 0.05))))  # fmt: skip
    calls = _calls(rows).sort_values("entry_i", kind="stable").reset_index(drop=True)
    out = cb.study(calls, days, shuffles=3)
    assert set(out["policies"]) == {f"{p} lag {lag}" for p in
                                    ("buffer_1", "buffer_2", "buffer_3", "buffer_4", "season")
                                    for lag in cb.LAGS}  # fmt: skip
    assert out["instant_access_ideal_inr"]["6.5%"] > out["plain_book_inr"]
    for entry in out["policies"].values():
        assert entry["6.5%"]["interest_inr"] >= entry["3.5%"]["interest_inr"] > 0
    judged = out["policies"]["buffer_1 lag 2"]["3.5%"]
    assert "verdict" in judged and "verdict" not in out["policies"]["buffer_1 lag 3"]["3.5%"]
    assert cb.summary_lines(out)[-1].startswith("proposed:")
