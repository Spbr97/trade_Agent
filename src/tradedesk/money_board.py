"""The owner's one number (2026-11-07): is the agent earning? Rupees after charges against simply
holding the Nifty over the same days, for the two candidates judged in the next few months plus
the Friday condor, written nightly to data/reports/money_board.json for the Scoreboard tab.

It only reads the paper records; it never alerts, never changes a rule and never places an order.

Drift is scored as the book the owner could actually run: Rs 1 lakh in ten Rs 10,000 slots, the
calls in order of entry, skipping calls marked "skip with real money" and calls that arrive when
every slot is full. Open positions count at the latest close, after the round-trip charges they
would pay. A slot still counts as held on the day it exits, because a new entry buys at the open
and the exit comes later that session.

Option figures are per lot. Their Rs 1 lakh figures divide by the margin one lot needs, read from
NSE Clearing's published risk file (scripts/option_margin.py) because the owner asked on 2026-12-25
for an online figure until real trading starts. Each book also trades on expiry days, when the
exchange doubles its charge on sold options, so it uses the highest session checked, rounded up.

The straddles' bars are read once, on their first 60 counted sessions, and stay as read: the plain
one with the 40% stop from 2026-12-28 (tradedesk_lab/option_income.py), the protected ones from
2026-11-11 (tradedesk_lab/hedged_straddle.py).

A straddle whose last 20 sessions sum to a loss is marked PAUSE: a risk limit, set before any real
money, that cannot be tested because expired option history is unavailable. The paper trial keeps
running through a pause. Drift has no such mark: tradedesk_lab/drift_months.py tested the same idea
and it cost too much money to adopt.

"Drift + Nifty in free slots" (2026-11-13) is the same book with every slot no call holds kept in
the Nifty and one index round trip charged per call: on 2016-2026 history it made Rs 1,57,215
against Rs 1,19,245 for holding the Nifty (tradedesk_lab/drift_core.py), because the plain book
leaves about 60% of the money idle. That pass was a lucky order of same-day calls: over 200
orders (2026-11-18) it always ends ahead of the Nifty but passes its full bar in only 19.5%.

The protected straddles (bought options cap each session's loss) are a forward paper trial from
2026-11-11, read from tradedesk_lab/hedged_straddle.py's ledger.

"Convergence" (2026-12-25) is its forward trial's calls as the same kind of book: ten Rs 10,000
slots, each call held 60 sessions. The trial's own report judges it
(tradedesk_lab/convergence_forward.py); this only counts the rupees.

    python scripts/money_board.py
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from tradedesk import earnings_drift as ed
from tradedesk.broker.indstocks.models import IST

BOARD = Path("data/reports/money_board.json")
OPTION_LEDGER = Path("data/m14_m18/option_income/ledger.jsonl")
CAPITAL = 100_000.0
SLOTS = 10
# One lot's margin: the highest of the sessions checked from 19 Oct to 24 Dec 2026, rounded up.
STRADDLE_MARGIN = 300_000.0  # Rs 2.59-2.99 lakh on expiry days, Rs 2.07-2.45 lakh on others
HEDGED_MARGIN = 160_000.0  # Rs 1.39-1.56 lakh on expiry days, Rs 79,000-86,000 on others
CONDOR_MARGIN = 150_000.0  # Rs 1.46 lakh on its expiry day, Rs 79,000 when opened
DRIFT_CALLS_NEEDED = ed.calls_for_proof()  # closed calls to show drift's lead over the market
STRADDLE_SESSIONS_NEEDED = 60
CONDOR_WEEKS_NEEDED = 12
STRADDLE_PAUSE_SESSIONS = 20
STRADDLES = {"straddle_30": "Straddle, 30% stop", "straddle_40": "Straddle, 40% stop"}
STRADDLE_JUDGED = "straddle_40"
STRADDLE_BAR_FROM = "2026-12-28"  # earlier sessions were seen before the bar was written
STRADDLE_PROFIT_TO_LOSS, STRADDLE_T = 1.5, 2.0
CORE_SWITCH = 0.0035  # one Nifty ETF round trip on a Rs 10,000 slot (tradedesk_lab/drift_core.py)
# The protected straddle's forward paper trial (tradedesk_lab/hedged_straddle.py, from 2026-11-11).
HEDGED_LEDGER = Path("data/m14_m18/hedged_straddle/ledger.jsonl")
HEDGED = {
    "hedged_30": "Protected straddle, 30% stop",
    "hedged_40": "Protected straddle, 40% stop",
    "hedged_hold": "Protected straddle, no stop",
}


CONVERGENCE_LEDGER = Path("data/m14_m18/convergence/forward.jsonl")
CONVERGENCE_REPORT = Path("data/m14_m18/convergence/forward.json")
CONVERGENCE_CALLS_NEEDED = 30


def nifty_move(nifty: pd.Series | None, start: date, end: date) -> float | None:
    """The Nifty from the last close before `start` to the last close on or before `end`."""

    if nifty is None or nifty.empty:
        return None
    before = nifty[[d < start for d in nifty.index]]
    until = nifty[[d <= end for d in nifty.index]]
    if before.empty or until.empty:
        return None
    return float(until.iloc[-1]) / float(before.iloc[-1]) - 1


def drift_book(
    calls: Iterable[Mapping[str, Any]], latest: Mapping[str, float]
) -> dict[str, Any]:
    """The ten-slot book the calls would have made, in entry order (see the module docstring)."""

    entered = [c for c in calls if "entry_price" in c and "unfillable_at" not in c]
    entered.sort(key=lambda c: str(c["entry_on"]))
    taken: list[Mapping[str, Any]] = []
    marked = full = 0
    for call in entered:
        if ed.skip_real_money(call):
            marked += 1
            continue
        day = str(call["entry_on"])
        busy = sum(1 for t in taken if "exit_price" not in t or str(t["exit_on"]) >= day)
        if busy >= SLOTS:
            full += 1
            continue
        taken.append(call)
    closed = [c for c in taken if "exit_price" in c]
    results = [float(c["net_inr"]) for c in closed]
    open_inr, unpriced = 0.0, 0
    for call in taken:
        if "exit_price" in call:
            continue
        price = latest.get(call["scrip_code"])
        if price is None or not math.isfinite(price) or price <= 0:
            unpriced += 1
            continue
        entry = float(call["entry_price"])
        net = price / entry - 1 - ed.HISTORY["round_trip"]
        inr = net * entry * float(call["qty"])
        open_inr += inr
        results.append(inr)
    return {
        "spans": [(str(c["entry_on"]), str(c["exit_on"]) if "exit_price" in c else None)
                  for c in taken],  # fmt: skip
        "taken": len(taken),
        "skipped_marked": marked,
        "skipped_full": full,
        "closed": len(closed),
        "won": sum(1 for c in closed if float(c["net_inr"]) > 0),
        "open": len(taken) - len(closed),
        "unpriced": unpriced,
        "closed_inr": sum(float(c["net_inr"]) for c in closed),
        "open_inr": open_inr,
        "results": results,
        "start": str(taken[0]["entry_on"]) if taken else None,
    }


def convergence_row(
    ledger: Iterable[Mapping[str, Any]],
    report: Mapping[str, Any],
    latest: Mapping[str, float],
    nifty: pd.Series | None,
    as_of: date,
) -> dict[str, Any] | None:
    """The convergence trial's paper calls as a Rs 1 lakh book, or None before its first call."""

    slot = CAPITAL / SLOTS
    calls: dict[str, dict[str, Any]] = {}
    for row in ledger:
        if row.get("event") == "call":
            calls[row["key"]] = {
                "scrip_code": row["code"], "entry_on": row["entry_on"],
                "entry_price": row["entry"], "qty": slot / float(row["entry"]),
            }  # fmt: skip
        elif row.get("event") == "closed" and row["key"] in calls:
            calls[row["key"]] |= {
                "exit_on": row["exit_on"], "exit_price": row["exit"],
                "net_inr": float(row["net"]) * slot,
            }  # fmt: skip
    if not calls:
        return None
    book = drift_book(calls.values(), latest)
    note = (
        f"Rs 1 lakh in {SLOTS} slots, each call held 60 sessions (about 3 months): "
        f"{book['taken']} taken, {book['skipped_full']} skipped with every slot full. Includes "
        f"Rs {book['open_inr']:+,.0f} on open trades at the latest close. Paper only."
    )
    if book["unpriced"]:
        note += f" {book['unpriced']} open trades had no price and count as zero."
    row = _row(
        "Convergence", book["closed"], book["won"], book["open"],
        book["closed_inr"] + book["open_inr"], CAPITAL,
        nifty_move(nifty, date.fromisoformat(book["start"]), as_of), CONVERGENCE_CALLS_NEEDED,
        book["results"], note,
    )  # fmt: skip
    done = sum(1 for c in calls.values() if "exit_on" in c)
    passed = report.get("repeat") or {}
    if passed.get("status") == "passed":
        slipped = "" if passed.get("holds") else ", but it has since slipped below the bar"
        row["verdict"] = f"Bar PASSED: a proposal, not an order{slipped}"
    elif done < CONVERGENCE_CALLS_NEEDED:
        row["verdict"] = _verdict(done, CONVERGENCE_CALLS_NEEDED, None, "paper calls closed")
    else:
        row["verdict"] = f"Not passing its bar: {done} paper calls closed"
    return row


