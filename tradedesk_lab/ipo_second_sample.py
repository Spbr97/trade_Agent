"""The IPO finding, read on IPOs it has never seen.

WHY (2026-12-25). ipo_listing.py found that a main-board IPO opening 10-30% over its issue price
keeps rising for 20 sessions: +7.80% over the market, t 3.55, 101 IPOs of 2016-2026. That band was
picked after looking at that history, so only other IPOs can confirm it. The forward trial
(ipo_forward.py) sees about 24 a year: simulated from its own record, its bar is met within three
years in about 65% of cases if the lead is real at full strength, in 18% at half strength. NSE's
daily files reach back to IPOs that study could not score, so the question can be put to them today.

WHO IS ON THE OTHER SIDE. People who were allotted shares and sell at the open to keep a sure gain.
WHY IT COULD FAIL. The band was the best of 20 looks, and nobody knows why the middle should do
better than both ends.

DATA. ipo_second_sample.csv, the 314 main-board IPOs listed on NSE from September 2006 to 13 October
2016. The first study's prices could score nothing before 14 October 2016, so every IPO found is
here, whatever became of it later. The ones it left out after that date are not used: most had a
later split or bonus, companies split after their shares have risen, and simulated with no edge at
all that alone adds 4.5 to 12 points to the first 20 sessions of those picked.
  - Issue prices and dates come from Chittorgarh's IPO pages 1 to 619 and NSE's list of past issues.
    On a first day the exchange prints the issue price as the previous close: it agrees for all but
    Empee Distilleries (440 there, 400 on the page and in the news).
  - Checked the other way round as well: every stock with Rs 5 crore of trading or more on its first
    day in the files is in the list or is not an IPO (a demerger, a fund, a move from BSE).
  - Left out: Gremach (no rows in the files), Tanla and Vaswani (their first day on NSE was not
    their first day of trading; both far outside the band), MCX (listed on BSE only), and offers
    that were withdrawn.
  - Prices are raw prices from NSE's daily files, companies since delisted included.
Only issue prices and first-day rows had been read when this was written: 77 are in the band.

THE RULE. Buy if the listing day opens 10% or more, and under 30%, over the issue price; sell at the
20th close, the listing day's own close being the first. 0.05% slippage each way and today's
delivery charges on Rs 10,000. The opening price decides, but the buyer pays a price that could be
had once it is known:
  - since 20 January 2012 a listing day opens with an auction: 1% over its price (the first trades
    after it stood 0.86% higher on 19 IPOs, ipo_checks.py);
  - before that the printed open was one early trade, and the rest of the day was often far from it
    (Burnpur Cement 2008 opened at 15 and traded around 40): the listing day's average price,
    turnover over volume, which is what buying through that day cost.
Paid that way, the first study's own IPOs (107 by now) lead by +5.2% at 1% over the open, t 2.7, and
by +4.1% at the day's average, t 2.3, both after charges.
LEAD: the net return less the equal-weight liquid market (20-session turnover of Rs 5 crore or more,
delisted stocks included, funds not) from the listing day's open to that close. Splits and bonuses
before 2016 are not on file and only the usual ratios are recognised from the overnight gap. A stock
that opens 22% or more below its last close in those 20 sessions is therefore left out of the market
average: booked as losses, such gaps had lowered it by 0.23 points a window and flattered the lead.

BAR (written 2026-12-25, before any return on these IPOs was computed). Passes only if all hold:
  1. at least 60 IPOs in the band;
  2. mean net above zero, and still above zero for a buyer who pays another 1% more;
  3. mean lead above zero with t >= 2.0, one listing week as one unit (one rule, tested once);
  4. mean lead above zero in both halves, split at the median listing date.
HOW MUCH IT CAN SAY. Drawn on the real listing dates, a worthless rule passes in 1% of cases, a lead
as large as the first study's in 26-50%, one half that size in 7-13%. So a pass says a lot and a
fail says little on its own. And 65 of the 77 listed before the opening auction: a pass shows that
the finding was no accident of the first study's search, not that it holds under today's rules. The
first study and the forward trial speak to those.
CONSEQUENCES. Pass: a proposal to the owner, never an order, and every profit estimate for this lead
uses the smaller of +5.2% and the mean lead found here. Fail: no proposal, and the lead counts as
zero in every profit estimate until the forward trial decides; it is not disproved. Either way the
forward trial runs on unchanged to its own bar, and no other band, hold or entry is judged on these
IPOs. Reported, not judged: the other bands, each year (2008 is the stress year), the years before
and since the auction, the band without its five best, and the lead at the printed open.

AMENDED THE SAME DAY, before the run, after two rounds of independent review. The first version
(commit dfd5d34) had the same rule and bar. Changed: IPOs whose later fate had put them on the list
were dropped and eight missing ones added; weekend sessions, which the files had lacked; the market
average without unrecorded splits and funds; the 1% after the auction; what a fail means. Tried and
dropped, also before the run: letting the day's average price decide as well as pay. It is known
only at the close and stood 7.5% above the open in that band, so it could have added about three
points with no edge at all.

RESULT (2026-12-25, run once, on commit b769231): FAILED parts 2, 3 and 4.
                               IPOs  net/call  won   lead over the market (week t)
  the band, 10-30%               77    -5.8%   36%     -4.9% (t -1.64)
  first half / second half    38/39    -8.4% / -3.3%   -7.6% / -2.5%
  before the auction (2012)      65    -8.3%   31%     -7.8% (t -2.33)
  since the auction              12    +7.9%   67%     +8.7% (t 1.83)
  below the issue price          61    -6.4%   28%     -8.5% (t -2.62)
  0-10%                         120    -8.8%   29%     -8.0% (t -2.45)
  30% and over                   56    -3.8%   43%     -2.1% (t -0.74)
Median -5.0% a call, profit 0.55 of loss, worst -63%, best +86%; paying 1% more, -6.7%. The entry
price is not what fails it: at the printed open the lead is -2.4%. Nor is 2008 alone (12 IPOs,
-24.3% a call): without it the band still loses 2.4%. A recount from the raw daily files with
separate code agrees on every call to within 0.2 points.
So the lead is no general fact about IPOs. The 12 listed under today's rules look like the first
study's, which all were too, so it may belong to those rules; but 12 cannot show that, and this
split was only to be reported. As fixed above: no proposal, and the lead counts as zero in every
profit estimate until the forward trial decides.

    python -m tradedesk_lab.ipo_second_sample fetch    # the daily files, once
    python -m tradedesk_lab.ipo_second_sample run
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
STORE = OUTPUT / "bhavcopy_2006_2016"
STORE_DAYS = (date(2006, 8, 1), date(2016, 11, 15))
SPECIAL_DAYS = tuple(  # weekend sessions for shares (on 11 November 2012 only gold funds traded)
    date.fromisoformat(d)
    for d in ("2006-10-21", "2009-10-17", "2010-02-06", "2012-01-07", "2012-03-03", "2012-04-28",
              "2012-09-08", "2013-05-11", "2013-11-03", "2014-03-22", "2015-02-28", "2016-10-30")
)  # fmt: skip
FIRST_STUDY_FROM = date(2016, 10, 14)
AUCTION_FROM = date(2012, 1, 20)  # SEBI's circular on listing-day call auctions

LOW, HIGH = 0.10, 0.30
HOLD = 20
SLIPPAGE = 0.0005
AFTER_AUCTION = 0.01  # what a buyer pays over the auction's price
WORSE_ENTRY = 0.01
TORN = 0.78  # no daily band is wider than 20%: a lower open is a split or bonus, or a collapse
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
    traded: pd.DataFrame  # False where the close is carried forward from an earlier day
    raw_open: Mapping[str, float]
    raw_average: Mapping[str, float]  # the listing day's turnover over its volume


def read_list(path: Path = LIST) -> list[Ipo]:
    with path.open(encoding="utf-8", newline="") as fh:
        return [
            Ipo(r["company"], r["symbol"], date.fromisoformat(r["listed"]), float(r["issue_price"]),
                r["source"])
            for r in csv.DictReader(fh)
        ]  # fmt: skip


def market_move(p: Prices, entry: int, out: int) -> tuple[float, int]:
    """The average stock that was liquid before `entry`, from that open to that close, and how many
    liquid stocks were left out for a TORN overnight fall in between."""

    move = p.close.iloc[out] / p.open.iloc[entry] - 1
    liquid = (p.turnover.iloc[entry] >= nl.MIN_TURNOVER) & move.notna()
    overnight = p.open.iloc[entry + 1 : out + 1].to_numpy() / p.close.iloc[entry:out].to_numpy()
    torn = pd.Series((overnight < TORN).any(axis=0), index=move.index)
    if not (liquid & ~torn).any():
        raise ValueError(f"no market average on {p.days[entry]}")
    return float(move[liquid & ~torn].mean()), int((liquid & torn).sum())


def outcome(
    ipo: Ipo, name: str, p: Prices, cost: Callable[[float, float], float]
) -> dict[str, Any] | None:
    """One IPO by the rule, or None if its listing day or its 20th close is not in the data."""

    if name not in p.close.columns or ipo.listed not in p.days:
        return None
    entry = p.days.index(ipo.listed)
    out = entry + HOLD - 1
    opened, average = p.raw_open.get(name, math.nan), p.raw_average.get(name, math.nan)
    if out >= len(p.days) or not (opened > 0 and average > 0):  # NaN fails too
        return None
    scale = opened / float(p.open[name].iloc[entry])  # undoes later splits: that day's rupees
    last = float(p.close[name].iloc[out]) * scale

    def net(price: float) -> float:
        spent, got = price * (1 + SLIPPAGE), last * (1 - SLIPPAGE)
        return got / spent - 1 - cost(spent, got)

    paid = opened * (1 + AFTER_AUCTION) if ipo.listed >= AUCTION_FROM else average
    market, left_out = market_move(p, entry, out)
    return {
        "company": ipo.company, "symbol": ipo.symbol, "day": ipo.listed,
        "gain": round(opened / ipo.issue - 1, 9),  # 52.80 on an issue at 48 is 10%, not 9.99...%
        "net": net(paid), "net_worse_entry": net(paid * (1 + WORSE_ENTRY)),
        "market": market, "excess": net(paid) - market,
        "excess_printed_open": net(opened) - market,
        "market_left_out": left_out, "stale_exit": not bool(p.traded[name].iloc[out]),
    }  # fmt: skip


def in_band(
    calls: Sequence[Mapping[str, Any]], low: float = LOW, high: float = HIGH
) -> list[Mapping[str, Any]]:
    return [c for c in calls if low <= c["gain"] < high]


def summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"ipos": 0}
    frame = pd.DataFrame(rows)
    lead, t, weeks = nl.week_t(frame)
    at_open, t_open, _ = nl.week_t(frame.assign(excess=frame["excess_printed_open"]))
    nets = sorted(frame["net"])
    return {
        "ipos": len(frame), "win_rate": float((frame["net"] > 0).mean()),
        "mean_net": float(np.mean(nets)), "median_net": float(np.median(nets)),
        "mean_net_worse_entry": float(frame["net_worse_entry"].mean()),
        "mean_net_without_best_five": float(np.mean(nets[:-BEST])) if len(nets) > BEST else None,
        "mean_market": float(frame["market"].mean()), "mean_lead": lead, "t_lead": t,
        "weeks": weeks, "mean_lead_at_printed_open": at_open, "t_at_printed_open": t_open,
        "profit_to_loss": sum(n for n in nets if n > 0)
        / max(1e-9, -sum(n for n in nets if n < 0)), "worst": nets[0], "best": nets[-1],
        "stale_exits": int(frame["stale_exit"].sum()),
        "mean_market_left_out": float(frame["market_left_out"].mean()),
    }  # fmt: skip


def halves(rows: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    days = sorted(r["day"] for r in rows)
    middle = days[len(days) // 2]
    return (summary([r for r in rows if r["day"] < middle]),
            summary([r for r in rows if r["day"] >= middle]))  # fmt: skip


def judge(calls: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    band = in_band(calls)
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


def wanted_days() -> list[date]:
    span = (STORE_DAYS[1] - STORE_DAYS[0]).days + 1
    days = (STORE_DAYS[0] + timedelta(days=i) for i in range(span))
    return [d for d in days if d.weekday() < 5 or d in SPECIAL_DAYS]


def holes() -> list[str]:
    """Days neither saved nor known to have no file: each would sell some IPO a session late."""

    none = set((STORE / "missing.txt").read_text(encoding="utf-8").split())
    unsaved = [d.isoformat() for d in wanted_days() if not bc.day_path(d, STORE).exists()]
    return [d for d in unsaved if d not in none]


def load(ipos: Sequence[Ipo]) -> tuple[Prices, dict[Ipo, str]]:
    """Panels of every stock that was ever liquid plus the IPOs, and each IPO's name in them."""

    changes = bc.read_changes(bc.STORE / "symbolchange.csv")
    names = {ipo: bc.canonical(ipo.symbol, ipo.listed, changes) for ipo in ipos}
    if len(set(names.values())) != len(ipos):
        raise ValueError("two IPOs share one name in the files")
    rows = bc.read_rows(STORE)
    rows["name"] = ds.canonical_names(rows, changes)
    index = pd.DatetimeIndex(sorted(rows["day"].unique()))
    funds = set(rows.loc[rows["isin"].fillna("").str.startswith("INF"), "name"])
    busiest = rows.groupby("name")["turnover"].max()  # never this busy in a day: never liquid
    keep = (set(busiest[busiest >= nl.MIN_TURNOVER].index) - funds) | set(names.values())
    actions = ds.canonical_actions(bc.actions_from_db(), changes)
    panels, info = ds.added_panels(rows, keep, index, actions)
    panels["traded"], cut = info["traded"], len(ds.PREFIX)
    kinds = ("open", "close", "volume", "traded")
    wide = {k: panels[k].rename(columns=lambda c: c[cut:]) for k in kinds}
    listed = {(name, ipo.listed) for ipo, name in names.items()}
    raw = bc.one_row_a_day(rows[rows["name"].isin(set(names.values()))])
    first = [
        r for r in raw.rename(columns={"name": "name_"}).itertuples()
        if (r.name_, r.day.date()) in listed
    ]  # fmt: skip
    raw_open = {r.name_: float(r.open) for r in first}
    raw_average = {r.name_: float(r.turnover / r.volume) for r in first if r.volume > 0}
    turnover = (wide["close"] * wide["volume"]).rolling(20).mean().shift(1)
    prices = Prices([d.date() for d in index], wide["open"], wide["close"], turnover,
                    wide["traded"], raw_open, raw_average)  # fmt: skip
    return prices, names


