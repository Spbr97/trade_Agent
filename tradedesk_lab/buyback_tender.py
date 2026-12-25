"""Buyback tender: buy before the record date, tender to the company, sell what comes back.

WHY (2026-12-25). Every price pattern tested here fails after charges. A tender buyback is not a
pattern: the company itself buys shares at a fixed price, usually well above the market, and SEBI
reserves at least 15% of it for holders worth up to Rs 2 lakh on the record date. That group often
tenders little, so a small holder can have far more of a holding taken than a large one.

WHO IS ON THE OTHER SIDE. The company, paying out its own cash, and the large holders, whose shares
are taken in a much smaller proportion.
WHY IT COULD FAIL. Only part of a holding is taken; the rest is sold weeks later in the open market,
after the reason to hold the stock has gone. The more small accounts tender, the smaller that part.

DATA. tradedesk_lab/buyback_events.csv: the 131 tender buybacks on NSE with ex-dates from 2021 to
September 2026 whose final price was at least 10% above the market and that pass the filters below,
out of 162 (the exchange lists 165 ex-dates; the other three were open-market buybacks).
  - ex-date from the exchange; price, dates and entitlement from Chittorgarh's buyback pages; every
    closing and settlement date compared with the company's completion notice, six corrected;
  - `reserved` and `tendered` for small holders from the completion notices, valid bids where both
    counts are printed. A machine reading counts only if the printed response equals tendered /
    reserved and `reserved` is 15% of the buyback or the two rows add up to it. The other 31 were
    read by hand: 19 on the printed page, 12 in the recognised text with the sums checked. Sixteen
    machine readings drawn at random all matched the page. Thirteen of 2026 agree with ipoguru.in,
    which also gives the two (Bajaj Auto, Zydus 2026) whose notice would not open. Two have no
    notice (KDDL 2024, InfoBeans 2025);
  - `known_price` is the offer price on file at the open of the buying day. Three offers were
    raised that evening (L&T 2023, Tracxn 2025, Zydus 2026). At the older price L&T and Zydus fail
    the 10% filter, so 129 calls are left;
  - prices from NSE's daily files, delisted stocks included (tradedesk_lab/bhavcopy.py).
The acceptance figures were read on 2026-12-25, before this module and before any return. Seven
buybacks with ex-dates from 2026-10-22 on are not in the table: after a pass, they are read once.

THE RULE (one rule, no variants).
  1. Buy at the open of the last session before the ex-date if the price on offer is at least 10%
     above the previous close, 20-session turnover is Rs 1 crore or more and the share costs Rs 20
     or more. Rs 25,000 in whole shares; four such calls at a time on Rs 1 lakh.
  2. Tender every share. If the stock opens above the offer price on the offer's last day, sell
     everything at that open instead.
  3. Shares taken = holding x small-holder reserved / tendered (at most all) x 0.9, rounded down,
     and never fewer than the entitlement. Where the notice could not be read: the entitlement only.
     Acceptance never decides whether a call is made.
  4. Sell the rest at the open of the first session after settlement.
Charges: delivery charges and 0.05% slippage on the purchase and on the sale of the rest, STT of
0.1% on the shares taken, a second demat charge and a Rs 59 fee for the tender. Dividends are left
out of the stock and of the market. Buybacks paid between October 2024 and March 2026 were taxed as
dividends with 10% cut at payment; today's rules (from April 2026) cut nothing, so the main figure
has no cut and a second one takes 10% of the money received in that window.

LEAD. Each call's net return less the equal-weight liquid market (delisted stocks included) from the
close before the purchase to the close before the last sale. t treats one record-date week as one
unit.

BAR (written 2026-12-25, before any return was computed). It passes only if all of these hold:
  1. at least 70 calls, with acceptance read for at least 85% of them;
  2. mean net of +1.0% a call or more;
  3. mean lead above zero with t >= 2.5;
  4. mean net and mean lead above zero in both halves;
  5. total profit at least 1.5 times total loss, in rupees;
  6. still a profit without the five best calls;
  7. calls from 1 April 2026 (today's tax rules) make a profit as a group, with at least 10 of them;
  8. the Rs 1 lakh book (four slots) makes a profit in 95% of 200 random same-day orders.
CONSEQUENCES. A pass earns a forward paper trial, never a live call. A fail is recorded, and no
other gap, size, holding rule or haircut is tried on these events.
Reported, not judged: the same purchase sold on the same day without tendering, the Nifty, the
Rs 50,000 size, the tax version, each year (2022 is the stress year), and results by gap.

RESULT (run once, 2026-12-25): FAILS parts 3 and 4. 129 calls, 56% won, +2.07% a call after charges
(median +1.15%), profit Rs 1,34,948 against loss Rs 68,177. But the market made more over the same
days: -0.49% a call against it, t -0.23, and the halves lead by +0.54% and -1.50%. A call by year:
2021 +7.7%, 2022 +0.2%, 2023 +3.5%, 2024 -0.8%, 2025 +3.8%, 2026 +0.1%. The Rs 1 lakh book makes
Rs 43,653 to Rs 49,565 whatever the order (median Rs 46,976, worst fall Rs 11,189, 96 trades); the
Nifty made Rs 60,474 on Rs 1 lakh from the first purchase to the last sale. Rs 50,000 a call:
+2.58%, +0.02% against the market. With the 10% cut of 2024-26: +1.67%.
WHY. The tender adds 6.7% a call, but the stock, bought while it still carries the right to tender,
then falls 7.2% behind the market (t -6.9). The price already charges for the tender, so buying it
just before the record date earns the market's return and no more.
CHECKED. All 125 calls whose stock still trades under the same name were recomputed from the raw
exchange files without this module's trade(): every one matches. The stock-alone figure was wrong in
the first report for the four calls sold above the offer; the run was repeated for it, and every
call and every part of the bar came out the same.

    python -m tradedesk_lab.buyback_tender
"""

