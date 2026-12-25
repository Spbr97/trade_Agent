"""The IPO finding, read on IPOs it has never seen.

WHY (2026-12-25). ipo_listing.py found that a main-board IPO opening 10-30% over its issue price
keeps rising for 20 sessions: +7.80% over the market, t 3.55, 101 IPOs of 2016-2026. That band was
picked after looking at that history, so only other IPOs can confirm it. The forward trial
(ipo_forward.py) sees about 24 a year: simulated from its own record, a lead that is real at full
strength passes once within two years in about 6 of 10 cases, one of half the strength in about 2
of 10. The exchange's daily files reach further back than that study did, so the same rule can be
read today on every IPO it did not score.

WHO IS ON THE OTHER SIDE. People who were allotted shares and sell at the open to keep a sure gain.
WHY IT COULD FAIL. The band was the best of 20 looks, and nobody knows why the middle should do
better than both ends.

DATA. ipo_second_sample.csv, 379 main-board IPOs on NSE that ipo_listing.py did not score:
  - September 2006 to December 2015: issue price and listing date from Chittorgarh's IPO pages 1 to
    619; from 2016 on NSE's own list of past issues, the IPOs that study had to leave out (a later
    split or bonus, no price history, or a first candle off the date);
  - prices are raw prices from NSE's daily files, companies since delisted included. On a true first
    day the exchange prints the issue price as the previous close, and it does so for all 379. Five
    where it does not are left out: JHS Svendgaard, Empee Distilleries, Vaswani, AU Small Finance
    Bank and Protean (on BSE a year earlier);
  - matched by symbol, or by company name on the listing day for a dozen whose symbol has changed.
    Also left out: Gremach (no rows in the files), CAMS (listed on BSE, only admitted to trade on
    NSE), Reliance Home Finance (a demerger), Ola's partly paid shares, pages without a listing
    date, and the IPOs of 10 October to 8 November 2026, whose first days that study had read.
The list was built from issue prices and first-day rows only: 86 opened inside the band. No later
price had been read when this was written.

THE RULE (one rule, ipo_forward.py's). Buy at the listing open if it is 10% or more, and under 30%,
over the issue price; sell at the 20th close. 0.05% slippage each way and today's delivery charges
on Rs 10,000. One change, meant to make this harder: SEBI brought in the opening auction for listing
days in January 2012. Before that the printed open was a single early trade that nobody could count
on (Burnpur Cement 2008: open 15, the day's low, in a day that traded around 40), so there the buyer
pays the listing day's average price, turnover over volume, instead of the open.
LEAD: the net return less the equal-weight liquid market (20-session turnover of Rs 5 crore or more,
delisted stocks included) from the listing day's open to that close. Splits and bonuses before 2016
are not on file; the usual ratios are recognised from the overnight gap.

BAR (written 2026-12-25, before any return on these IPOs was computed). Passes only if all hold:
  1. at least 60 IPOs in the band;
  2. mean net above zero, and still above zero for a buyer who pays 1% more than that;
  3. mean lead above zero with t >= 2.0, one listing week as one unit (one rule, tested once);
  4. mean lead above zero in both halves, split at the median listing date.
CONSEQUENCES. A pass means the finding has repeated on fresh IPOs: a proposal to the owner, never an
order; the forward trial goes on as the running check. A fail takes this lead out of every profit
estimate, and the forward trial runs on to its own bar. No other band, hold or entry is judged on
these IPOs either way.
Reported, not judged: the other bands, the same IPOs bought at the printed open or at the first
close instead, each year (2008 is the stress year), the years before the opening auction, and the
band without its five best.

    python -m tradedesk_lab.ipo_second_sample calls --period old    # both can run at once
    python -m tradedesk_lab.ipo_second_sample calls --period new
    python -m tradedesk_lab.ipo_second_sample judge
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import pandas as pd

from tradedesk.broker.indstocks.models import IST
from tradedesk_lab import bhavcopy as bc
from tradedesk_lab import drift_survivors as ds
from tradedesk_lab import new_listings as nl
from tradedesk_lab.artifacts import OUTPUT

LIST = Path(__file__).with_name("ipo_second_sample.csv")
OUT_DIR = OUTPUT / "ipo_second_sample"
OLD_STORE = OUTPUT / "bhavcopy_2006_2016"
OLD_DAYS = (date(2006, 8, 1), date(2016, 10, 31))
NEW_FROM = date(2016, 9, 14)  # first session of the newer files (bhavcopy.STORE)
AUCTION_FROM = date(2012, 1, 20)  # SEBI's circular on listing-day call auctions

LOW, HIGH = 0.10, 0.30
HOLD = 20
SLIPPAGE = 0.0005
WORSE_ENTRY = 0.01
MIN_IPOS, MIN_T, BEST = 60, 2.0, 5
BANDS = (("below the issue price", -math.inf, 0.0), ("0-10%", 0.0, LOW), ("10-30%", LOW, HIGH),
         ("30% and over", HIGH, math.inf))  # fmt: skip


class Ipo(NamedTuple):
    company: str
    symbol: str  # as traded on the listing day
    listed: date
    issue: float
    source: str


class Prices(NamedTuple):
    """Sessions, back-adjusted panels for the returns, and raw listing-day prices by name."""

    days: list[date]
    open: pd.DataFrame
    close: pd.DataFrame
    turnover: pd.DataFrame  # mean of the 20 sessions before each day
    raw_open: Mapping[str, float]
    raw_average: Mapping[str, float]  # the listing day's turnover over its volume


def read_list(path: Path = LIST) -> list[Ipo]:
    with path.open(encoding="utf-8", newline="") as fh:
        return [
            Ipo(r["company"], r["symbol"], date.fromisoformat(r["listed"]), float(r["issue_price"]),
                r["source"])
            for r in csv.DictReader(fh)
        ]  # fmt: skip


def market_move(p: Prices, entry: int, out: int) -> float:
    """The average stock that was liquid before `entry`, from that open to that close."""

    move = p.close.iloc[out] / p.open.iloc[entry] - 1
    return float(move[(p.turnover.iloc[entry] >= nl.MIN_TURNOVER) & move.notna()].mean())


def outcome(
    ipo: Ipo, name: str, p: Prices, cost: Callable[[float, float], float]
) -> dict[str, Any] | None:
    """One IPO by the rule, or None if its listing day or its 20th close is not in the data."""

    if name not in p.close.columns or ipo.listed not in p.days:
        return None
    entry = p.days.index(ipo.listed)
    out = entry + HOLD - 1
    raw, opening = p.raw_open.get(name, math.nan), float(p.open[name].iloc[entry])
    average = p.raw_average.get(name, math.nan)
    if out >= len(p.days) or not (raw > 0 and opening > 0 and average > 0):  # NaN fails too
        return None
    first, last = float(p.close[name].iloc[entry]), float(p.close[name].iloc[out])
    scale = raw / opening  # charges are on the prices of the day
    start = opening if ipo.listed >= AUCTION_FROM else average / scale

    def net(price: float) -> float:
        paid, got = price * (1 + SLIPPAGE), last * (1 - SLIPPAGE)
        return got / paid - 1 - cost(paid * scale, got * scale)

    market = market_move(p, entry, out)
    return {
        "company": ipo.company, "symbol": ipo.symbol, "day": ipo.listed, "source": ipo.source,
        "gain": raw / ipo.issue - 1, "net": net(start), "excess": net(start) - market,
        "market": market, "net_worse_entry": net(start * (1 + WORSE_ENTRY)),
        "net_from_printed_open": net(opening), "net_from_first_close": net(first),
    }  # fmt: skip


def in_band(calls: Sequence[Mapping[str, Any]], low: float, high: float) -> list[Mapping[str, Any]]:
    return [c for c in calls if low <= c["gain"] < high]


def summary(calls: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if not calls:
        return {"ipos": 0}
    frame = pd.DataFrame(calls)
    lead, t, weeks = nl.week_t(frame)
    nets = sorted(frame["net"])
    return {
        "ipos": len(frame), "win_rate": float((frame["net"] > 0).mean()),
        "mean_net": float(np.mean(nets)), "median_net": float(np.median(nets)),
        "mean_net_worse_entry": float(frame["net_worse_entry"].mean()),
        "mean_net_from_printed_open": float(frame["net_from_printed_open"].mean()),
        "mean_net_from_first_close": float(frame["net_from_first_close"].mean()),
        "mean_net_without_best_five": float(np.mean(nets[:-BEST])) if len(nets) > BEST else None,
        "mean_market": float(frame["market"].mean()), "mean_lead": lead, "t_lead": t,
        "weeks": weeks, "profit_to_loss": sum(n for n in nets if n > 0)
        / max(1e-9, -sum(n for n in nets if n < 0)), "worst": nets[0], "best": nets[-1],
    }  # fmt: skip


def halves(calls: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    days = sorted(c["day"] for c in calls)
    middle = days[len(days) // 2]
    return (summary([c for c in calls if c["day"] < middle]),
            summary([c for c in calls if c["day"] >= middle]))  # fmt: skip


def judge(calls: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    band = in_band(calls, LOW, HIGH)
    if not band:
        return {"passed": False, "parts": {}, "band": {"ipos": 0}}
    whole, (first, second) = summary(band), halves(band)
    parts = {
        "1 enough IPOs": whole["ipos"] >= MIN_IPOS,
        "2 money after charges": whole["mean_net"] > 0 and whole["mean_net_worse_entry"] > 0,
        "3 lead over the market": whole["mean_lead"] > 0 and whole["t_lead"] >= MIN_T,
        "4 both halves": all(h.get("mean_lead", -1.0) > 0 for h in (first, second)),
    }
    return {"passed": all(parts.values()), "parts": parts, "band": whole, "first_half": first,
            "second_half": second}  # fmt: skip


def load(store: Path, ipos: Sequence[Ipo]) -> tuple[Prices, dict[Ipo, str]]:
    """Panels of every stock that was ever liquid plus the IPOs, and each IPO's name in them."""

    changes = bc.read_changes(bc.STORE / "symbolchange.csv")
    names = {ipo: bc.canonical(ipo.symbol, ipo.listed, changes) for ipo in ipos}
    rows = bc.read_rows(store)
    rows["name"] = ds.canonical_names(rows, changes)
    index = pd.DatetimeIndex(sorted(rows["day"].unique()))
    busiest = rows.groupby("name")["turnover"].max()  # never this busy in a day: never liquid
    keep = set(busiest[busiest >= nl.MIN_TURNOVER].index) | set(names.values())
    actions = ds.canonical_actions(bc.actions_from_db(), changes)
    panels, _ = ds.added_panels(rows, keep, index, actions)
    cut = len(ds.PREFIX)
    wide = {k: panels[k].rename(columns=lambda c: c[cut:]) for k in ("open", "close", "volume")}
    listed = {(name, ipo.listed) for ipo, name in names.items()}
    raw = bc.one_row_a_day(rows[rows["name"].isin(set(names.values()))])
    first = [
        r for r in raw.rename(columns={"name": "name_"}).itertuples()
        if (r.name_, r.day.date()) in listed
    ]  # fmt: skip
    raw_open = {r.name_: float(r.open) for r in first}
    raw_average = {r.name_: float(r.turnover / r.volume) for r in first if r.volume > 0}
    turnover = (wide["close"] * wide["volume"]).rolling(20).mean().shift(1)
    days = [d.date() for d in index]
    prices = Prices(days, wide["open"], wide["close"], turnover, raw_open, raw_average)
    return prices, names


