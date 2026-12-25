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
WHAT IT CANNOT SAY. This is no second sample: the years and nearly all the calls are the study's. A
fail shows its history was flattered; a pass does not prove the lead.

    python -m tradedesk_lab.convergence_survivors
"""

from __future__ import annotations

import json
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
NEED, WINDOW = cv.VARIANTS["two_in_60"]
MIN_T, BEST, STUDY_CALLS = 2.0, 5, 199
FIELDS = ("open", "high", "close", "volume")
BLANK = {k: [""] for k in (*FIELDS, "low", "prevclose", "turnover")}
Changes = Sequence[tuple[str, str, date]]


def vanished_rows(today: Iterable[str], changes: Changes, store: Path = bc.STORE,
                  first: date = FILES_FROM, last: date = LAST_DAY) -> pd.DataFrame:  # fmt: skip
    """Daily rows, under the company's latest name, of every share that name-wise is not in `today`.
    A name with any row whose ISIN is a fund's (INF) is left out altogether."""

    known, olds, funds, parts = set(today), {old for old, _, _ in changes}, set(), []
    for path in sorted((store / "raw").glob("*/*.csv.gz")):
        day = date.fromisoformat(path.name[:10])
        if not first <= day <= last:
            continue
        rows = pd.read_csv(path, dtype={"symbol": str, "isin": str}, keep_default_na=False,
                           na_values=BLANK)  # fmt: skip
        rows["name"] = [bc.canonical(s, day, changes) if s in olds else s for s in rows["symbol"]]
        funds |= set(rows.loc[rows["isin"].str.startswith("INF"), "name"])
        parts.append(rows[~rows["name"].isin(known)].assign(day=pd.Timestamp(day)))
    frame = pd.concat(parts, ignore_index=True)
    return frame[~frame["name"].isin(funds)]


def with_vanished(
    p: nl.Panels, rows: pd.DataFrame, actions: Mapping[str, Mapping[date, float]]
) -> tuple[nl.Panels, dict[str, str], pd.DataFrame]:
    """The study's panels with a column for each vanished share that ever traded Rs 5 crore in a
    day, the code of each by name, and the days each really traded."""

    busiest = rows.groupby("name")["turnover"].max()
    keep = set(busiest[busiest >= nl.MIN_TURNOVER].index)
    extra, info = ds.added_panels(rows, keep, pd.DatetimeIndex(p.close.index), actions)
    panels = {}
    for k in FIELDS:
        added = extra[k].set_axis(p.close.index, axis=0)
        panels[k] = pd.concat([getattr(p, k).reindex(columns=p.close.columns), added], axis=1)
    codes = {c[len(ds.PREFIX):]: c for c in extra["close"].columns}
    return nl.Panels(**panels), codes, info["traded"].set_axis(p.close.index, axis=0)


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
    deals = renamed(deals, changes, "day")
    stakes, figures = renamed(stakes, changes, "published"), renamed(figures, changes, "published")
    calls["B"] = calls_of(p, codes, deals, stakes, figures)

    rows = vanished_rows(codes, changes)
    everything, gone, traded = with_vanished(
        p, rows, ds.canonical_actions(bc.actions_from_db(), changes)
    )
    stakes += renamed(st.read_stakes(STAKES), changes, "published")
    figures += renamed(rr.read_figures(FIGURES), changes, "published")
    calls["C"] = calls_of(everything, {**gone, **codes}, deals, stakes, figures)

    seen = set(zip(calls["A"]["code"], calls["A"]["day"], strict=True))
    new = calls["C"][[k not in seen for k in zip(calls["C"]["code"], calls["C"]["day"],
                                                  strict=True)]]  # fmt: skip
    names = {code: name for name, code in {**gone, **codes}.items()}
    sessions = list(p.close.index)
    stopped = [
        code in traded.columns and not traded[code].iat[sessions.index(day) + int(held) - 1]
        for code, day, held in zip(new["code"], new["day"], new["days"], strict=True)
    ]
    report = {
        "generated_at": datetime.now(IST).isoformat(), **judge(calls["C"]),
        "panels": {k: summary(c) for k, c in calls.items()},
        "vanished_companies": len(gone), "calls_only_in_c": len(new),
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
