"""Convergence without survivorship: does the lead hold with the vanished companies put back?

WHY (2026-12-25). After the IPO lead failed on older IPOs, convergence is the strongest lead left:
199 calls, +6.75% a call after charges, +5.88% over the market, week t 3.28 (convergence.py). Its
prices come from INDstocks, which holds only companies listed today, and only their filings were
read. A company that a fund bought, that reported strong results and then collapsed or was merged
away is missing, and the market the calls are measured against is made of survivors too. Putting
such companies back took drift's t from 2.21 to 1.42 (drift_survivors.py).

DATA. Prices of every main-board share (EQ, BE, BZ, no funds) that today's INDstocks list leaves out
and that ever traded Rs 5 crore in a day, from NSE's daily files, adjusted as drift_survivors does
it. The shareholding and results filings of those that were liquid at some time since January 2020
were read for this check by the two studies' own parsers, into data/m14_m18/convergence_survivors/;
the studies' and the nightly trial's own files are untouched. Bulk deals are listed under the symbol
of their day, so a renamed company's earlier deals had been missed as well.
  A  as the study           INDstocks prices, today's symbols (must reproduce its 199 calls)
  B  + renames              A, each deal and filing under the name its company trades under today
  C  + vanished companies   B, with their prices, deals and filings; they also enter the market
                            average and the equally strong peers. A share that stops trading during
                            a call is sold at its last traded close (counted; for a merger about
                            right, for a suspension too kind).

RULE, unchanged: two kinds of evidence within 60 sessions (a domestic fund's one-sided bulk buy, FPI
and mutual funds each up 0.25+ points, strong results opening 3%+ up), a liquid stock, bought at
that open, sold at the 60th close, 0.05% slippage each way, a Rs 10,000 trade's delivery charges.
Entries before 17 August 2026 only: later calls belong to convergence_forward.py.

BAR (written 2026-12-25, before any return on a vanished company was computed). The three parts
drift had to meet, on C:
  1. mean net per call above zero;
  2. mean lead over the market above zero with t >= 2.0, one entry week as one unit;
  3. mean lead above zero in both halves, split at the median entry date.
CONSEQUENCES. Pass: convergence stays the first candidate and every profit estimate uses C's figures
from now on. Fail: its lead counts as zero in every profit estimate until its forward trial decides,
as with the IPOs. The forward trial runs on unchanged either way. No other panel, window, hold or
signal is tried. Reported, not judged: the study's own six-part bar on each panel, each year, C
without its five best, and the calls that only C has.
AMENDED 2026-12-26, before the run, having seen names, dates and counts (A 199 calls, B 205, C 213)
and never a return. The rule and the bar are as first written; the data are repaired. The exchange's
rename list has gaps: a missing name whose ISIN a listed company carries later (8 of them), or whose
daily moves are a listed share's own (11), is that share's old symbol and not a loss. Rights
entitlements are not companies. EASEMYTRIP, MAXESTATES and TDPOWERSYS are listed today, but the
store lacks 200 to 1,100 of their liquid sessions, so C reads them whole from the exchange's files.
INDstocks divides old prices by later splits but not the old volumes, so close x volume understates
every share that split later: 6% of the liquid share-days of 2021-22 fell under the Rs 5 crore floor
for that alone, mostly shares that had since risen, which lowers the market average and flatters any
lead over it. C takes each day's traded value from the exchange's files, funds left out: five more
calls qualify and one of the study's moves six weeks earlier.
WHAT IT CANNOT SAY. This is no second sample: the years and nearly all the calls are the study's. A
fail shows its history was flattered; a pass does not prove the lead.

RESULT (2026-12-26, the one run, on 3c60532): PASSES all three parts. C has 213 calls: +7.00% a call
after charges, 55% won, median +2.3%, profit 2.32 times loss; over the market +4.92% a call, +5.46%
by entry week, t 3.03, halves +5.9% and +4.6%; +5.3% a call without its five best. A t 3.28, B 3.03.
A recount from the exchange's raw files, by separate code that uses nothing of this repo, finds the
same +7.00%, +4.99% a call over the market and t 3.08, and passes too. The 15 calls only C has make
+11.2% with 7 won: STLTECH (+90%) and TARIL (+57%) carry them.
By year, net a call: 2022 -3.4% (16 calls), 2023 +17.3% (33), 2024 +5.1% (70), 2025 +3.7% (58),
2026 +5.7% (31). Since January 2024 the 159 calls make +4.7%, 48% won, profit 1.8 times loss.
So missing companies did not make the lead. It still rests on the years its signals were picked in,
and only the forward trial can prove it.

    python -m tradedesk_lab.convergence_survivors
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tradedesk.broker.indstocks.models import IST
from tradedesk_lab import bhavcopy as bc
from tradedesk_lab import bulk_block_deals as bb
from tradedesk_lab import convergence as cv
from tradedesk_lab import drift_survivors as ds
from tradedesk_lab import event_studies as es
from tradedesk_lab import institutional_stakes as st
from tradedesk_lab import new_listings as nl
from tradedesk_lab import results_reading as rr
from tradedesk_lab.artifacts import OUTPUT

OUT_DIR = OUTPUT / "convergence_survivors"
STAKES, FIGURES = OUT_DIR / "stakes.jsonl", OUT_DIR / "figures.jsonl"
FILES_FROM = date(2019, 10, 1)  # 60 sessions of prior strength before the first possible call
LAST_DAY = date(2026, 11, 13)  # the last saved daily file
ENTRIES_BEFORE = date(2026, 8, 17)
CUT_SHORT = ("EASEMYTRIP", "MAXESTATES", "TDPOWERSYS")  # the store lacks 200+ liquid sessions
NEED, WINDOW = cv.VARIANTS["two_in_60"]
MIN_T, BEST, STUDY_CALLS = 2.0, 5, 199
FIELDS = ("open", "high", "close", "volume")
BLANK = {k: [""] for k in (*FIELDS, "low", "prevclose", "turnover")}
Changes = Sequence[tuple[str, str, date]]


def vanished_rows(
    today: Iterable[str], changes: Changes, store: Path = bc.STORE,
    first: date = FILES_FROM, last: date = LAST_DAY,
) -> tuple[pd.DataFrame, list[tuple[str, str, date]], pd.DataFrame]:  # fmt: skip
    """Daily rows, under the company's latest name, of every share whose name is not in `today`, and
    the renames the exchange's own list lacks: a missing name whose ISIN a listed name carries later
    is that company's old symbol, not a loss. Funds (ISIN INF...) and rights entitlements, which
    trade for a few days before a rights issue (security type 20), are left out. With them, close x
    volume of every share each day, a row a day and a column a name."""

    known, olds, funds, parts = set(today), {old for old, _, _ in changes}, set(), []
    value: dict[date, pd.Series] = {}
    seen: dict[str, dict[str, date]] = defaultdict(dict)  # ISIN -> each name -> its first day
    for path in sorted((store / "raw").glob("*/*.csv.gz")):
        day = date.fromisoformat(path.name[:10])
        if not first <= day <= last:
            continue
        rows = pd.read_csv(path, dtype={"symbol": str, "isin": str}, keep_default_na=False,
                           na_values=BLANK)  # fmt: skip
        rows["name"] = [bc.canonical(s, day, changes) if s in olds else s for s in rows["symbol"]]
        fund, rights = rows["isin"].str.startswith("INF"), rows["isin"].str[7:9] == "20"
        funds |= set(rows.loc[fund | rights, "name"])
        value[day] = (rows["close"] * rows["volume"]).groupby(rows["name"]).max()
        for isin, name in zip(rows["isin"], rows["name"], strict=True):
            if isin:
                seen[isin].setdefault(name, day)
        parts.append(rows[~rows["name"].isin(known)].assign(day=pd.Timestamp(day)))
    links = [
        (old, new, names[new])
        for names in seen.values() for old in names for new in names
        if old not in known | funds and new in known and names[new] > names[old]
    ]  # fmt: skip
    frame = pd.concat(parts, ignore_index=True)
    frame = frame[~frame["name"].isin(funds | {old for old, _, _ in links})]
    return frame, links, pd.DataFrame(value).T.drop(columns=sorted(funds))


def same_shares(listed: pd.DataFrame, added: pd.DataFrame, traded: pd.DataFrame) -> dict[str, str]:
    """Added column -> the listed column that made the same daily moves (within 0.1 points) on 95%
    or more of 20 or more shared days on which the added one moved: one share, renamed and given a
    new ISIN at once. Moves, not prices: a split may be on file under one of the two names only."""

    theirs, out = listed.pct_change(fill_method=None).to_numpy(float), {}
    for code in added.columns:
        own = added[code].where(traded[code]).pct_change(fill_method=None).to_numpy(float)
        on = np.abs(own) > 0.001  # false on a day without trading; a still price proves nothing
        shared = np.isfinite(theirs[on]).sum(axis=0)
        equal = (np.abs(theirs[on] - own[on][:, None]) < 0.001).sum(axis=0)
        share = np.where(shared >= 20, equal / np.maximum(shared, 1), 0.0)
        if share.size and share.max() >= 0.95:
            out[code] = str(listed.columns[int(share.argmax())])
    return out


def with_vanished(
    p: nl.Panels, rows: pd.DataFrame, actions: Mapping[str, Mapping[date, float]]
) -> tuple[nl.Panels, dict[str, str], dict[str, str], pd.DataFrame]:
    """The study's panels with a column for each vanished share that ever traded Rs 5 crore in a
    day; the code of each by name; the listed code of each name that is a listed share after all
    (it gets no column); and the days each really traded."""

    busiest = rows.groupby("name")["turnover"].max()
    keep = set(busiest[busiest >= nl.MIN_TURNOVER].index)
    extra, info = ds.added_panels(rows, keep, pd.DatetimeIndex(p.close.index), actions)
    traded = info["traded"].set_axis(p.close.index, axis=0)
    same = same_shares(p.close, extra["close"], traded)
    cut, gone = len(ds.PREFIX), [c for c in extra["close"].columns if c not in same]
    panels = {}
    for k in FIELDS:
        added = extra[k][gone].set_axis(p.close.index, axis=0)
        panels[k] = pd.concat([getattr(p, k).reindex(columns=p.close.columns), added], axis=1)
    return (nl.Panels(**panels), {c[cut:]: c for c in gone},
            {c[cut:]: listed for c, listed in same.items()}, traded[gone])  # fmt: skip


def with_traded_value(p: nl.Panels, value: pd.DataFrame, names: Mapping[str, str]) -> nl.Panels:
    """The panels with every volume restated so that close x volume is what the exchange's file says
    was traded that day, whatever split came later. `names` maps each name a share has had to its
    column, today's name last. A column without a name there (a fund, a share still on the SME
    platform) has no value, so it is not liquid."""

    found: dict[str, pd.Series] = {}
    for name, code in names.items():
        if name in value.columns:
            found[code] = value[name].combine_first(found[code]) if code in found else value[name]
    traded = pd.DataFrame(found).reindex(index=p.close.index, columns=p.close.columns)
    return nl.Panels(p.open, p.high, p.close, traded / p.close)


def without(p: nl.Panels, codes: Iterable[str]) -> nl.Panels:
    """The panels less these columns, so that a share read from the exchange's files stands once."""

    return nl.Panels(**{k: getattr(p, k).drop(columns=list(codes)) for k in FIELDS})