def make_calls(period: str) -> list[dict[str, Any]]:
    """Every IPO of one period, whatever its opening gain; the band is judged later."""

    ipos = [i for i in read_list() if (i.listed < NEW_FROM) == (period == "old")]
    prices, names = load(OLD_STORE if period == "old" else bc.STORE, ipos)
    cost = nl.cost_function()
    calls, missing = [], []
    for ipo in ipos:
        call = outcome(ipo, names[ipo], prices, cost)
        if call is None:
            missing.append(f"{ipo.company} {ipo.listed}")
        else:
            calls.append(call)
    print(f"{period}: {len(ipos)} IPOs, {len(calls)} with a 20th close, without: {missing}")
    return calls


def _by_year(calls: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    years = sorted({c["day"].year for c in calls})
    return {str(y): summary([c for c in calls if c["day"].year == y]) for y in years}


def _path(period: str) -> Path:
    return OUT_DIR / f"calls_{period}.json"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", choices=("fetch", "calls", "judge"))
    parser.add_argument("--period", choices=("old", "new"), default="old")
    args = parser.parse_args(argv)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.command == "fetch":
        span = (OLD_DAYS[1] - OLD_DAYS[0]).days + 1
        days = [OLD_DAYS[0] + timedelta(days=i) for i in range(span)]
        print(bc.fetch([d for d in days if d.weekday() < 5], store=OLD_STORE))
        return
    if args.command == "calls":
        text = json.dumps(make_calls(args.period), default=str, indent=0)
        _path(args.period).write_text(text, encoding="utf-8")
        return
    calls = [
        {**c, "day": date.fromisoformat(c["day"])}
        for period in ("old", "new")
        for c in json.loads(_path(period).read_text(encoding="utf-8"))
    ]
    band = in_band(calls, LOW, HIGH)
    report = {
        "generated_at": datetime.now(IST).isoformat(), **judge(calls),
        "bands": {name: summary(in_band(calls, low, high)) for name, low, high in BANDS},
        "all": summary(calls), "by_year": _by_year(band),
        "before_the_auction": summary([c for c in band if c["day"] < AUCTION_FROM]),
        "with_the_auction": summary([c for c in band if c["day"] >= AUCTION_FROM]),
        "ipos_in_band": [
            f"{c['company']} {c['day']} open {c['gain']:+.0%} net {c['net']:+.1%}"
            for c in sorted(band, key=lambda c: c["day"])
        ],
    }  # fmt: skip
    text = json.dumps(report, indent=1, default=str)
    (OUT_DIR / "report.json").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
