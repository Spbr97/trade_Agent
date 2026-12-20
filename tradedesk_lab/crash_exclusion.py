"""Drift's crash calls: would skipping stocks already under surveillance or already broken have
avoided the large losses without costing the book its winners?

WHY (2026-12-12). drift_survivors.py put the delisted and renamed stocks back and found the 46
calls that only exist in that fuller history lost 1.37% a call: Jet Airways 2018 -39%, DHFL 2019
-34%, Ujjivan, Reliance Capital, Future Retail. Those few large losses are what pushed drift's
lead over the market below t 2.0. If a rule known at the signal close had marked such stocks, the
book could skip them. The owner asked for this test on 2026-12-12. Research only: no call, alert
or live rule changes; a pass is a proposal for the owner.

WHAT CAN BE TESTED. Promoter pledges and NSE's ASM/GSM lists would be the natural flags, but no
history of either is stored, and NSE's website now blocks the server. Two flags can be built
point-in-time from data already in the store, and only these two are tried:
  surveillance  the stock traded in NSE's BE or BZ series (trade-for-trade settlement, where NSE
                moves stocks under surveillance or failing listing rules) on any of the 250
                sessions up to and including the signal session (bhavcopy rows);
  broken        the signal close is under half the stock's highest close of the 250 sessions
                before it (adjusted closes of the survivor-free panel), a price already
                collapsing whatever the results said.
A third rule, either flag, is reported and judged too. Nothing else is tried after the run.

CALLS. Drift's survivor-free calls (drift_survivors panel C, built through
drift_months.build_calls unchanged). The INDstocks-only calls are reported, not judged.

BAR (written 2026-12-12, before any figure was computed). A flag is adopted as a skip mark only
if all of these hold on panel C, comparing the ten-slot Rs 1 lakh book with flagged calls skipped
against the same book without the skip, each the median of 200 runs with same-session calls in a
random order (seed 20261212):
  1. flagged calls lose money on average (mean net after the 0.564% round trip below zero);
  2. the skipping book makes more rupees over the whole period, and in both halves (split at the
     middle call by entry session);
  3. its worst fall from a peak is no larger, and its worst single trade is no worse;
  4. the flag marks no more than 15% of the calls, so it cannot quietly become a new strategy.
If more than one passes, the one with the most rupees is proposed. Rupees are before tax.

RESULT (2026-12-20). No flag passes, on 1,658 calls: the flagged calls make money. Surveillance
marks 61 (+1.53% a call against +1.28% for the rest, fewer rupees without them), broken 32
(+0.64%; skipping them gives Rs 87,685 against Rs 85,056, but they are not losers), either 89
(+1.07%). A few crashes are not foretold by these flags.

Run on the server, where the DuckDB store and the bhavcopy files live:

    python -m tradedesk_lab.crash_exclusion
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from tradedesk.broker.indstocks.models import IST
from tradedesk_lab.artifacts import OUTPUT

OUT_DIR = OUTPUT / "crash_exclusion"
AMOUNT = 10_000.0
LOOKBACK = 250
BROKEN_SHARE = 0.5
TRADE_FOR_TRADE = ("BE", "BZ")
MAX_FLAGGED = 0.15
SHUFFLES = 200
SEED = 20261212
FLAGS = ("surveillance", "broken", "either")


def trade_for_trade(rows: pd.DataFrame, index: pd.Index) -> pd.DataFrame:
    """Days x names: True where the stock traded only in a BE/BZ series that day."""

    frame = rows.assign(t2t=rows["series"].isin(TRADE_FOR_TRADE))
    daily = frame.groupby(["day", "name"])["t2t"].min().unstack("name")
    return daily.reindex(index).eq(True)


def recently(flags: pd.DataFrame, window: int = LOOKBACK) -> pd.DataFrame:
    """True where the flag held on any of the last `window` sessions, today included."""

    return flags.astype(float).rolling(window, min_periods=1).max().fillna(0.0).astype(bool)


def broken(
    closes: pd.DataFrame, window: int = LOOKBACK, share: float = BROKEN_SHARE
) -> pd.DataFrame:
    """True where today's close is under `share` of the highest close of the `window` sessions
    before it (today excluded)."""

    peak = closes.shift(1).rolling(window, min_periods=20).max()
    return (closes < share * peak).fillna(False)


def flag_calls(calls: pd.DataFrame, surveillance: pd.DataFrame, broke: pd.DataFrame,
               name_of: Mapping[str, str]) -> pd.DataFrame:  # fmt: skip
    """Each call's flags at its signal session (the session before entry)."""

    out = calls.copy()
    signal = out["entry_i"].to_numpy(int) - 1
    s_col = {n: j for j, n in enumerate(surveillance.columns)}
    b_col = {c: j for j, c in enumerate(broke.columns)}
    s_arr, b_arr = surveillance.to_numpy(), broke.to_numpy()
    sv, br = [], []
    for code, i in zip(out["code"], signal, strict=True):
        name = name_of.get(code)
        sv.append(bool(name in s_col and s_arr[i, s_col[name]]))
        br.append(bool(code in b_col and b_arr[i, b_col[code]]))
    out["surveillance"] = sv
    out["broken"] = br
    out["either"] = out["surveillance"] | out["broken"]
    return out


