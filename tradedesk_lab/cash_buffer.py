"""Drift with the idle cash in a liquid fund: does it still earn more once the money takes days to
come back?

WHY (2026-12-11). drift_core.py found the live ten-slot Rs 1 lakh book holds 3.95 of its ten
slots on average, so about 60% of the money earns nothing. Its side figure, the same idle cash in a
liquid fund, came to Rs 1,33,583 at 5% and Rs 1,42,723 at 6.5% against the plain book's Rs 1,03,115
over 2016-2026. That figure assumes the money is back in the broker account the moment a call
needs it. It is not: a liquid fund pays a redemption the next working day, and a request after the
3 pm cut-off waits one more. A call that arrives while the cash is still in the fund is missed, and
drift's calls arrive in bunches in results season, exactly when the cash would be out. This study
counts those missed calls against the interest. The owner approved building it on 2026-12-11.
Research only: no order, no alert and no live rule changes.

BOOK. Drift's calls exactly as drift_months.build_calls makes them (same filters, +10% or
20th-close exit, 0.564% round trip, marked calls skipped, a stock held once, ten Rs 10,000 slots,
no compounding). Judged on the survivor-free bhavcopy calls (drift_survivors panel C); the
INDstocks-only calls are reported beside them. Every evening the planner looks at the cash in the
broker account plus money already on its way back, and against a target:
  more than the target  the extra goes into the fund and earns from the next session;
  less than the target  the shortfall is redeemed and can be used at the open LAG sessions later.
A call needs Rs 10,000 of cash at its entry open. If the book has a free slot but no cash, the call
is missed. A call's money comes back to cash the evening it exits (the book's own convention).
Interest is the fund's annual rate / 248 a session on the money in the fund. Each redemption pays
0.007% (a liquid fund's highest exit load, for a one-day holding), so the charge is overstated.
Rupees are before tax, like every other drift study.

LAG. The planner decides after the close, past the fund's cut-off, so the request goes in the next
morning and the money arrives the working day after: LAG = 2 sessions is the judged case. LAG = 3
(a day of delay anywhere) is reported.

RATE. Judged at 3.5% a year, deliberately low (liquid funds paid roughly that in 2021, their worst
year of the decade), so no year is helped by a rate it never had. 5% and 6.5% are reported. The
interest scales with the rate, but which calls are missed does not.

POLICIES, fixed before any figure was computed, no others tried:
  buffer_1 .. buffer_4  keep cash for k slots all year, the rest in the fund;
  season                in results season keep all free money as cash, outside it keep one slot.
Results season is set from SEBI's deadlines, not from the stored results dates (no look-ahead):
from the 5th of the month after a quarter ends to the deadline (45 days after the quarter; 60 for
the March quarter). The planner starts moving money back a week (5 sessions) before each season.
References: the plain book (no fund), and drift_core's instant-access ideal (every free slot
earning every session), which no real policy can reach.

BAR (written 2026-12-11, before any figure was computed; set in the owner's research note the
same day). Same-session calls arrive in no natural order, so every book runs 200 times with them
shuffled (seed 20261211), and each figure below is the median of the 200 runs. A policy passes only
if, at LAG = 2 and 3.5%, its rupees (trades + interest - redemption charges) beat the plain book's:
  1. in at least 8 of the 10 full calendar years (200 sessions or more in the period);
  2. in both halves of the period (split at the middle session);
  3. over the whole period, in at least 95% of the 200 runs.
If more than one passes, the one with the most median rupees is proposed. A pass is a proposal for
an advisory cash planner that tells the owner when to move money; it never places an order.
Nothing is tuned after the run.

RESULT (2026-12-20). No policy passes. Plain book Rs 84,844 over 1,658 calls, 90% of them in
results season; at LAG 2 and 3.5%: buffer_2 Rs 1,05,741 but ahead in only 7 of 10 years (closest),
buffer_3 Rs 94,921 (ahead in 94% of runs, bar 95%), buffer_4 Rs 93,664 (7 of 10), buffer_1
Rs 90,205 and season Rs 88,988 (both behind in the first half). No other buffer is to be tried.

Run on the server, where the DuckDB store and the bhavcopy files live:

    python -m tradedesk_lab.cash_buffer
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from tradedesk.broker.indstocks.models import IST
from tradedesk_lab.artifacts import OUTPUT

OUT_DIR = OUTPUT / "cash_buffer"
AMOUNT = 10_000.0
SLOTS = 10
SESSIONS_A_YEAR = 248
LAGS = (2, 3)
JUDGED_LAG = 2
RATES = (0.035, 0.05, 0.065)
JUDGED_RATE = 0.035
REDEEM_CHARGE = 0.00007
WEEK = 5
SHUFFLES = 200
SEED = 20261211
YEARS_NEEDED = 8
FULL_YEAR = 200
RUNS_AHEAD = 0.95
BUFFERS = (1, 2, 3, 4)
OUTSIDE_SEASON = 1
# (month the season starts, last day of the season as (month, day)): SEBI's results deadlines.
SEASONS = ((1, (2, 14)), (4, (5, 30)), (7, (8, 14)), (10, (11, 14)))
SEASON_FROM_DAY = 5


def in_season(day: date) -> bool:
    """True from the 5th of a results month to that quarter's results deadline."""

    for start_month, (end_month, end_day) in SEASONS:
        start = date(day.year, start_month, SEASON_FROM_DAY)
        end = date(day.year, end_month, end_day)
        if start <= day <= end:
            return True
    return False