def renamed(rows: Iterable[Mapping[str, Any]], changes: Changes, day: str) -> list[dict[str, Any]]:
    """Each row under the name its company trades under today; `day` is the row's date field."""

    olds = {old for old, _, _ in changes}
    out = []
    for r in rows:
        row = dict(r)
        if row["symbol"] in olds:
            on = date.fromisoformat(str(row[day])[:10])
            row["symbol"] = bc.canonical(row["symbol"], on, changes)
        out.append(row)
    return out


def calls_of(
    p: nl.Panels, codes: Mapping[str, str], deals: list[Any], stakes: list[Any],
    figures: list[Any], before: date = ENTRIES_BEFORE,
) -> pd.DataFrame:  # fmt: skip
    """The study's calls on these panels, by its own functions."""

    sessions, measure = list(p.close.index), rr.Measure(p)
    events = [
        *cv.fund_bulk_events(deals, sessions, codes),
        *cv.both_up_events(stakes, sessions, codes),
        *cv.loud_strong_events(rr.one_per_quarter(figures), measure, sessions, codes),
    ]
    events = [x for x in events if cv.liquid_at(measure, x[0], x[1])]
    calls = cv.calls_for(measure, cv.convergent(events, NEED, WINDOW))
    kinds = [
        "+".join(sorted({k for c, when, k in events if c == code and e - WINDOW < when <= e}))
        for code, e in zip(calls["code"], map(sessions.index, calls["day"]), strict=True)
    ]
    return calls.assign(kinds=kinds)[calls["day"] < before].reset_index(drop=True)