def worst_fall(inr_by_exit: np.ndarray) -> float:
    curve = np.concatenate(([0.0], np.cumsum(inr_by_exit)))
    return float(np.max(np.maximum.accumulate(curve) - curve))


def book_figures(held: pd.DataFrame, split: int) -> dict[str, float]:
    held = held.sort_values("exit_i", kind="stable")
    inr = held["net"].to_numpy(float) * AMOUNT
    early = held["entry_i"].to_numpy() < split
    return {
        "rupees": float(inr.sum()), "first_half": float(inr[early].sum()),
        "second_half": float(inr[~early].sum()), "worst_fall": worst_fall(inr),
        "worst_trade": float(inr.min()) if len(inr) else 0.0, "trades": float(len(inr)),
    }  # fmt: skip


def judge(flagged_mean: float, share: float, skip: Mapping[str, float],
          base: Mapping[str, float]) -> dict[str, Any]:  # fmt: skip
    fails = []
    if not flagged_mean < 0:
        fails.append(f"flagged calls average {flagged_mean:+.2%}, not a loss")
    if not skip["rupees"] > base["rupees"]:
        fails.append("no more rupees over the whole period")
    if not (skip["first_half"] > base["first_half"] and skip["second_half"] > base["second_half"]):
        fails.append("not ahead in both halves")
    if skip["worst_fall"] > base["worst_fall"] + 1e-6:
        fails.append("a deeper worst fall")
    if skip["worst_trade"] < base["worst_trade"] - 1e-6:
        fails.append("a worse single trade")
    if share > MAX_FLAGGED:
        fails.append(f"marks {share:.0%} of calls, above {MAX_FLAGGED:.0%}")
    return {"passed": not fails, "fails": fails}


def study(
    calls: pd.DataFrame,
    shuffles: int = SHUFFLES,
    seed: int = SEED,
    book: Callable[[pd.DataFrame], pd.DataFrame] | None = None,
) -> dict[str, Any]:
    """Each flag against the unflagged book over shuffled same-session orders."""

    from tradedesk_lab import drift_months as dm

    make_book = book or dm.book
    live = calls[~calls["marked"].astype(bool)]
    split = int(live["entry_i"].median()) if len(live) else 0
    rng = np.random.default_rng(seed)
    runs: dict[str, list[dict[str, float]]] = {k: [] for k in ("base", *FLAGS)}
    for _ in range(shuffles):
        order = calls.assign(_r=rng.random(len(calls))).sort_values(["entry_i", "_r"],
                                                                     kind="stable")  # fmt: skip
        order = order.drop(columns="_r")
        runs["base"].append(book_figures(make_book(order), split))
        for flag in FLAGS:
            skipped = order.assign(marked=order["marked"].astype(bool) | order[flag])
            runs[flag].append(book_figures(make_book(skipped), split))
    middle = {k: {f: float(np.median([r[f] for r in v])) for f in v[0]} for k, v in runs.items()}
    out: dict[str, Any] = {"calls": int(len(live)), "base_book": middle["base"], "flags": {}}
    for flag in FLAGS:
        hit = live[live[flag]]
        mean = float(hit["net"].mean()) if len(hit) else 0.0
        share = len(hit) / len(live) if len(live) else 0.0
        out["flags"][flag] = {
            "flagged_calls": int(len(hit)), "share": round(share, 3),
            "flagged_mean_net": round(mean, 4),
            "kept_mean_net": round(float(live[~live[flag]]["net"].mean()), 4) if len(live) else 0,
            "worst_flagged": [
                {"code": c, "net": round(float(n), 3)}
                for c, n in hit.nsmallest(5, "net")[["code", "net"]].itertuples(index=False)
            ],
            "book": middle[flag],
            "verdict": judge(mean, share, middle[flag], middle["base"]),
        }  # fmt: skip
    passing = {k: v for k, v in out["flags"].items() if v["verdict"]["passed"]}
    out["proposed"] = max(passing, key=lambda k: passing[k]["book"]["rupees"]) if passing else None
    return out


