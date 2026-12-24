"""Execution check: how much of the results short's paper gain is left at prices one can trade?

EXECUTION CHECK, NOT EVIDENCE OF AN EDGE. The study (results_reading.py) failed its bar and stays
failed, and nothing here can pass, stop or change the forward trial (results_short_forward.py).
That trial sells at the day's opening price and covers at its closing price. Neither is a price
the owner could count on: the opening price is set by an auction before 09:15, and brokers close
intraday shorts before the closing price is known.

Written 2026-12-25, before the first run. The trial's own trades, from the first day of the
15-minute history (2025-10-14), are priced four ways at Rs 10,000 a trade after real charges:

  paper  the day's open to the day's close, 0.05% slippage each way, exactly as the trial does
  P1     the day's open to the cover time
  P2     the average price of the 09:15-09:30 bar (open, high, low, close) to the cover time: what
         an order placed by hand just after the open gets. Its open alone may be the auction price
  P3     the open of the 09:30 bar to the cover time

P1 to P3 pay 0.10% slippage each way. The cover time is 15:15, or 15:00 for stocks with futures
from 2026-08-03 to 2026-12-04, when their continuous trading stopped at 15:15 for a closing
auction and brokers cut intraday positions before it. A stock still locked at its upper limit at
the cover time cannot be bought back, so it is booked at a further 20% loss.

RULE: "tradable" only if there are at least 400 trades, P2 keeps at least half of the paper gain
on the same trades, and P3 is above zero. If P2 is at or below zero, live bids and asks are not to
be recorded for this trade. No other time, stop, size or filter may be tried afterwards.

Limits: about one year, only stocks listed today, and the futures list of September 2026.

    python -m tradedesk_lab.results_short_execution
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

from tradedesk.broker.indstocks.models import IST
from tradedesk_lab import amount_test as am
from tradedesk_lab.artifacts import OUTPUT

START = date(2025, 10, 14)
M15_DB = OUTPUT / "intraday_history" / "nse.duckdb"
FNO_LIST = Path("data/instruments/fno.csv")
OUT_DIR = OUTPUT / "results_short_execution"
OPEN, SECOND, EARLY, COVER = 9 * 60 + 15, 9 * 60 + 30, 15 * 60, 15 * 60 + 15
AUCTION_CLOSE = (date(2026, 8, 3), date(2026, 12, 4))
SLIPPAGE = 0.001
LOCKED_LOSS = 0.20
LIMITS = (0.05, 0.10, 0.20)
AMOUNTS = (10_000, 25_000, 50_000)
MIN_TRADES = 400
KEEP = 0.5
SAME_PRICE = 0.10  # the two stores disagree by more than this only after a split

Bar = tuple[int, float, float, float, float]  # minute of the day, open, high, low, close


def futures_symbols(path: Path = FNO_LIST) -> set[str]:
    with path.open(encoding="utf-8") as fh:
        return {
            row["TRADING_SYMBOL"].rsplit("-", 2)[0]
            for row in csv.DictReader(fh)
            if row["INSTRUMENT_NAME"] == "FUTSTK"
        }


def cover_minute(day: date, has_futures: bool) -> int:
    first, last = AUCTION_CLOSE
    return EARLY if has_futures and first <= day <= last else COVER


def price_at(bars: Sequence[Bar], minute: int) -> float | None:
    """The first price at or after `minute`; the last one before it if trading had stopped."""

    after = [b for b in bars if b[0] >= minute]
    if after:
        return after[0][1]
    return bars[-1][4] if bars else None


def locked(bars: Sequence[Bar], minute: int, before: float) -> bool:
    """Whether the stock sat unmoving at its high, a price limit above the last close, from
    the last bar before `minute` on: nobody is selling, so a short cannot be bought back."""

    if not bars:
        return False
    high = max(b[2] for b in bars)
    earlier = [b for b in bars if b[0] < minute][-1:]
    tail = [*earlier, *(b for b in bars if b[0] >= minute)]
    still = all(b[2] == b[3] == high for b in tail)
    return still and any(abs(high / before - 1 - limit) < 0.005 for limit in LIMITS)


def short_net(sell: float, buy: float, amount: int, cm: Any) -> float:
    """Net gain of the short as a share of the money sold, after charges."""

    qty = max(1, int(amount // sell))
    return (sell - buy) / sell - am.intraday_cost(cm, buy, sell, qty) / (qty * sell)


def price_trade(
    trade: Mapping[str, Any], bars: Sequence[Bar], before: float, day_open: float,
    has_futures: bool, cm: Any,
) -> dict[str, Any] | None:  # fmt: skip
    """One trade priced four ways, or None if the two price stores do not describe one stock."""

    first = [b for b in bars if OPEN <= b[0] < SECOND]
    second = price_at(bars, SECOND)
    minute = cover_minute(date.fromisoformat(str(trade["day"])), has_futures)
    cover = price_at(bars, minute)
    if not first or second is None or cover is None:
        return None
    if abs(first[0][1] / day_open - 1) > SAME_PRICE:
        return None
    start = first[0]
    is_locked = locked(bars, minute, before)
    buy = cover * (1 + SLIPPAGE) * (1 + LOCKED_LOSS if is_locked else 1)
    sells = {"P1": day_open, "P2": sum(start[1:]) / 4, "P3": second}
    nets = {
        f"{name}_{amount}": short_net(price * (1 - SLIPPAGE), buy, amount, cm)
        for name, price in sells.items() for amount in AMOUNTS
    }  # fmt: skip
    return {
        "key": trade["key"], "day": str(trade["day"]), "has_futures": has_futures,
        "locked": is_locked, "auction_open": abs(start[1] / day_open - 1) < 1e-9,
        "paper": float(trade["net"]), **nets,
    }  # fmt: skip


def summary(rows: Sequence[Mapping[str, Any]], name: str) -> dict[str, Any]:
    """Mean, wins, profit against loss, and a t with one day as one unit."""

    values = [float(r[name]) for r in rows]
    by_day: dict[str, list[float]] = {}
    for r in rows:
        by_day.setdefault(str(r["day"]), []).append(float(r[name]))
    days = [sum(v) / len(v) for v in by_day.values()]
    n, mean_day = len(days), sum(days) / len(days)
    spread = math.sqrt(sum((d - mean_day) ** 2 for d in days) / (n - 1)) if n > 1 else math.nan
    return {
        "trades": len(values), "days": n, "mean": sum(values) / len(values),
        "win_rate": sum(v > 0 for v in values) / len(values),
        "profit": sum(v for v in values if v > 0), "loss": -sum(v for v in values if v < 0),
        "t_day": mean_day / (spread / math.sqrt(n)) if n > 1 and spread > 0 else math.nan,
    }  # fmt: skip


def verdict(rows: Sequence[Mapping[str, Any]]) -> str:
    if len(rows) < MIN_TRADES:
        return f"too few trades: {len(rows)} of {MIN_TRADES}"
    paper = summary(rows, "paper")["mean"]
    p2, p3 = (summary(rows, f"{name}_{AMOUNTS[0]}")["mean"] for name in ("P2", "P3"))
    if p2 <= 0:
        return "not tradable: nothing is left after the first 15 minutes; do not record live prices"
    if paper > 0 and p2 >= KEEP * paper and p3 > 0:
        return "tradable: most of the paper gain is at prices one can trade"
    return "not tradable as recorded"


def report(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    names = ["paper", *(f"{p}_{a}" for p in ("P1", "P2", "P3") for a in AMOUNTS)]
    return {name: summary(rows, name) for name in names} if rows else {}


def read_bars(trades: Iterable[Mapping[str, Any]], db: Path = M15_DB) -> dict[str, list[Bar]]:
    """key -> that stock's 15-minute bars on that day, oldest first."""

    import duckdb
    import pandas as pd

    wanted = pd.DataFrame(
        [(t["key"], t["scrip_code"],
          int(datetime.combine(date.fromisoformat(str(t["day"])), datetime.min.time(), IST)
              .timestamp())) for t in trades],
        columns=["key", "code", "midnight"],
    )  # fmt: skip
    con = duckdb.connect(str(db), read_only=True)
    try:
        con.register("wanted", wanted)
        rows = con.execute(
            "SELECT w.key, (m.ts - w.midnight) // 60, m.open, m.high, m.low, m.close "
            "FROM wanted w JOIN m15 m ON m.code = w.code "
            "AND m.ts >= w.midnight AND m.ts < w.midnight + 86400 ORDER BY w.key, m.ts"
        ).fetchall()
    finally:
        con.close()
    out: dict[str, list[Bar]] = {}
    for key, minute, *prices in rows:
        if minute < 15 * 60 + 30:
            o, h, low, c = (float(price) for price in prices)
            out.setdefault(str(key), []).append((int(minute), o, h, low, c))
    return out