def core_index_inr(
    spans: Sequence[tuple[str, str | None]], nifty: pd.Series | None, as_of: date
) -> tuple[float, float] | None:
    """What the slots no call held earned in the Nifty, and the switch charges paid, from the
    first entry to `as_of` (tradedesk_lab/drift_core.py's book: a slot is held from its entry
    session to its exit session inclusive; each call costs one index round trip)."""

    if nifty is None or nifty.empty or not spans:
        return None
    start = date.fromisoformat(min(s for s, _ in spans))
    days = [d for d in nifty.index if start <= d <= as_of]
    index = 0.0
    for before, day in zip(days, days[1:], strict=False):
        key = day.isoformat()
        held = sum(1 for s, e in spans if s <= key and (e is None or key <= e))
        index += (SLOTS - held) * CAPITAL / SLOTS * (float(nifty[day]) / float(nifty[before]) - 1)
    return index, CORE_SWITCH * CAPITAL / SLOTS * len(spans)


def _verdict(done: int, needed: int, ahead: bool | None, unit: str = "closed") -> str:
    if done < needed:
        return f"Too early: {done} of {needed} {unit}"
    if ahead is None:
        return f"{done} {unit}: no Nifty comparison yet"
    return f"{done} {unit}: {'ahead of' if ahead else 'behind'} the Nifty"