def judge(calls: pd.DataFrame) -> dict[str, Any]:
    if calls.empty:
        return {"passed": False, "parts": {}}
    s = nl.judge(calls)
    parts = {
        "1 money after charges": s["mean_net"] > 0,
        "2 lead over the market": s["mean_excess_week"] > 0 and s["t_excess"] >= MIN_T,
        "3 both halves": all(h > 0 for h in s["halves_excess"]),
    }
    return {"passed": all(parts.values()), "parts": parts}


def summary(calls: pd.DataFrame) -> dict[str, Any]:
    """The study's own six-part reading, with the figures a profit estimate needs beside it."""

    if calls.empty:
        return {"calls": 0}
    nets = np.sort(calls["net"].to_numpy(float))
    years = pd.Series([d.year for d in calls["day"]], index=calls.index)
    return {
        **st.judge(calls), "mean_excess": float(calls["excess"].mean()),
        "worst": float(nets[0]), "best": float(nets[-1]),
        "profit_to_loss": float(nets[nets > 0].sum() / max(1e-9, -nets[nets < 0].sum())),
        "mean_net_without_best_five": float(nets[:-BEST].mean()) if len(nets) > BEST else None,
        "by_year": {
            str(y): {"calls": len(g), "mean_net": float(g["net"].mean()),
                     "mean_excess": float(g["excess"].mean())}
            for y, g in calls.groupby(years)
        },
    }  # fmt: skip


