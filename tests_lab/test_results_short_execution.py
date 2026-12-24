"""The execution check prices the trial's trades at a first-minutes sale and a pre-close cover."""

from __future__ import annotations

from datetime import date, datetime

import duckdb
import pytest

from tradedesk.broker.indstocks.models import IST
from tradedesk_lab import amount_test as am
from tradedesk_lab import results_short_execution as ex

TRADE = {"key": "ABC:2026-09-30", "scrip_code": "NSE_1", "day": "2026-12-09", "net": 0.02}


def bars(*rows: tuple[int, float, float, float, float]) -> list[ex.Bar]:
    return list(rows)


FALLING = bars(
    (9 * 60 + 15, 104.0, 105.0, 101.0, 102.0),
    (9 * 60 + 30, 102.0, 102.5, 100.0, 100.5),
    (15 * 60, 99.0, 99.5, 98.0, 98.5),
    (15 * 60 + 15, 98.0, 98.5, 97.0, 97.5),
)


def test_futures_stocks_are_covered_early_only_while_the_auction_began_at_1515():
    assert ex.cover_minute(date(2026, 11, 11), True) == 15 * 60
    assert ex.cover_minute(date(2026, 11, 11), False) == 15 * 60 + 15
    assert ex.cover_minute(date(2026, 7, 31), True) == 15 * 60 + 15
    assert ex.cover_minute(date(2026, 12, 7), True) == 15 * 60 + 15


def test_price_at_takes_the_next_price_or_the_last_one_when_trading_stopped():
    assert ex.price_at(FALLING, 15 * 60 + 15) == 98.0
    assert ex.price_at(FALLING, 10 * 60) == 99.0
    assert ex.price_at(FALLING[:3], 15 * 60 + 15) == 98.5
    assert ex.price_at([], 15 * 60) is None


def test_only_a_stock_unmoving_at_its_price_limit_is_locked():
    stuck = bars((555, 104.0, 105.0, 104.0, 105.0), (900, 105.0, 105.0, 105.0, 105.0),
                 (915, 105.0, 105.0, 105.0, 105.0))  # fmt: skip
    assert ex.locked(stuck, 915, 100.0)
    assert not ex.locked(stuck, 915, 98.0)  # +7.1%: high, but no limit there
    moving = [*stuck[:2], (915, 105.0, 105.0, 103.0, 104.0)]
    assert not ex.locked(moving, 915, 100.0)
    assert not ex.locked(FALLING, 915, 100.0)


def test_each_version_sells_at_its_own_price_and_covers_at_the_same_one():
    cm = am.cost_model()
    row = ex.price_trade(TRADE, FALLING, 100.0, 104.0, False, cm)
    assert row is not None and row["paper"] == 0.02 and not row["locked"]
    buy = 98.0 * 1.001
    for name, raw in (("P1", 104.0), ("P2", (104 + 105 + 101 + 102) / 4), ("P3", 102.0)):
        assert row[f"{name}_10000"] == pytest.approx(ex.short_net(raw * 0.999, buy, 10_000, cm))
    assert row["P1_10000"] > row["P2_10000"] > row["P3_10000"] > 0
    assert row["P2_50000"] > row["P2_10000"]  # charges weigh less on a larger trade


def test_a_locked_stock_costs_a_further_fifth():
    stuck = bars((555, 105.0, 105.0, 105.0, 105.0), (570, 105.0, 105.0, 105.0, 105.0),
                 (915, 105.0, 105.0, 105.0, 105.0))  # fmt: skip
    row = ex.price_trade(TRADE, stuck, 100.0, 105.0, False, am.cost_model())
    assert row is not None and row["locked"] and row["P2_10000"] < -0.20


def test_a_trade_the_two_stores_disagree_on_is_dropped():
    cm = am.cost_model()
    assert ex.price_trade(TRADE, FALLING, 50.0, 52.0, False, cm) is None  # split since
    assert ex.price_trade(TRADE, FALLING[1:], 100.0, 104.0, False, cm) is None  # no first bar
    assert ex.price_trade(TRADE, [], 100.0, 104.0, False, cm) is None


def rows(n: int, paper: float, p2: float, p3: float) -> list[dict[str, object]]:
    return [{"day": f"2026-01-{i % 20 + 1:02}", "paper": paper, "P2_10000": p2, "P3_10000": p3}
            for i in range(n)]  # fmt: skip


def test_the_verdict_follows_the_rule_written_before_the_run():
    assert ex.verdict(rows(399, 0.01, 0.01, 0.01)) == "too few trades: 399 of 400"
    assert ex.verdict(rows(400, 0.01, 0.005, 0.001)).startswith("tradable")
    assert ex.verdict(rows(400, 0.01, 0.004, 0.001)) == "not tradable as recorded"
    assert ex.verdict(rows(400, 0.01, 0.006, -0.001)) == "not tradable as recorded"
    assert "do not record live prices" in ex.verdict(rows(400, 0.01, -0.001, 0.001))


def test_the_day_is_the_unit_behind_t():
    one_day = [{"day": "2026-01-01", "x": v} for v in (0.01, 0.02, 0.03)]
    two_days = [*one_day, {"day": "2026-01-02", "x": -0.01}]
    assert ex.summary(one_day, "x")["days"] == 1
    got = ex.summary(two_days, "x")
    assert got["days"] == 2 and got["t_day"] == pytest.approx(0.005 / 0.015)
    assert got["profit"] == pytest.approx(0.06) and got["loss"] == pytest.approx(0.01)


def test_futures_names_keep_their_own_hyphens(tmp_path):
    path = tmp_path / "fno.csv"
    path.write_text(
        "INSTRUMENT_NAME,TRADING_SYMBOL\nFUTSTK,BAJAJ-AUTO-Oct2026-FUT\n"
        "FUTIDX,NIFTY-Oct2026-FUT\nOPTSTK,TCS-Oct2026-3000-CE\n", encoding="utf-8",
    )  # fmt: skip
    assert ex.futures_symbols(path) == {"BAJAJ-AUTO"}


def test_bars_are_read_for_that_stock_on_that_day_only(tmp_path):
    db = tmp_path / "m15.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE m15 (code VARCHAR, ts BIGINT, open DOUBLE, high DOUBLE, "
                "low DOUBLE, close DOUBLE, volume DOUBLE)")  # fmt: skip
    for code, day, hour, minute in (
        ("NSE_1", 9, 9, 30), ("NSE_1", 9, 9, 15), ("NSE_1", 9, 15, 30),
        ("NSE_1", 10, 9, 15), ("NSE_2", 9, 9, 15),
    ):  # fmt: skip
        ts = int(datetime(2026, 12, day, hour, minute, tzinfo=IST).timestamp())
        con.execute("INSERT INTO m15 VALUES (?, ?, 1, 2, 0.5, 1.5, 10)", [code, ts])
    con.close()
    got = ex.read_bars([TRADE], db)
    assert got == {TRADE["key"]: [(555, 1.0, 2.0, 0.5, 1.5), (570, 1.0, 2.0, 0.5, 1.5)]}