def main() -> None:
    from tradedesk_lab import event_studies as es
    from tradedesk_lab import new_listings as nl
    from tradedesk_lab import results_reading as rr
    from tradedesk_lab import results_short_forward as forward

    measure = rr.Measure(nl.load())
    table = rr.one_per_quarter(rr.read_figures())
    trades = forward.new_trades(table, measure, es.symbols(), set(), start=START)
    bars, futures = read_bars(trades), futures_symbols()
    sessions = {str(d): i for i, d in enumerate(measure.p.close.index)}
    rows, dropped = [], []
    for trade in trades:
        e, j = sessions[str(trade["day"])], measure.column[trade["scrip_code"]]
        row = price_trade(
            trade, bars.get(trade["key"], []), float(measure.closes[e - 1, j]),
            float(measure.opens[e, j]), trade["symbol"] in futures, measure.cm,
        )  # fmt: skip
        if row is None:
            dropped.append(trade["key"])
        else:
            rows.append(row)
    live = {r["key"] for r in forward.read_ledger()}
    groups = {
        "all": rows,
        "with_futures": [r for r in rows if r["has_futures"]],
        "without_futures": [r for r in rows if not r["has_futures"]],
        "forward_trial": [r for r in rows if r["key"] in live],
        "before_forward_trial": [r for r in rows if r["day"] < str(forward.FROM)],
    }
    out = {
        "generated_at": datetime.now(IST).isoformat(), "label": "execution check, not an edge",
        "verdict": verdict(rows), "found": len(trades), "dropped": dropped,
        "locked": [r["key"] for r in rows if r["locked"]],
        "first_bar_opened_at_the_auction_price": sum(r["auction_open"] for r in rows),
    }  # fmt: skip
    tables = {name: report(group) for name, group in groups.items()}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "trades.json").write_text(json.dumps(rows), encoding="utf-8")
    text = json.dumps({**out, "groups": tables}, indent=2)
    (OUT_DIR / "report.json").write_text(text, encoding="utf-8")
    print(json.dumps(out, indent=2))
    for name, group in tables.items():
        for version, s in group.items():
            ratio = s["profit"] / s["loss"] if s["loss"] else math.inf
            print(
                f"{name:22} {version:9} {s['trades']:4} trades {s['days']:3} days  "
                f"mean {s['mean']:+.3%}  win {s['win_rate']:.0%}  "
                f"profit/loss {ratio:.2f}  t {s['t_day']:.2f}"
            )


if __name__ == "__main__":
    main()