def season_targets(days: Sequence[date], slots: int = SLOTS, lead: int = WEEK) -> np.ndarray:
    """Cash target each evening: all of it in season or within `lead` sessions of one, else one."""

    flags = np.array([in_season(d) for d in days], dtype=bool)
    ahead = flags.copy()
    for k in range(1, lead + 1):
        ahead[:-k] |= flags[k:]
    return np.where(ahead, float(slots), float(OUTSIDE_SEASON))


def simulate(
    calls: pd.DataFrame, targets: np.ndarray, lag: int, slots: int = SLOTS
) -> dict[str, Any]:
    """Run the cash-limited book over the calls in the order given.

    Returns the index labels of the calls taken, of the calls missed for want of cash, the money in
    the fund each session (in slots), and the slots redeemed each session.
    """

    n = len(targets)
    by_entry: dict[int, list[tuple[Any, str, int, bool]]] = defaultdict(list)
    columns = (calls["code"], calls["entry_i"], calls["exit_i"], calls["marked"])
    for idx, code, entry_i, exit_i, marked in zip(calls.index, *columns, strict=True):
        by_entry[int(entry_i)].append((idx, code, int(exit_i), bool(marked)))
    cash, fund = float(slots), 0.0
    arriving: dict[int, float] = defaultdict(float)
    entering: dict[int, float] = defaultdict(float)
    held: list[tuple[int, str]] = []
    in_fund, redeemed = np.zeros(n), np.zeros(n)
    taken: list[Any] = []
    missed: list[Any] = []
    for t in range(n):
        cash += arriving.pop(t, 0.0)
        fund += entering.pop(t, 0.0)
        in_fund[t] = fund
        held = [(x, c) for x, c in held if x >= t]
        for idx, code, exit_i, marked in by_entry.get(t, []):
            if marked or len(held) >= slots or any(c == code for _, c in held):
                continue
            if cash < 1.0 - 1e-9:
                missed.append(idx)
                continue
            cash -= 1.0
            held.append((exit_i, code))
            taken.append(idx)
        cash += float(sum(1 for x, _ in held if x == t))
        have = cash + sum(arriving.values())
        if have > targets[t]:
            move = min(cash, have - targets[t])
            cash -= move
            entering[t + 1] += move
        elif have < targets[t] and fund > 0:
            move = min(fund, targets[t] - have)
            fund -= move
            redeemed[t] = move
            arriving[t + lag] += move
    return {"taken": taken, "missed": missed, "in_fund": in_fund, "redeemed": redeemed}


def free_slots(book: pd.DataFrame, n: int, slots: int = SLOTS) -> np.ndarray:
    """Slots not held by a call each session (held from entry to exit inclusive)."""

    held = np.zeros(n + 1)
    np.add.at(held, book["entry_i"].to_numpy(int), 1)
    np.add.at(held, book["exit_i"].to_numpy(int) + 1, -1)
    return slots - np.cumsum(held)[:n]


def daily_rupees(calls: pd.DataFrame, taken: Sequence[Any], in_fund: np.ndarray,
                 redeemed: np.ndarray, rate: float) -> np.ndarray:  # fmt: skip
    """Rupees each session: trades on their exit session, interest, less redemption charges."""

    out = in_fund * AMOUNT * rate / SESSIONS_A_YEAR - redeemed * AMOUNT * REDEEM_CHARGE
    trades = calls.loc[list(taken)]
    np.add.at(out, trades["exit_i"].to_numpy(int), trades["net"].to_numpy(float) * AMOUNT)
    return out