from __future__ import annotations

import csv
import json
import math
import random
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import pandas as pd

from tradedesk.broker.indstocks.models import IST
from tradedesk_lab.artifacts import OUTPUT

EVENTS = Path(__file__).with_name("buyback_events.csv")
OUT_DIR = OUTPUT / "buyback_tender"
FIRST_DAY = date(2020, 11, 2)  # leaves 20 sessions of turnover before the first ex-date

AMOUNT, SLOTS = 25_000, 4
LARGER = 50_000
MIN_GAP, MIN_TURNOVER, MIN_PRICE = 0.10, 1e7, 20.0
HAIRCUT = 0.9
SLIPPAGE = 0.0005
TENDER_STT = 0.001
TENDER_FEE = 59.0
TAXED = (date(2024, 10, 1), date(2026, 3, 31))
TAX_CUT = 0.10
NEW_RULES = date(2026, 4, 1)

MIN_CALLS, MIN_READ = 70, 0.85
MIN_NET, MIN_T = 0.01, 2.5
PROFIT_TO_LOSS, BEST = 1.5, 5
MIN_NEW_CALLS = 10
ORDERS, GOOD_ORDERS = 200, 0.95


class Offer(NamedTuple):
    symbol: str
    record: date
    ex: date
    known_price: float  # on file at the open of the buying day
    price: float
    closes: date
    settled: date
    entitled: float  # sure shares per share held; 0 if not known
    size: int
    reserved: int | None
    tendered: int | None


class Stock(NamedTuple):
    """One stock by session: raw prices for the filters, back-adjusted opens for the returns."""

    raw_open: np.ndarray
    raw_close: np.ndarray
    turnover: np.ndarray
    open: np.ndarray


class Charges(NamedTuple):
    buy: Callable[[int, float], float]
    sell: Callable[[int, float], float]
    demat: float


def read_offers(path: Path = EVENTS) -> list[Offer]:
    def count(text: str) -> int | None:
        return int(text) if text else None

    with path.open(encoding="utf-8", newline="") as fh:
        return [
            Offer(
                r["symbol"], date.fromisoformat(r["record"]), date.fromisoformat(r["ex"]),
                float(r["known_price"]), float(r["offer_price"]),
                date.fromisoformat(r["closes"]), date.fromisoformat(r["settled"]),
                int(r["entitled"]) / int(r["per"]) if r["entitled"] else 0.0,
                int(r["size"]), count(r["reserved"]), count(r["tendered"]),
            )
            for r in csv.DictReader(fh)
        ]  # fmt: skip


def charges() -> Charges:
    """Today's delivery charges in rupees, applied to every year."""

    from tradedesk.config import load_config
    from tradedesk.models import Side, TradeType
    from tradedesk.risk.costs import leg_cost

    schedule = load_config(Path(".")).risk.costs

    def one_way(side: Side) -> Callable[[int, float], float]:
        def cost(qty: int, price: float) -> float:
            at = Decimal(str(round(price, 2)))
            leg = leg_cost(schedule, side=side, trade_type=TradeType.DELIVERY, qty=qty, price=at)
            return float(leg.total)

        return cost

    demat = leg_cost(
        schedule, side=Side.SELL, trade_type=TradeType.DELIVERY, qty=1, price=Decimal(100)
    ).dp_charge
    return Charges(one_way(Side.BUY), one_way(Side.SELL), float(demat))