def run(shuffles: int = SHUFFLES) -> dict[str, Any]:
    from tradedesk_lab import bhavcopy as bc
    from tradedesk_lab import drift_months as dm
    from tradedesk_lab import drift_survivors as ds
    from tradedesk_lab import drift_timing as dt
    from tradedesk_lab import edge_hunt as eh
    from tradedesk_lab import multiday_rotation as mr

    p = eh.load_panels(dt.DB)
    highs = mr.load(dt.DB)["high"].reindex(index=p["close"].index, columns=p["close"].columns)
    index = p["close"].index
    changes = bc.read_changes(bc.STORE / "symbolchange.csv")
    rows = bc.read_rows()
    rows["name"] = ds.canonical_names(rows, changes)
    rows = rows[(rows["day"] >= index[0]) & (rows["day"] <= index[-1])]
    events = p["events"].copy()
    events["symbol"] = ds.canonical_names(events, changes, "symbol", "event_date")
    missing = set(rows["name"].unique()) - set(p["symbols"])
    extra, _ = ds.added_panels(rows, missing, index,
                               ds.canonical_actions(bc.actions_from_db(), changes))  # fmt: skip
    base = {k: p[k].reindex(columns=p["close"].columns) for k in ("open", "volume")}
    symbols = {**{n: ds.PREFIX + n for n in missing}, **p["symbols"]}
    everything: dict[str, Any] = {
        **p, "events": events, "symbols": symbols,
        "close": pd.concat([p["close"], extra["close"]], axis=1),
        **{k: pd.concat([base[k], extra[k]], axis=1) for k in ("open", "volume")},
    }  # fmt: skip
    highs_c = pd.concat([highs, extra["high"]], axis=1)
    name_of = {code: name for name, code in symbols.items()}
    surveillance = recently(trade_for_trade(rows, pd.DatetimeIndex(index)))
    broke_c = broken(everything["close"])
    broke_a = broken(p["close"])
    report: dict[str, Any] = {
        "generated_at": datetime.now(IST).isoformat(),
        "from": str(index[0]), "to": str(index[-1]),
        "survivor_free": study(flag_calls(dm.build_calls(everything, highs_c), surveillance,
                                          broke_c, name_of), shuffles),
        "indstocks_only": study(flag_calls(dm.build_calls(p, highs), surveillance, broke_a,
                                           name_of), shuffles),
    }  # fmt: skip
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "report.json").write_text(json.dumps(report, indent=1, default=str), "utf-8")
    return report


def main() -> None:
    report = run()
    print(f"{report['from']} to {report['to']}")
    for key in ("survivor_free", "indstocks_only"):
        r = report[key]
        print(f"{key}: {r['calls']} calls, base book Rs {r['base_book']['rupees']:+,.0f}")
        for flag, f in r["flags"].items():
            v = f["verdict"]
            print(f"  {flag}: {f['flagged_calls']} flagged ({f['share']:.0%}), "
                  f"mean {f['flagged_mean_net']:+.2%} vs kept {f['kept_mean_net']:+.2%}; book "
                  f"Rs {f['book']['rupees']:+,.0f}, worst fall Rs {f['book']['worst_fall']:,.0f} "
                  f"vs Rs {r['base_book']['worst_fall']:,.0f} "
                  + ("PASS" if v["passed"] else f"FAIL {v['fails']}"))  # fmt: skip
        print(f"  proposed: {r['proposed']}")


if __name__ == "__main__":
    main()