def judge(gain: pd.DataFrame, whole_share: float) -> dict[str, Any]:
    """The bar on a frame of median gains over the plain book, one row a session (year, gain)."""

    years = gain.groupby("year").agg(gain=("gain", "sum"), n=("gain", "size"))
    full = years[years["n"] >= FULL_YEAR]
    ahead = int((full["gain"] > 0).sum())
    half = len(gain) // 2
    halves = [bool(gain["gain"].iloc[:half].sum() > 0), bool(gain["gain"].iloc[half:].sum() > 0)]
    fails = []
    if ahead < YEARS_NEEDED:
        fails.append(f"ahead in only {ahead} of {len(full)} full years")
    if not all(halves):
        fails.append(f"halves ahead {halves}")
    if whole_share < RUNS_AHEAD:
        fails.append(f"ahead over the whole period in only {whole_share:.0%} of the runs")
    by_year = zip(years.index.astype(int).tolist(), years["gain"].tolist(), strict=True)
    return {
        "full_years": len(full), "years_ahead": ahead, "halves_ahead": halves,
        "runs_ahead_whole": round(whole_share, 3),
        "gain_by_year": {int(y): round(float(g)) for y, g in by_year},
        "passed": not fails, "fails": fails,
    }  # fmt: skip


def policies(days: Sequence[date]) -> dict[str, np.ndarray]:
    n = len(days)
    out = {f"buffer_{k}": np.full(n, float(k)) for k in BUFFERS}
    out["season"] = season_targets(days)
    return out


def study(calls: pd.DataFrame, days: Sequence[date], shuffles: int = SHUFFLES,
          seed: int = SEED, book: Callable[[pd.DataFrame], pd.DataFrame] | None = None,
          ) -> dict[str, Any]:  # fmt: skip
    """Every policy at every lag over the shuffled call orders, judged at LAG 2 and 3.5%."""

    from tradedesk_lab import drift_months as dm

    plain_book = book or dm.book
    n = len(days)
    years = pd.to_datetime(pd.Series(list(days))).dt.year.to_numpy()
    unmarked = calls[~calls["marked"].astype(bool)]
    first = int(unmarked["entry_i"].min()) if len(unmarked) else 0
    season_share = (
        float(np.mean([in_season(days[int(i)]) for i in unmarked["entry_i"]]))
        if len(unmarked)
        else 0.0
    )
    targets = policies(days)
    rng = np.random.default_rng(seed)
    plain_runs: list[np.ndarray] = []
    ideal_runs: dict[float, list[float]] = {r: [] for r in RATES}
    runs: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for _ in range(shuffles):
        order = calls.assign(_r=rng.random(len(calls))).sort_values(["entry_i", "_r"],
                                                                     kind="stable")  # fmt: skip
        order = order.drop(columns="_r")
        pb = plain_book(order)
        plain = np.zeros(n)
        np.add.at(plain, pb["exit_i"].to_numpy(int), pb["net"].to_numpy(float) * AMOUNT)
        plain_runs.append(plain)
        free = free_slots(pb, n)
        for r in RATES:
            ideal_runs[r].append(plain.sum() + float((free[first:] * AMOUNT * r
                                                      / SESSIONS_A_YEAR).sum()))  # fmt: skip
        plain_set = set(pb.index)
        for name, target in targets.items():
            for lag in LAGS:
                got = simulate(order, target, lag)
                missed_plain = calls.loc[sorted(plain_set - set(got["taken"]))]
                runs[(name, lag)].append({
                    "got": got, "plain": plain,
                    "missed_cash": len(got["missed"]),
                    "plain_calls_lost": len(missed_plain),
                    "plain_calls_lost_inr": float(missed_plain["net"].sum() * AMOUNT),
                })  # fmt: skip
    plain_total = float(np.median([p[first:].sum() for p in plain_runs]))
    out: dict[str, Any] = {
        "sessions": n - first, "calls": int(len(unmarked)),
        "calls_in_season_share": round(season_share, 3),
        "plain_book_inr": round(plain_total),
        "instant_access_ideal_inr": {f"{r:.1%}": round(float(np.median(v)))
                                     for r, v in ideal_runs.items()},
        "policies": {},
    }  # fmt: skip
    for (name, lag), rs in runs.items():
        entry: dict[str, Any] = {
            "calls_missed_for_cash": float(np.median([r["missed_cash"] for r in rs])),
            "plain_calls_lost": float(np.median([r["plain_calls_lost"] for r in rs])),
            "plain_calls_lost_inr": round(
                float(np.median([r["plain_calls_lost_inr"] for r in rs]))
            ),  # fmt: skip
            "mean_slots_in_fund": round(
                float(np.median([r["got"]["in_fund"][first:].mean() for r in rs])), 2
            ),  # fmt: skip
        }
        for rate in RATES:
            gains = np.array([daily_rupees(calls, r["got"]["taken"], r["got"]["in_fund"],
                                           r["got"]["redeemed"], rate) - r["plain"]
                              for r in rs])[:, first:]  # fmt: skip
            totals = gains.sum(axis=1)
            interest = np.median([float((r["got"]["in_fund"][first:] * AMOUNT * rate
                                         / SESSIONS_A_YEAR).sum()) for r in rs])  # fmt: skip
            line: dict[str, Any] = {
                "interest_inr": round(float(interest)),
                "book_inr": round(plain_total + float(np.median(totals))),
                "gain_inr": round(float(np.median(totals))),
            }
            if lag == JUDGED_LAG and rate == JUDGED_RATE:
                frame = pd.DataFrame({"year": years[first:], "gain": np.median(gains, axis=0)})
                line["verdict"] = judge(frame, float(np.mean(totals > 0)))
            entry[f"{rate:.1%}"] = line
        out["policies"][f"{name} lag {lag}"] = entry
    judged = {k: v[f"{JUDGED_RATE:.1%}"] for k, v in out["policies"].items()
              if k.endswith(f"lag {JUDGED_LAG}")}  # fmt: skip
    passing = {k: v for k, v in judged.items() if v["verdict"]["passed"]}
    out["proposed"] = max(passing, key=lambda k: passing[k]["book_inr"]) if passing else None
    return out