def _row(
    name: str,
    closed: int,
    won: int,
    open_count: int,
    rupees: float,
    capital: float | None,
    nifty: float | None,
    needed: int,
    results: Sequence[float],
    note: str,
) -> dict[str, Any]:
    per_lakh = rupees / capital * CAPITAL if capital else None
    nifty_per_lakh = nifty * CAPITAL if nifty is not None else None
    ahead = (
        per_lakh > nifty_per_lakh if per_lakh is not None and nifty_per_lakh is not None else None
    )
    return {
        "name": name,
        "closed": closed,
        "won": won,
        "open": open_count,
        "rupees": rupees,
        "per_lakh": per_lakh,
        "nifty_per_lakh": nifty_per_lakh,
        "ahead": ahead,
        "profit_inr": sum(x for x in results if x > 0),  # the owner's bar: this beats the loss
        "loss_inr": sum(x for x in results if x < 0),
        "worst_inr": min(results) if results else None,
        "verdict": _verdict(closed, needed, ahead),
        "note": note,
    }


def option_row(
    name: str,
    rows: Sequence[Mapping[str, Any]],
    capital: float | None,
    nifty: pd.Series | None,
    needed: int,
    note: str,
) -> dict[str, Any]:
    nets = [float(r["net_inr"]) for r in rows]
    move = None
    if rows:
        start = date.fromisoformat(str(rows[0]["opened_at"])[:10])
        move = nifty_move(nifty, start, date.fromisoformat(str(rows[-1]["closed_on"])[:10]))
    return _row(
        name, len(nets), sum(1 for n in nets if n > 0), 0, sum(nets), capital, move, needed, nets,
        note,
    )  # fmt: skip