def report(calls: Sequence[Mapping[str, Any]], missing: Sequence[str]) -> dict[str, Any]:
    band = in_band(calls)
    years = sorted({r["day"].year for r in band})
    return {
        "generated_at": datetime.now(IST).isoformat(), **judge(calls),
        "bands": {name: summary(in_band(calls, low, high)) for name, low, high in BANDS},
        "by_year": {str(y): summary([r for r in band if r["day"].year == y]) for y in years},
        "before_the_auction": summary([r for r in band if r["day"] < AUCTION_FROM]),
        "since_the_auction": summary([r for r in band if r["day"] >= AUCTION_FROM]),
        "ipos": len(calls), "without_a_20th_close": list(missing),
        "ipos_in_band": [
            f"{r['company']} {r['day']} opened {r['gain']:+.0%} net {r['net']:+.1%}"
            for r in sorted(band, key=lambda r: r["day"])
        ],
    }  # fmt: skip


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", choices=("fetch", "run"))
    args = parser.parse_args(argv)
    if args.command == "fetch":
        print(bc.fetch(wanted_days(), store=STORE))
        return
    if missing := holes():
        raise SystemExit(f"fetch again, no file for {missing}")
    ipos = read_list()
    prices, names = load(ipos)
    cost = nl.cost_function()
    results = {ipo: outcome(ipo, names[ipo], prices, cost) for ipo in ipos}
    calls = [r for r in results.values() if r]
    found = report(calls, [f"{i.company} {i.listed}" for i, r in results.items() if not r])
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, content in (("calls", calls), ("report", found)):
        text = json.dumps(content, indent=1, default=str)
        (OUT_DIR / f"{name}.json").write_text(text, encoding="utf-8")
    print(json.dumps(found, indent=1, default=str))


if __name__ == "__main__":
    main()
