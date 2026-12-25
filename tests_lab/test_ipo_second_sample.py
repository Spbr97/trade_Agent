"""The second IPO sample: the finding's rule, read on every IPO before the first study's prices."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from tradedesk_lab import bhavcopy as bc
from tradedesk_lab import ipo_forward as fw
from tradedesk_lab import ipo_listing as il
from tradedesk_lab import ipo_second_sample as ss

DAYS = [date(2014, 1, 1) + timedelta(days=i) for i in range(60)]  # with the opening auction
EARLY = [d - timedelta(days=5 * 365) for d in DAYS]  # before it
ENTRY = 25
LAST = ENTRY + ss.HOLD - 1


def prices(opening: float = 120.0, last: float = 132.0, **more: object) -> ss.Prices:
    """NEWCO lists on session 25 at 120, averages 115 and closes at 125 that day; BIG is liquid and
    gains 5% over the same span, TINY is not liquid."""

    index = range(len(DAYS))
    new = [np.nan if i < ENTRY else (last if i >= LAST else 125.0) for i in index]
    big = [105.0 if i >= LAST else 100.0 for i in index]
    tiny = [500.0 if i >= LAST else 100.0 for i in index]
    close = pd.DataFrame({"NEWCO": new, "BIG": big, "TINY": tiny})
    opens = close.copy()
    opens.loc[ENTRY, "NEWCO"] = opening
    turnover = pd.DataFrame({"NEWCO": np.nan, "BIG": 9e7, "TINY": 1e6}, index=close.index)
    base = ss.Prices(
        DAYS, opens, close, turnover, close.notna(), {"NEWCO": opening}, {"NEWCO": 115.0}
    )
    return base._replace(**more)  # type: ignore[arg-type]


def ipo(issue: float = 100.0, listed: date = DAYS[ENTRY]) -> ss.Ipo:
    return ss.Ipo("New Company", "NEWCO", listed, issue, "nse")


def free(paid: float, got: float) -> float:
    return 0.0


def bought(p: ss.Prices, new: ss.Ipo | None = None) -> dict[str, Any]:
    call = ss.outcome(new or ipo(), "NEWCO", p, free)
    assert call is not None
    return call


def test_the_rule_is_the_forward_trials_rule():
    assert (ss.LOW, ss.HIGH) == fw.BAND and ss.HOLD == fw.HOLD and ss.SLIPPAGE == il.SLIPPAGE


def test_the_list_holds_each_ipo_once_and_all_come_before_the_first_studys_prices():
    ipos = ss.read_list()
    assert len(ipos) == len({i.symbol for i in ipos}) == 314
    assert all(i.issue > 0 and i.company for i in ipos)
    assert ipos == sorted(ipos, key=lambda i: (i.listed, i.symbol))
    assert min(i.listed for i in ipos) >= date(2006, 9, 1)
    assert max(i.listed for i in ipos) < ss.FIRST_STUDY_FROM
    by_year = Counter(i.listed.year for i in ipos)
    assert by_year[2007] == 89 and by_year[2010] == 62  # the two busiest


def test_with_the_auction_the_buyer_pays_one_percent_over_its_price():
    call = bought(prices())
    assert call["gain"] == pytest.approx(0.20)
    assert call["net"] == pytest.approx(132 * 0.9995 / (121.2 * 1.0005) - 1)
    assert call["net_worse_entry"] == pytest.approx(132 * 0.9995 / (121.2 * 1.01 * 1.0005) - 1)
    assert call["market"] == pytest.approx(0.05)  # BIG only: TINY never traded enough
    assert call["excess"] == pytest.approx(call["net"] - 0.05)
    at_open = 132 * 0.9995 / (120 * 1.0005) - 1
    assert call["excess_printed_open"] == pytest.approx(at_open - 0.05)


def test_before_the_auction_the_open_decides_and_the_days_average_price_is_paid():
    call = bought(prices(days=EARLY), ipo(listed=EARLY[ENTRY]))
    assert call["gain"] == pytest.approx(0.20)
    assert call["net"] == pytest.approx(132 * 0.9995 / (115 * 1.0005) - 1)
    assert call["net_worse_entry"] == pytest.approx(132 * 0.9995 / (115 * 1.01 * 1.0005) - 1)
    # the average is only known at the close, so it must never move an IPO into the band or out
    for average in (60.0, 300.0):
        far = bought(prices(days=EARLY, raw_average={"NEWCO": average}), ipo(listed=EARLY[ENTRY]))
        assert far["gain"] == call["gain"] and ss.in_band([far])


@pytest.mark.parametrize(
    ("session", "after", "left_out"),
    [
        (30, 5.0, 1),  # one share became twenty
        (30, 77.0, 1),  # opens 23% lower
        (30, 79.0, 0),  # a 21% fall is a loss
        (ENTRY + 1, 60.0, 1),  # the first night of the hold
        (LAST, 60.0, 1),  # and the last
        (LAST + 1, 60.0, 0),  # after the sale
        (ENTRY, 60.0, 0),  # before the purchase
    ],
)
def test_an_unrecorded_split_is_left_out_of_the_market_and_not_booked_as_a_loss(
    session: int, after: float, left_out: int
):
    p = prices()
    path = [100.0 if i < session else after for i in range(len(DAYS))]
    more = p._replace(open=p.open.assign(TITAN=path), close=p.close.assign(TITAN=path),
                      turnover=p.turnover.assign(TITAN=9e7))  # fmt: skip
    call = bought(more)
    titan = path[LAST] / path[ENTRY] - 1
    assert call["market_left_out"] == left_out
    assert call["market"] == pytest.approx(0.05 if left_out else (0.05 + titan) / 2)


def test_a_fall_within_the_day_is_a_loss_and_no_split():
    p = prices()
    close = [100.0 if i < 30 else 65.0 for i in range(len(DAYS))]
    opens = [100.0 if i <= 30 else 65.0 for i in range(len(DAYS))]
    call = bought(p._replace(open=p.open.assign(FALL=opens), close=p.close.assign(FALL=close),
                             turnover=p.turnover.assign(FALL=9e7)))  # fmt: skip
    assert call["market_left_out"] == 0 and call["market"] == pytest.approx((0.05 - 0.35) / 2)


def test_a_listing_day_without_a_market_average_stops_the_run():
    p = prices()
    with pytest.raises(ValueError, match="no market average"):
        ss.outcome(ipo(), "NEWCO", p._replace(turnover=p.turnover * np.nan), free)


def test_a_sale_at_a_carried_forward_close_is_marked():
    p = prices()
    assert not bought(p)["stale_exit"]
    traded = p.traded.copy()
    traded.loc[LAST, "NEWCO"] = False
    assert bought(p._replace(traded=traded))["stale_exit"]


def test_nothing_after_the_twentieth_close_and_no_later_price_in_the_decision():
    p = prices()
    close = p.close.copy()
    close.iloc[LAST + 1 :] = 9e9
    assert bought(p._replace(close=close)) == bought(p)
    assert bought(prices(last=1.0))["gain"] == pytest.approx(0.20)


def test_a_later_split_changes_neither_the_decision_nor_the_result():
    """Panels are back-adjusted (1:2 here); the issue price is compared with raw prices."""

    for days in (DAYS, EARLY):
        half = prices(days=days)
        split = half._replace(open=half.open / 2, close=half.close / 2)
        new = ipo(listed=days[ENTRY])
        before, after = bought(half, new), bought(split, new)
        for key in ("gain", "net", "excess", "net_worse_entry", "excess_printed_open"):
            assert after[key] == pytest.approx(before[key])


def test_charges_are_worked_out_on_the_prices_of_the_day():
    seen = []

    def cost(paid: float, got: float) -> float:
        seen.append((paid, got))
        return 0.01

    half = prices()
    split = half._replace(open=half.open / 2, close=half.close / 2)
    call = ss.outcome(ipo(), "NEWCO", split, cost)
    assert call is not None and seen[0] == pytest.approx((121.2 * 1.0005, 132 * 0.9995))
    assert call["net"] == pytest.approx(132 * 0.9995 / (121.2 * 1.0005) - 1 - 0.01)


def test_an_ipo_without_its_day_or_its_twentieth_close_is_left_out():
    p = prices()
    assert ss.outcome(ipo(listed=date(2030, 1, 1)), "NEWCO", p, free) is None
    assert ss.outcome(ipo(), "MISSING", p, free) is None
    assert ss.outcome(ipo(), "NEWCO", p._replace(raw_open={}), free) is None
    assert ss.outcome(ipo(), "NEWCO", p._replace(raw_average={}), free) is None
    short = p._replace(days=DAYS[:LAST], open=p.open[:LAST], close=p.close[:LAST])
    assert ss.outcome(ipo(), "NEWCO", short, free) is None


def test_an_opening_exactly_on_an_edge_falls_in_the_band_the_rule_says():
    low = bought(prices(opening=52.8), ipo(issue=48.0))
    high = bought(prices(opening=33.8), ipo(issue=26.0))
    assert ss.in_band([low]) and not ss.in_band([high])


def test_the_daily_files_become_the_right_prices(tmp_path: Path, monkeypatch: Any):
    """45 made-up daily files: NEWCO lists on session 22, is renamed on session 30 and splits 1:2 on
    session 43; BIG is liquid and trades fifty times as much on the listing day; GOLD is a fund."""

    days = [date(2014, 1, 1) + timedelta(days=i) for i in range(45)]
    listing, last = 22, 22 + ss.HOLD - 1
    for i, day in enumerate(days):
        big, thin = (5e7, 5e7) if i == listing else (1e6, 1e4)
        rows = [
            ("BIG", "INE1", 100.0, 105.0 if i == last else 100.0, big),
            ("GOLD", "INF1", 100.0, 100.0, 1e6),
            ("THIN", "INE2", 100.0, 100.0, thin),
        ]
        if i >= listing:
            split = 2.0 if i >= 43 else 1.0
            opened, closed = (120.0, 125.0) if i == listing else (130.0 / split, 132.0 / split)
            rows.append(("NEWCO" if i < 30 else "RENAMED", "INE3", opened, closed, 1e6))
        bc._write_day([
            {"day": day, "symbol": s, "series": "EQ", "isin": isin, "open": o, "high": max(o, c),
             "low": min(o, c), "close": c, "prevclose": c, "volume": v, "turnover": v * (o + c) / 2}
            for s, isin, o, c, v in rows
        ], bc.day_path(day, tmp_path))  # fmt: skip
    text = f"company,old,new,date\nNew Company,NEWCO,RENAMED,{days[30]:%d-%b-%Y}\n"
    (tmp_path / "symbolchange.csv").write_text(text, encoding="utf-8")
    monkeypatch.setattr(ss, "STORE", tmp_path)
    monkeypatch.setattr(bc, "STORE", tmp_path)
    monkeypatch.setattr(bc, "actions_from_db", dict)
    new = ipo(listed=days[listing])
    p, names = ss.load([new])
    assert names == {new: "RENAMED"} and p.days == days
    assert p.raw_open == {"RENAMED": 120.0} and p.raw_average == {"RENAMED": pytest.approx(122.5)}
    assert set(p.close.columns) == {"BIG", "THIN", "RENAMED"}  # no fund
    assert p.turnover["BIG"].iloc[listing] == pytest.approx(1e8)  # the 20 sessions before it only
    assert p.turnover["THIN"].iloc[listing] < 5e7 < p.turnover["THIN"].iloc[listing + 1]
    call = ss.outcome(new, "RENAMED", p, free)
    assert call is not None and call["gain"] == pytest.approx(0.20)
    assert call["net"] == pytest.approx(132 * 0.9995 / (121.2 * 1.0005) - 1)
    assert call["market"] == pytest.approx(0.05) and not call["stale_exit"]


def test_a_day_without_a_file_stops_the_run_unless_it_is_known_to_have_none(
    tmp_path: Path, monkeypatch: Any
):
    monkeypatch.setattr(ss, "STORE", tmp_path)
    monkeypatch.setattr(ss, "STORE_DAYS", (date(2009, 10, 15), date(2009, 10, 19)))
    assert [d.day for d in ss.wanted_days()] == [15, 16, 17, 19]  # the 17th: Diwali, a Saturday
    bc._write_day([], bc.day_path(date(2009, 10, 15), tmp_path))
    (tmp_path / "missing.txt").write_text("2009-10-19\n", encoding="utf-8")
    assert ss.holes() == ["2009-10-16", "2009-10-17"]
    with pytest.raises(SystemExit, match="fetch again"):
        ss.main(["run"])


def made(n: int, net: float, lead: float, gain: float = 0.2, first: int = 0) -> list[dict]:
    """`n` IPOs, one a week, whose results swing two points around `net` and `lead`."""

    swing = [0.02 if i % 2 else -0.02 for i in range(n)]
    return [
        {"company": f"C{i}", "day": date(2007, 1, 1) + timedelta(days=7 * (first + i)),
         "gain": gain, "net": net + s, "net_worse_entry": net + s - 0.01, "market": net - lead,
         "excess": lead + s, "excess_printed_open": lead + s, "stale_exit": False,
         "market_left_out": 0}
        for i, s in enumerate(swing)
    ]  # fmt: skip


def test_only_the_band_is_judged():
    good, bad = made(70, 0.05, 0.05), made(70, -0.5, -0.5, gain=0.3) + made(70, -0.5, -0.5, 0.0999)
    verdict = ss.judge(good + bad)
    assert verdict["passed"] and verdict["band"]["ipos"] == 70


def test_every_part_of_the_bar_can_fail_it():
    def failed(calls: list[dict]) -> list[str]:
        return [name[0] for name, ok in ss.judge(calls)["parts"].items() if not ok]

    assert failed(made(70, 0.05, 0.05)) == []
    assert failed(made(59, 0.05, 0.05)) == ["1"]
    assert failed(made(70, 0.005, 0.05)) == ["2"]  # nothing left after a 1% worse entry
    assert failed(made(72, 0.05, 0.0045)) == ["3"]  # t 1.9; halves of 36, so each swing cancels
    assert failed(made(72, 0.05, 0.0050)) == []  # t 2.1
    assert failed(made(36, 0.05, 0.10) + made(36, 0.05, -0.01, first=36)) == ["4"]
    assert ss.judge([])["passed"] is False


def test_halves_share_no_day_and_miss_none():
    first, second = ss.halves(ss.in_band(made(41, 0.05, 0.05)))
    assert first["ipos"] + second["ipos"] == 41


def test_the_report_holds_every_group_it_promises():
    found = ss.report(made(400, 0.05, 0.05), ["Gone 2007-01-01"])
    assert found["passed"] and found["without_a_20th_close"] == ["Gone 2007-01-01"]
    assert sum(b["ipos"] for b in found["bands"].values()) == found["ipos"] == 400
    around = found["before_the_auction"]["ipos"], found["since_the_auction"]["ipos"]
    assert sum(around) == 400 and min(around) > 0
    assert len(found["ipos_in_band"]) == 400