def shares_taken(qty: int, offer: Offer) -> int:
    expected = 0.0
    if offer.reserved is not None and offer.tendered is not None:
        expected = qty * min(1.0, offer.reserved / max(offer.tendered, 1)) * HAIRCUT
    return min(qty, max(int(expected), int(qty * offer.entitled)))


def qualifies(offer: Offer, stock: Stock, entry: int) -> bool:
    """Only what was known before the purchase: earlier sessions and the price then on file."""

    before = float(stock.raw_close[entry - 1])
    turnover = float(np.nanmean(stock.turnover[entry - 20 : entry]))
    return (
        before >= MIN_PRICE
        and turnover >= MIN_TURNOVER
        and offer.known_price / before - 1 >= MIN_GAP
    )


def next_open(opens: np.ndarray, at: int) -> int | None:
    """The first session from `at` on in which the stock traded."""

    later = np.flatnonzero(np.isfinite(opens[at:]))
    return at + int(later[0]) if len(later) else None


def trade(
    offer: Offer, stock: Stock, days: Sequence[date], costs: Charges, amount: int = AMOUNT
) -> dict[str, Any] | None:
    """One call by the rule, or None if it does not qualify or its last sale is still ahead."""

    entry = int(np.searchsorted(days, offer.ex)) - 1  # type: ignore[arg-type]
    if entry < 20 or not np.isfinite(stock.open[entry]) or not qualifies(offer, stock, entry):
        return None
    paid = float(stock.raw_open[entry])
    qty = int(amount // paid)
    if qty < 1:
        return None
    scale = paid / float(stock.open[entry])  # later adjusted opens in the money of the buying day
    last = int(np.searchsorted(days, offer.closes, side="right")) - 1  # type: ignore[arg-type]
    after = int(np.searchsorted(days, offer.settled, side="right"))  # type: ignore[arg-type]
    if after >= len(days) or (sold := next_open(stock.open, after)) is None:
        return None
    last_open = float(stock.open[last]) * scale
    rest_price = float(stock.open[sold]) * scale

    spent = qty * paid
    cost_in = qty * paid * SLIPPAGE + costs.buy(qty, paid * (1 + SLIPPAGE))

    def sale(count: int, price: float) -> float:
        got = price * (1 - SLIPPAGE)
        return count * got - costs.sell(count, got) if count else 0.0

    tendered = not last_open > offer.price  # a missing open means nothing better was on offer
    taken = shares_taken(qty, offer) if tendered else 0
    if tendered:
        money = taken * offer.price
        back = money * (1 - TENDER_STT) - costs.demat - TENDER_FEE + sale(qty - taken, rest_price)
        out, alone = sold, sale(qty, rest_price)
    else:
        money, back, out = 0.0, sale(qty, last_open), last
        alone = back  # nothing was tendered, so the stock alone is the call itself
    cut = money * TAX_CUT if TAXED[0] <= offer.settled <= TAXED[1] else 0.0
    return {
        "symbol": offer.symbol, "record": offer.record, "entry_i": entry, "exit_i": out,
        "qty": qty, "paid": paid, "offer": offer.price, "gap": offer.known_price
        / float(stock.raw_close[entry - 1]) - 1, "tendered": tendered,
        "taken": taken / qty, "read": offer.tendered is not None, "rest_price": rest_price,
        "net": (back - cost_in) / spent - 1, "net_taxed": (back - cut - cost_in) / spent - 1,
        "hold": (alone - cost_in) / spent - 1, "spent": spent,
        "rupees": back - cost_in - spent,
    }  # fmt: skip


def move(index: np.ndarray, call: Mapping[str, Any]) -> float:
    """An index from the close before the purchase to the close before the last sale."""

    return float(index[call["exit_i"] - 1] / index[call["entry_i"] - 1] - 1)


def book(calls: Sequence[Mapping[str, Any]], seed: int, slots: int = SLOTS) -> dict[str, float]:
    """The Rs 1 lakh book: calls of one day arrive in a random order and a full book skips them."""

    order = list(calls)
    random.Random(seed).shuffle(order)
    order.sort(key=lambda c: c["entry_i"])
    held: list[int] = []
    done = []
    for call in order:
        held = [out for out in held if out >= call["entry_i"]]
        if len(held) < slots:
            held.append(call["exit_i"])
            done.append(call)
    path = np.cumsum([c["rupees"] for c in sorted(done, key=lambda c: c["exit_i"])])
    top = np.maximum.accumulate(np.concatenate([[0.0], path]))[1:]
    return {
        "trades": len(done), "net": float(path[-1]) if len(path) else 0.0,
        "worst_fall": float((top - path).max()) if len(path) else 0.0,
    }  # fmt: skip


def t_by_week(values: Sequence[float], weeks: Sequence[date]) -> float:
    by_week: dict[tuple[int, int], list[float]] = {}
    for value, day in zip(values, weeks, strict=True):
        by_week.setdefault(day.isocalendar()[:2], []).append(value)
    means = [sum(v) / len(v) for v in by_week.values()]
    n = len(means)
    if n < 2:
        return math.nan
    spread = float(np.std(means, ddof=1))
    return float(np.mean(means)) / (spread / math.sqrt(n)) if spread > 0 else math.nan


def summary(calls: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if not calls:
        return {"calls": 0}
    rupees = [float(c["rupees"]) for c in calls]

    def mean(name: str) -> float:
        return float(np.mean([c[name] for c in calls]))

    alone = [c["hold"] - c["market"] for c in calls]  # the same purchase without tendering
    return {
        "calls": len(calls), "win_rate": float(np.mean([r > 0 for r in rupees])),
        "mean_net": mean("net"), "median_net": float(np.median([c["net"] for c in calls])),
        "mean_lead": mean("lead"), "t_lead": t_by_week([c["lead"] for c in calls],
                                                       [c["record"] for c in calls]),
        "mean_taxed": mean("net_taxed"), "mean_hold": mean("hold"), "mean_market": mean("market"),
        "mean_hold_lead": float(np.mean(alone)),
        "t_hold_lead": t_by_week(alone, [c["record"] for c in calls]),
        "mean_nifty": mean("nifty"), "mean_gap": mean("gap"), "mean_taken": mean("taken"),
        "sold_above_the_offer": sum(not c["tendered"] for c in calls),
        "profit": sum(r for r in rupees if r > 0), "loss": -sum(r for r in rupees if r < 0),
        "rupees": sum(rupees), "worst": min(c["net"] for c in calls),
    }  # fmt: skip


def halves(calls: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    order = sorted(calls, key=lambda c: (c["record"], c["symbol"]))
    middle = len(order) // 2
    return summary(order[:middle]), summary(order[middle:])


def judge(
    calls: Sequence[Mapping[str, Any]], books: Sequence[Mapping[str, float]]
) -> dict[str, Any]:
    everything = summary(calls)
    if not calls:
        return {"passed": False, "parts": {}}
    first, second = halves(calls)
    ranked = sorted((float(c["rupees"]) for c in calls), reverse=True)
    new = summary([c for c in calls if c["record"] >= NEW_RULES])
    parts = {
        "1 calls and readings": len(calls) >= MIN_CALLS
        and float(np.mean([c["read"] for c in calls])) >= MIN_READ,
        "2 mean net": everything["mean_net"] >= MIN_NET,
        "3 lead over the market": everything["mean_lead"] > 0 and everything["t_lead"] >= MIN_T,
        "4 both halves": all(
            half.get(name, -1.0) > 0
            for half in (first, second) for name in ("mean_net", "mean_lead")
        ),
        "5 profit against loss": everything["profit"] >= PROFIT_TO_LOSS * everything["loss"],
        "6 without the best five": sum(ranked[BEST:]) > 0,
        "7 today's tax rules": new["calls"] >= MIN_NEW_CALLS and new["rupees"] > 0,
        "8 the book in any order": float(np.mean([b["net"] > 0 for b in books])) >= GOOD_ORDERS,
    }
    return {"passed": all(parts.values()), "parts": parts}


def load_prices(
    symbols: Iterable[str],
) -> tuple[list[date], dict[str, Stock], np.ndarray, np.ndarray]:
    """Sessions, the named stocks, the equal-weight liquid market and the Nifty."""

    import duckdb

    from tradedesk_lab import bhavcopy as bc
    from tradedesk_lab import drift_survivors as ds

    changes = bc.read_changes(bc.STORE / "symbolchange.csv")
    rows = bc.read_rows()
    rows = rows[rows["day"] >= pd.Timestamp(FIRST_DAY)].copy()
    rows["name"] = ds.canonical_names(rows, changes)
    index = pd.DatetimeIndex(sorted(rows["day"].unique()))
    actions = ds.canonical_actions(bc.actions_from_db(), changes)
    panels, _ = ds.added_panels(rows, set(rows["name"]), index, actions)
    market = ds.market_index(panels)
    raw = bc.one_row_a_day(rows[rows["name"].isin(set(symbols))])
    wide = {
        k: raw.pivot_table(index="day", columns="name", values=k, aggfunc="last").reindex(index)
        for k in ("open", "close", "turnover")
    }
    stocks = {
        name: Stock(
            wide["open"][name].to_numpy(float), wide["close"][name].ffill().to_numpy(float),
            wide["turnover"][name].fillna(0.0).to_numpy(float),
            panels["open"][ds.PREFIX + name].to_numpy(float),
        )
        for name in wide["close"].columns
    }  # fmt: skip
    con = duckdb.connect(str(bc.DB), read_only=True)
    try:
        found = con.execute(
            "SELECT ts, close FROM candles WHERE scrip_code = ? AND interval = '1day'", [bc.NIFTY]
        ).fetchall()
    finally:
        con.close()
    when = pd.to_datetime([t for t, _ in found], unit="s", utc=True).tz_convert("Asia/Kolkata")
    closes = pd.Series([float(c) for _, c in found], index=pd.DatetimeIndex(when.date)).sort_index()
    nifty = closes[~closes.index.duplicated(keep="last")].reindex(index).ffill().to_numpy(float)
    return [d.date() for d in index], stocks, market, nifty


def make_calls(
    offers: Iterable[Offer], days: Sequence[date], stocks: Mapping[str, Stock],
    market: np.ndarray, nifty: np.ndarray, costs: Charges, amount: int = AMOUNT,
) -> tuple[list[dict[str, Any]], list[str]]:  # fmt: skip
    calls, left_out = [], []
    for offer in offers:
        stock = stocks.get(offer.symbol)
        call = trade(offer, stock, days, costs, amount) if stock is not None else None
        if call is None:
            left_out.append(f"{offer.symbol} {offer.record}")
            continue
        call["market"], call["nifty"] = move(market, call), move(nifty, call)
        call["lead"] = call["net"] - call["market"]
        calls.append(call)
    return calls, left_out


def main() -> None:
    offers = read_offers()
    days, stocks, market, nifty = load_prices({o.symbol for o in offers})
    costs = charges()
    calls, left_out = make_calls(offers, days, stocks, market, nifty, costs)
    larger, _ = make_calls(offers, days, stocks, market, nifty, costs, LARGER)
    books = [book(calls, seed) for seed in range(ORDERS)]
    first, second = halves(calls)
    best = sorted(calls, key=lambda c: c["rupees"], reverse=True)[:BEST]
    span = [min(c["entry_i"] for c in calls) - 1, max(c["exit_i"] for c in calls) - 1]
    nets = sorted(b["net"] for b in books)
    report = {
        "generated_at": datetime.now(IST).isoformat(), **judge(calls, books),
        "all": summary(calls), "first_half": first, "second_half": second,
        "from_april_2026": summary([c for c in calls if c["record"] >= NEW_RULES]),
        "by_year": {
            str(y): summary([c for c in calls if c["record"].year == y])
            for y in sorted({c["record"].year for c in calls})
        },
        "by_gap": {
            name: summary([c for c in calls if low <= c["gap"] < high])
            for name, low, high in (
                ("10-20%", 0.0, 0.2), ("20-35%", 0.2, 0.35), ("35%+", 0.35, 99.0),
            )
        },
        "at_50000": summary(larger),
        "book": {
            "orders_in_profit": float(np.mean([n > 0 for n in nets])), "lowest": nets[0],
            "median": nets[len(nets) // 2], "highest": nets[-1],
            "median_trades": float(np.median([b["trades"] for b in books])),
            "median_worst_fall": float(np.median([b["worst_fall"] for b in books])),
            "nifty_on_one_lakh": 100_000 * float(nifty[span[1]] / nifty[span[0]] - 1),
        },
        "best_five": [f"{c['symbol']} {c['record']} {c['net']:+.1%}" for c in best],
        "left_out": left_out,
        "unread": [f"{c['symbol']} {c['record']}" for c in calls if not c["read"]],
    }  # fmt: skip
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "calls.json").write_text(json.dumps(calls, default=str, indent=0), encoding="utf-8")
    text = json.dumps(report, indent=1, default=str)
    (OUT_DIR / "report.json").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