def bar_verdict(
    rows: Sequence[Mapping[str, Any]],
    margin: float,
    nifty: pd.Series | None,
    t_needed: float | None = None,
) -> str:
    """A straddle's bar read on its first 60 counted sessions; later ones never move it."""

    mine = rows[:STRADDLE_SESSIONS_NEEDED]
    row = option_row("", mine, margin, nifty, STRADDLE_SESSIONS_NEEDED, "")
    if len(mine) < STRADDLE_SESSIONS_NEEDED or row["ahead"] is None:
        return str(row["verdict"])
    nets = pd.Series([float(r["net_inr"]) for r in mine])
    error = float(nets.std()) / math.sqrt(len(nets))
    fails = []
    if row["profit_inr"] < STRADDLE_PROFIT_TO_LOSS * -row["loss_inr"]:
        fails.append("profit under 1.5 times loss")
    if t_needed is not None and (error == 0 or float(nets.mean()) / error < t_needed):
        fails.append(f"t under {t_needed}")
    if any(
        -float(r["net_inr"]) > float(r["cap_inr"]) + float(r["costs_inr"]) + 0.01
        for r in mine
        if "cap_inr" in r
    ):
        fails.append("a session lost more than its cap")
    if float(nets.iloc[-STRADDLE_PAUSE_SESSIONS:].sum()) <= 0:
        fails.append("last 20 sessions not in profit")
    if not row["ahead"]:
        fails.append("behind the Nifty")
    return f"Bar failed: {', '.join(fails)}" if fails else "Bar PASSED: a proposal, not an order"


