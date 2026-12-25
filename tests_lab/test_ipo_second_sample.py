"""The second IPO sample: the same rule as the forward trial, read on IPOs no study had scored."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from tradedesk_lab import ipo_forward as fw
from tradedesk_lab import ipo_listing as il
from tradedesk_lab import ipo_second_sample as ss

DAYS = [date(2014, 1, 1) + timedelta(days=i) for i in range(60)]
ENTRY = 25
LAST = ENTRY + ss.HOLD - 1


def prices(opening: float = 120.0, last: float = 132.0, **more: object) -> ss.Prices:
    """NEWCO lists on session 25; BIG is liquid and gains 5% over the same span, TINY is not."""

    index = range(len(DAYS))
    new = [np.nan if i < ENTRY else (last if i >= LAST else 125.0) for i in index]
    big = [105.0 if i >= LAST else 100.0 for i in index]
    tiny = [500.0 if i >= LAST else 100.0 for i in index]
    close = pd.DataFrame({"NEWCO": new, "BIG": big, "TINY": tiny})
    opens = close.copy()
    opens.loc[ENTRY, "NEWCO"] = opening
    turnover = pd.DataFrame({"NEWCO": np.nan, "BIG": 9e7, "TINY": 1e6}, index=close.index)
    base = ss.Prices(DAYS, opens, close, turnover, {"NEWCO": opening}, {"NEWCO": 128.0})
    return base._replace(**more)  # type: ignore[arg-type]


def ipo(issue: float = 100.0, listed: date = DAYS[ENTRY]) -> ss.Ipo:
    return ss.Ipo("New Company", "NEWCO", listed, issue, "nse")


def free(paid: float, got: float) -> float:
    return 0.0


def test_the_rule_is_the_forward_trials_rule():
    assert (ss.LOW, ss.HIGH) == fw.BAND and ss.HOLD == fw.HOLD and ss.SLIPPAGE == il.SLIPPAGE


def test_the_list_holds_each_ipo_once_and_none_of_the_forward_trials():
    ipos = ss.read_list()
    assert len(ipos) == 379
    assert len({(i.symbol, i.listed) for i in ipos}) == len(ipos)
    assert all(i.issue > 0 and i.symbol and i.company for i in ipos)
    assert ipos == sorted(ipos, key=lambda i: (i.listed, i.symbol))
    assert min(i.listed for i in ipos) >= date(2006, 9, 1)
    assert max(i.listed for i in ipos) < fw.FROM


def test_bought_at_the_listing_open_and_sold_at_the_twentieth_close():
    call = ss.outcome(ipo(), "NEWCO", prices(), free)
    assert call is not None
    assert call["gain"] == pytest.approx(0.20)
    assert call["net"] == pytest.approx(132 * 0.9995 / (120 * 1.0005) - 1)
    assert call["market"] == pytest.approx(0.05)  # BIG only: TINY never traded enough
    assert call["excess"] == pytest.approx(call["net"] - 0.05)
    assert call["net_worse_entry"] == pytest.approx(132 * 0.9995 / (121.2 * 1.0005) - 1)
    assert call["net_from_printed_open"] == call["net"]
    assert call["net_from_first_close"] == pytest.approx(132 * 0.9995 / (125 * 1.0005) - 1)


def test_before_the_opening_auction_the_buyer_pays_the_days_average_price():
    early = [d - timedelta(days=5 * 365) for d in DAYS]
    old = ipo(listed=early[ENTRY])
    call = ss.outcome(old, "NEWCO", prices(days=early), free)
    assert call is not None and call["gain"] == pytest.approx(0.20)  # the band is still the open's
    assert call["net"] == pytest.approx(132 * 0.9995 / (128 * 1.0005) - 1)
    assert call["net_worse_entry"] == pytest.approx(132 * 0.9995 / (128 * 1.01 * 1.0005) - 1)
    assert call["net_from_printed_open"] == pytest.approx(132 * 0.9995 / (120 * 1.0005) - 1)
    half = prices(days=early)
    split = half._replace(open=half.open / 2, close=half.close / 2)
    later_split = ss.outcome(old, "NEWCO", split, free)
    assert later_split is not None and later_split["net"] == pytest.approx(call["net"])


def test_nothing_after_the_twentieth_close_and_no_later_price_in_the_opening_gain():
    p = prices()
    close = p.close.copy()
    close.iloc[LAST + 1 :] = 9e9
    assert ss.outcome(ipo(), "NEWCO", p._replace(close=close), free) == ss.outcome(
        ipo(), "NEWCO", p, free
    )
    crash = ss.outcome(ipo(), "NEWCO", prices(last=1.0), free)
    assert crash is not None and crash["gain"] == pytest.approx(0.20)


def test_a_later_split_leaves_the_opening_gain_on_the_price_of_the_day():
    """Panels are back-adjusted (1:2 here); the issue price is compared with the raw open."""

    half = prices()
    split = half._replace(open=half.open / 2, close=half.close / 2)
    before, after = (ss.outcome(ipo(), "NEWCO", p, free) for p in (half, split))
    assert before is not None and after is not None
    assert after["gain"] == before["gain"] and after["net"] == pytest.approx(before["net"])


def test_charges_are_worked_out_on_the_prices_of_the_day():
    seen = []

    def cost(paid: float, got: float) -> float:
        seen.append((paid, got))
        return 0.01

    half = prices()
    split = half._replace(open=half.open / 2, close=half.close / 2)
    call = ss.outcome(ipo(), "NEWCO", split, cost)
    assert call is not None and seen[0] == pytest.approx((120 * 1.0005, 132 * 0.9995))
    assert call["net"] == pytest.approx(132 * 0.9995 / (120 * 1.0005) - 1 - 0.01)


def test_an_ipo_without_its_day_or_its_twentieth_close_is_left_out():
    p = prices()
    assert ss.outcome(ipo(listed=date(2030, 1, 1)), "NEWCO", p, free) is None
    assert ss.outcome(ipo(), "MISSING", p, free) is None
    assert ss.outcome(ipo(), "NEWCO", p._replace(raw_open={}), free) is None
    assert ss.outcome(ipo(), "NEWCO", p._replace(raw_average={}), free) is None
    short = p._replace(days=DAYS[:LAST], open=p.open[:LAST], close=p.close[:LAST])
    assert ss.outcome(ipo(), "NEWCO", short, free) is None


def made(n: int, net: float, lead: float, gain: float = 0.2, first: int = 0) -> list[dict]:
    """`n` IPOs, one a week, whose results swing a little around `net` and `lead`."""

    swing = [0.02 if i % 2 else -0.02 for i in range(n)]
    return [
        {"company": f"C{i}", "day": date(2007, 1, 1) + timedelta(days=7 * (first + i)),
         "gain": gain, "net": net + s, "excess": lead + s, "market": net - lead,
         "net_worse_entry": net + s - 0.01, "net_from_printed_open": net + s,
         "net_from_first_close": net + s}
        for i, s in enumerate(swing)
    ]  # fmt: skip


def test_only_the_band_is_judged():
    good, bad = made(70, 0.05, 0.05), made(70, -0.5, -0.5, gain=0.3) + made(70, -0.5, -0.5, 0.0999)
    verdict = ss.judge(good + bad)
    assert verdict["passed"] and verdict["band"]["ipos"] == 70
    assert ss.in_band(made(1, 0, 0, gain=0.10), ss.LOW, ss.HIGH)


def test_every_part_of_the_bar_can_fail_it():
    def failed(calls: list[dict]) -> list[str]:
        return [name[0] for name, ok in ss.judge(calls)["parts"].items() if not ok]

    assert failed(made(70, 0.05, 0.05)) == []
    assert failed(made(59, 0.05, 0.05)) == ["1"]
    assert failed(made(70, 0.005, 0.05)) == ["2"]  # nothing left after a 1% worse entry
    assert failed(made(72, 0.05, 0.0004)) == ["3"]  # halves of 36, so each swing cancels
    assert failed(made(36, 0.05, 0.10) + made(36, 0.05, -0.01, first=36)) == ["4"]
    assert ss.judge([])["passed"] is False


def test_halves_share_no_day_and_miss_none():
    calls = made(41, 0.05, 0.05)
    first, second = ss.halves(calls)
    assert first["ipos"] + second["ipos"] == 41