def survivor_free_calls() -> tuple[pd.DataFrame, pd.DataFrame, list[date]]:
    """Drift's calls on INDstocks (panel A) and on every bhavcopy stock (panel C), as
    drift_survivors builds them."""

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
    everything = {
        **p, "events": events,
        "symbols": {**{n: ds.PREFIX + n for n in missing}, **p["symbols"]},
        "close": pd.concat([p["close"], extra["close"]], axis=1),
        **{k: pd.concat([base[k], extra[k]], axis=1) for k in ("open", "volume")},
    }  # fmt: skip
    highs_c = pd.concat([highs, extra["high"]], axis=1)
    days = [pd.Timestamp(d).date() for d in index]
    return dm.build_calls(p, highs), dm.build_calls(everything, highs_c), days


def run(shuffles: int = SHUFFLES) -> dict[str, Any]:
    survivors, everything, days = survivor_free_calls()
    report = {
        "generated_at": datetime.now(IST).isoformat(),
        "from": str(days[0]),
        "to": str(days[-1]),
        "judged": f"lag {JUDGED_LAG}, {JUDGED_RATE:.1%}, survivor-free calls",
        "survivor_free": study(everything, days, shuffles),
        "indstocks_only": study(survivors, days, shuffles),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "report.json").write_text(json.dumps(report, indent=1, default=str), "utf-8")
    return report


def summary_lines(result: Mapping[str, Any]) -> list[str]:
    lines = [
        f"{result['calls']} calls, {result['calls_in_season_share']:.0%} of them in results "
        f"season; plain book Rs {result['plain_book_inr']:+,}; instant-access ideal "
        f"{result['instant_access_ideal_inr']}",
    ]
    for name, entry in result["policies"].items():
        judged = entry[f"{JUDGED_RATE:.1%}"]
        verdict = judged.get("verdict")
        mark = "" if verdict is None else (" PASS" if verdict["passed"] else
                                           f" FAIL {verdict['fails']}")  # fmt: skip
        lines.append(
            f"  {name}: book Rs {judged['book_inr']:+,} at {JUDGED_RATE:.1%} "
            f"(Rs {entry['6.5%']['book_inr']:+,} at 6.5%), interest Rs {judged['interest_inr']:,}, "
            f"{entry['calls_missed_for_cash']:.0f} calls missed for cash, plain-book calls lost "
            f"Rs {entry['plain_calls_lost_inr']:+,}{mark}"
        )
    lines.append(f"proposed: {result['proposed']}")
    return lines


def main() -> None:
    report = run()
    print(f"{report['from']} to {report['to']}; judged {report['judged']}")
    for key in ("survivor_free", "indstocks_only"):
        print(key)
        for line in summary_lines(report[key]):
            print(line)


if __name__ == "__main__":
    main()