def main() -> None:
    if not (STAKES.exists() and FIGURES.exists()):
        raise SystemExit("the vanished companies' filings have not been read")
    full = nl.load()
    kept = [d for d in full.close.index if d <= LAST_DAY]
    p = nl.Panels(**{k: getattr(full, k).loc[kept] for k in FIELDS})
    codes, changes = es.symbols(), bc.read_changes(bc.STORE / "symbolchange.csv")
    deals, stakes, figures = bb.read_store(), st.read_stakes(), rr.read_figures()
    calls = {"A": calls_of(p, codes, deals, stakes, figures)}
    if len(calls["A"]) != STUDY_CALLS:
        print(f"NOTE: A has {len(calls['A'])} calls, the study had {STUDY_CALLS}", flush=True)
    rows, links, value = vanished_rows(set(codes) - set(CUT_SHORT), changes)
    changes = sorted([*changes, *links], key=lambda c: c[2])
    everything, gone, same, traded = with_vanished(
        without(p, [codes[n] for n in CUT_SHORT]), rows,
        ds.canonical_actions(bc.actions_from_db(), changes),
    )  # fmt: skip
    codes = {**same, **codes}
    old_names = {old: codes[new] for old, new, _ in links}
    everything = with_traded_value(everything, value, {**old_names, **codes, **gone})
    deals = renamed(deals, changes, "day")
    stakes, figures = renamed(stakes, changes, "published"), renamed(figures, changes, "published")
    calls["B"] = calls_of(p, codes, deals, stakes, figures)
    stakes += renamed(st.read_stakes(STAKES), changes, "published")
    figures += renamed(rr.read_figures(FIGURES), changes, "published")
    calls["C"] = calls_of(everything, {**codes, **gone}, deals, stakes, figures)

    names = {code: name for name, code in (*codes.items(), *gone.items())}
    a, c = (list(zip(calls[k]["code"].map(names), calls[k]["day"], strict=True)) for k in "AC")
    new = calls["C"][[call not in set(a) for call in c]]
    sessions = list(p.close.index)
    stopped = [
        code in traded.columns and not traded[code].iat[sessions.index(day) + int(held) - 1]
        for code, day, held in zip(new["code"], new["day"], new["days"], strict=True)
    ]
    report = {
        "generated_at": datetime.now(IST).isoformat(), **judge(calls["C"]),
        "panels": {k: summary(c) for k, c in calls.items()},
        "vanished_companies": len(gone) - len(CUT_SHORT), "read_from_the_exchange": CUT_SHORT,
        "renames_found_by_isin": [f"{o} {n}" for o, n, _ in links],
        "renames_found_by_moves": {o: names[c] for o, c in same.items()},
        "a_calls_not_in_c": [f"{n} {d}" for n, d in a if (n, d) not in set(c)],
        "calls_only_in_c": len(new),
        "only_in_c": summary(new), "sold_at_a_last_traded_close": int(sum(stopped)),
        "their_calls": [
            f"{names[c]} {d} {k} net {n:+.1%} lead {x:+.1%}" + (" (stopped trading)" if s else "")
            for c, d, k, n, x, s in zip(new["code"], new["day"], new["kinds"], new["net"],
                                        new["excess"], stopped, strict=True)
        ],
    }  # fmt: skip
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=1, default=str)
    (OUT_DIR / "report.json").write_text(text, encoding="utf-8")
    pd.concat([c.assign(panel=k) for k, c in calls.items()]).to_csv(
        OUT_DIR / "calls.csv", index=False
    )
    print(text)


if __name__ == "__main__":
    main()
