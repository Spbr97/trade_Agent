"""The buyback tender study: what is known when, how many shares are taken, and what is judged."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest
from tradedesk_lab import buyback_tender as bt

DAYS = [date(2026, 1, 1) + timedelta(days=i) for i in range(60)]
ENTRY = 24  # the last session before the ex-date
FREE = bt.Charges(lambda qty, price: 0.0, lambda qty, price: 0.0, 0.0)


def offer(**changes: object) -> bt.Offer:
    base = bt.Offer(
        "ABC", DAYS[25], DAYS[25], 120.0, 120.0, DAYS[35], DAYS[40], 0.1, 1_000, 150, 300
    )
    return base._replace(**changes)  # type: ignore[arg-type]


def stock(price: float = 100.0, **opens: float) -> bt.Stock:
    """A flat stock; `opens` maps a session number (d35=...) to another opening price."""

    line = np.full(len(DAYS), price)
    moved = line.copy()
    for name, value in opens.items():
        moved[int(name[1:])] = value
    return bt.Stock(moved.copy(), line.copy(), np.full(len(DAYS), 5e7), moved)


def test_the_table_is_complete_and_every_reading_fits_its_buyback():
    offers = bt.read_offers()
    assert len(offers) == 131 and len({(o.symbol, o.record) for o in offers}) == 131
    for o in offers:
        assert o.ex <= o.record < o.closes < o.settled
        assert o.known_price <= o.price and 0 <= o.entitled < 1
        if o.reserved is not None:
            assert o.tendered is not None and 0.1499 <= o.reserved / o.size <= 0.5
    raised = {o.symbol for o in offers if o.known_price < o.price}
    assert raised == {"LT", "TRACXN", "ZYDUSLIFE"}
    assert sum(o.tendered is None for o in offers) == 2


def test_shares_taken_are_cut_by_a_tenth_rounded_down_and_never_below_the_entitlement():
    assert bt.shares_taken(100, offer()) == 45  # 150 / 300, less a tenth
    assert bt.shares_taken(100, offer(tendered=120)) == 90  # fewer tendered than reserved
    assert bt.shares_taken(100, offer(tendered=0)) == 90  # nobody tendered: that is a reading
    assert bt.shares_taken(100, offer(tendered=30_000)) == 10  # the entitlement is certain
    assert bt.shares_taken(100, offer(reserved=None, tendered=None)) == 10
    assert bt.shares_taken(3, offer()) == 1


def test_a_call_needs_the_price_known_that_morning_not_a_later_raise():
    s = stock()
    assert bt.qualifies(offer(), s, ENTRY)
    assert not bt.qualifies(offer(known_price=109.0, price=130.0), s, ENTRY)
    assert not bt.qualifies(offer(known_price=20.0, price=20.0), stock(15.0), ENTRY)
    quiet = s._replace(turnover=np.full(len(DAYS), 9e6))
    assert not bt.qualifies(offer(), quiet, ENTRY)


def test_nothing_on_or_after_the_buying_day_can_change_whether_a_call_is_made():
    s = stock()
    later = bt.Stock(*(np.where(np.arange(len(DAYS)) >= ENTRY, 9e9, line) for line in s))
    assert bt.qualifies(offer(), s, ENTRY) == bt.qualifies(offer(), later, ENTRY)


def test_bought_before_the_ex_date_tendered_and_the_rest_sold_after_settlement():
    call = bt.trade(offer(), stock(d24=100.0, d41=90.0), DAYS, FREE)
    assert call is not None and call["tendered"]
    assert (call["entry_i"], call["exit_i"], call["qty"]) == (24, 41, 250)
    assert call["taken"] == pytest.approx(112 / 250)  # 250 x 0.5 x 0.9, rounded down
    got = 112 * 120 * 0.999 + 138 * 90 * 0.9995 - bt.TENDER_FEE - 25_000 * 1.0005
    assert call["rupees"] == pytest.approx(got)
    assert call["net"] == pytest.approx(got / 25_000)
    assert call["hold"] == pytest.approx(0.9 * 0.9995 - 1.0005)


def test_a_stock_opening_above_the_offer_on_the_last_day_is_sold_there():
    call = bt.trade(offer(), stock(d35=125.0, d41=50.0), DAYS, FREE)
    assert call is not None and not call["tendered"] and call["exit_i"] == 35
    assert call["net"] == pytest.approx(1.25 * 0.9995 - 1.0005)
    assert call["taken"] == 0
    assert call["hold"] == call["net"]  # nothing was tendered: the stock alone is the call


def test_a_split_on_the_way_does_not_look_like_a_loss():
    s = stock()
    raw = np.where(np.arange(len(DAYS)) >= 30, 50.0, 100.0)  # 1:2 from session 30
    split = bt.Stock(raw, raw, s.turnover, np.full(len(DAYS), 50.0))
    call = bt.trade(offer(), split, DAYS, FREE)
    assert call is not None and call["rest_price"] == pytest.approx(100.0)


def test_a_stock_not_traded_after_settlement_waits_for_its_next_open():
    s = stock()
    opens = s.open.copy()
    opens[41:44] = np.nan
    call = bt.trade(offer(), s._replace(open=opens), DAYS, FREE)
    assert call is not None and call["exit_i"] == 44
    opens[41:] = np.nan
    assert bt.trade(offer(), s._replace(open=opens), DAYS, FREE) is None


def test_the_tenth_cut_from_dividends_applies_only_while_that_law_did():
    now = bt.trade(offer(), stock(), DAYS, FREE)
    assert now is not None  # settled in February 2026
    assert now["net_taxed"] == pytest.approx(now["net"] - 0.1 * 112 * 120 / 25_000)
    before = [d - timedelta(days=700) for d in DAYS]
    moved = offer(record=before[25], ex=before[25], closes=before[35], settled=before[40])
    old = bt.trade(moved, stock(), before, FREE)
    assert old is not None and old["net_taxed"] == old["net"]


def test_real_charges_are_todays_delivery_charges():
    costs = bt.charges()
    assert costs.demat == pytest.approx(21.83)
    assert 25 < costs.buy(250, 100.0) < 40
    assert costs.sell(100, 100.0) > costs.demat


def made(entry: int, out: int, rupees: float, **more: object) -> dict[str, object]:
    record = date(2024, 1, 1) + timedelta(days=7 * entry)
    return {"entry_i": entry, "exit_i": out, "rupees": rupees, "net": rupees / 25_000,
            "lead": rupees / 25_000, "record": record, "symbol": str(entry), "read": True,
            "net_taxed": 0.0, "hold": 0.0, "market": 0.0, "nifty": 0.0, "gap": 0.2, "taken": 0.3,
            "tendered": True, **more}  # fmt: skip


def test_the_book_holds_four_at_a_time_and_a_slot_frees_only_after_its_sale():
    five = [made(1, 9, 100.0) for _ in range(5)]
    assert bt.book(five, 0)["trades"] == 4
    assert bt.book([*five[:4], made(9, 12, 50.0)], 0)["trades"] == 4
    assert bt.book([*five[:4], made(10, 12, 50.0)], 0) == {
        "trades": 5, "net": 450.0, "worst_fall": 0.0,
    }  # fmt: skip
    falls = [made(1, 2, 100.0), made(3, 4, -300.0), made(5, 6, 50.0)]
    assert bt.book(falls, 0)["worst_fall"] == 300.0


def test_the_bar_needs_every_part():
    good = [made(i, i + 1, 900.0 if i % 4 else -400.0) for i in range(130)]
    books = [{"net": 1.0}] * 200
    verdict = bt.judge(good, books)
    assert verdict["passed"] and len(verdict["parts"]) == 8
    assert not bt.judge(good[:69], books)["passed"]
    assert not bt.judge(good, [{"net": -1.0}] * 11 + books[:189])["parts"][
        "8 the book in any order"
    ]
    unread = [{**c, "read": i % 5 > 0} for i, c in enumerate(good)]
    assert not bt.judge(unread, books)["parts"]["1 calls and readings"]
    late = [{**c, "rupees": -abs(c["rupees"])} if c["record"] >= bt.NEW_RULES else c
            for c in good]  # fmt: skip
    assert not bt.judge(late, books)["parts"]["7 today's tax rules"]
    few = [made(i, i + 1, 90_000.0 if i < 5 else -10.0) for i in range(130)]
    assert not bt.judge(few, books)["parts"]["6 without the best five"]