def _paused(row: dict[str, Any], rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Mark a straddle PAUSE when its last 20 sessions sum to a loss (see the module docstring)."""

    last = [float(r["net_inr"]) for r in rows][-STRADDLE_PAUSE_SESSIONS:]
    if len(last) == STRADDLE_PAUSE_SESSIONS and sum(last) < 0:
        row["verdict"] = (
            f"PAUSE: last {STRADDLE_PAUSE_SESSIONS} sessions lost money. {row['verdict']}"
        )
    return row


def build(
    ledger: Sequence[Mapping[str, Any]],
    option_rows: Sequence[Mapping[str, Any]],
    latest: Mapping[str, float],
    nifty: pd.Series | None,
    as_of: date,
    now: datetime,
    hedged_rows: Sequence[Mapping[str, Any]] = (),
    convergence: Sequence[Mapping[str, Any]] = (),
    convergence_report: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    calls = ed.positions(ledger).values()
    book = drift_book(calls, latest)
    start =date.fromisoformat(book["start"]) if book["start"] else None
    note = (
        f"Rs 1 lakh in {SLOTS} slots: {book['taken']} taken, {book['skipped_full']} skipped with "
        f"every slot full, {book['skipped_marked']} marked skip. Includes "
        f"Rs {book['open_inr']:+,.0f} on open trades at the latest close."
    )
    if book["unpriced"]:
        note += f" {book['unpriced']} open trades had no price and count as zero."
    out = [
        _row(
            "Drift", book["closed"], book["won"], book["open"],
            book["closed_inr"] + book["open_inr"], CAPITAL,
            nifty_move(nifty, start, as_of) if start else None, DRIFT_CALLS_NEEDED,
            book["results"], note,
        )  # fmt: skip
    ]
    # The proof counts every paper call; the slots only limit what Rs 1 lakh could hold.
    paper_closed = sum(1 for c in calls if "exit_price" in c)
    out[0]["verdict"] = _verdict(
        paper_closed, DRIFT_CALLS_NEEDED, out[0]["ahead"], "paper calls closed"
    )
    core = core_index_inr(book["spans"], nifty, as_of)
    if core is not None:
        rupees = book["closed_inr"] + book["open_inr"] + core[0] - core[1]
        row = _row(
            "Drift + Nifty in free slots", book["closed"], book["won"], book["open"], rupees,
            CAPITAL, out[0]["nifty_per_lakh"] / CAPITAL if out[0]["nifty_per_lakh"] is not None
            else None, DRIFT_CALLS_NEEDED, book["results"],
            f"The drift book with every free slot in the Nifty: Rs {core[0]:+,.0f} from the "
            f"index, Rs {core[1]:,.0f} of switch charges. On 2016-2026 history it beat the Nifty "
            "overall in every call order but passed its full bar in only 1 order in 5 "
            "(tradedesk_lab/drift_core.py); paper only.",
        )  # fmt: skip
        row["verdict"] = _verdict(
            paper_closed, DRIFT_CALLS_NEEDED, row["ahead"], "paper calls closed"
        )  # its own lead, not Drift's (until 2026-12-23 it copied Drift's verdict)
        out.append(row)
    trial = convergence_row(convergence, convergence_report or {}, latest, nifty, as_of)
    if trial is not None:
        out.append(trial)
    margin_note = (
        "Per lot. The Rs 1 lakh figure uses Rs 3 lakh of margin: what one lot needs on an expiry "
        "day by NSE's risk file (Rs 2.1-2.5 lakh on other days). A sudden 3% Nifty move would cost "
        "about Rs 24,000-44,000. The 40% stop is judged on 60 sessions from 28 Dec 2026; the 45 "
        "before that are shown, not counted."
    )
    for rule, name in STRADDLES.items():
        mine = [r for r in option_rows if r.get("rule") == rule]
        row = option_row(name, mine, STRADDLE_MARGIN, nifty, STRADDLE_SESSIONS_NEEDED, margin_note)
        counted = [r for r in mine if str(r["closed_on"])[:10] >= STRADDLE_BAR_FROM]
        row["verdict"] = (
            bar_verdict(counted, STRADDLE_MARGIN, nifty, STRADDLE_T)
            if rule == STRADDLE_JUDGED
            else "Reported only: the 40% stop is the judged rule"
        )
        out.append(_paused(row, mine))
    hedged_note = (
        "Per lot, loss capped by bought options. The Rs 1 lakh figure uses Rs 1.6 lakh of margin: "
        "what one lot needs on an expiry day by NSE's risk file (about Rs 85,000 on other days)."
    )
    for rule, name in HEDGED.items():
        mine = [r for r in hedged_rows if r.get("rule") == rule]
        row = option_row(name, mine, HEDGED_MARGIN, nifty, STRADDLE_SESSIONS_NEEDED, hedged_note)
        row["verdict"] = bar_verdict(mine, HEDGED_MARGIN, nifty)
        out.append(_paused(row, mine))
    condors = [r for r in option_rows if r.get("rule") == "condor"]
    out.append(
        option_row(
            "Friday condor", condors, CONDOR_MARGIN, nifty, CONDOR_WEEKS_NEEDED,
            "Per lot, held into its expiry day. The Rs 1 lakh figure uses Rs 1.5 lakh of margin: "
            "what that day needs by NSE's risk file (about Rs 80,000 when opened).",
        )  # fmt: skip
    )
    return {"written_at": now.isoformat(), "as_of": as_of.isoformat(), "rows": out}


def _read_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def run(now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(IST)
    panels = ed.load(now=now)
    if not panels.sessions:
        raise RuntimeError("no price sessions loaded, the money board was not updated")
    latest = {str(k): float(v) for k, v in panels.close.ffill().iloc[-1].items()}
    board = build(
        ed.read_ledger(), _read_rows(OPTION_LEDGER), latest, panels.nifty, panels.sessions[-1], now,
        [r for r in _read_rows(HEDGED_LEDGER) if "net_inr" in r], _read_rows(CONVERGENCE_LEDGER),
        json.loads(CONVERGENCE_REPORT.read_text("utf-8")) if CONVERGENCE_REPORT.exists() else {},
    )  # fmt: skip
    BOARD.parent.mkdir(parents=True, exist_ok=True)
    scratch = BOARD.with_suffix(".tmp")
    scratch.write_text(json.dumps(board, indent=1), encoding="utf-8")
    scratch.replace(BOARD)
    return board
