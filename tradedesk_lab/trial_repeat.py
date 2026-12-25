"""When a forward paper trial has passed: twice for the two day trades, once for the two slow ones.

WHY. Each trial's bar is read every night, so a rule with no edge gets a new chance to look good
on every one of them. Simulated with no edge, a day trade meets its bar on some night of the
first 80 in 4.4% of cases. One repeat makes that 0.7%, and costs about a month.

DAY TRADES, the fade and the results short (written 2026-12-25, before any trial had passed). The
trials' own bars are unchanged. The first night a trial meets its bar it has passed once. Then one
fresh block, the next 20 days with a trade after that night, is read once when it is complete. It
repeats only if, on that block alone, the mean net is above zero after charges, the mean lead over
the market is above zero and its t is at least 1.0, one day as one unit. Repeated: "confirmed", a
proposal to the owner, never a live call. Not repeated: "did not repeat", final for that rule.

SLOW TRIALS, convergence and IPOs: no repeat (amended the same day, before either had one closed
call). They were to repeat over their next 12 entry weeks. Drawing their future from their own
calls of 2024 to 2026 showed what that does. With no edge the bar itself is met within four years
in only 2-3% of cases. A lead as strong as history's is recognised within three years in 65% (IPOs)
and 84% (convergence) of cases by the bar alone, but in 25% and 36% with the repeat: it would throw
away most real edges to avoid very few false ones. So their own bar, met once, is the pass: a
proposal to the owner, never a live call. The digest still says so if the record later slips back
under the bar.

Everything is worked out from the append-only ledgers, so a night that did not run, or a second
run on one night, changes nothing.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import Any

Row = Mapping[str, Any]
Passed = Callable[[list[Row]], bool]
DAYS = 20
MIN_T = 1.0


def _day(value: Any) -> date:
    return date.fromisoformat(str(value))


def first_pass(rows: Sequence[Row], passed: Passed, known: str) -> date | None:
    """The first night the trial's own bar was met by what had closed by then."""

    closed = [r for r in rows if r.get(known)]
    for night in sorted({str(r[known]) for r in closed}):
        if passed([r for r in closed if str(r[known]) <= night]):
            return _day(night)
    return None


def day_trades(rows: Sequence[Row], passed: Passed, today: date) -> dict[str, Any]:
    """For trades opened and closed on `day`. Empty until the trial first meets its own bar."""

    night = first_pass(rows, passed, "day")
    if night is None:
        return {}
    fresh = [r for r in rows if _day(r["day"]) > night]
    days = sorted({_day(r["day"]) for r in fresh})[:DAYS]
    block = [r for r in fresh if _day(r["day"]) in days]
    out: dict[str, Any] = {
        "status": "repeating", "passed_on": night.isoformat(), "fresh": len(days), "needed": DAYS,
    }  # fmt: skip
    if len(days) < DAYS or today <= days[-1]:
        return out
    means = []
    for day in days:
        leads = [float(r["excess"]) for r in block if _day(r["day"]) == day]
        means.append(sum(leads) / len(leads))
    lead = sum(means) / DAYS
    spread = math.sqrt(sum((m - lead) ** 2 for m in means) / (DAYS - 1))
    t = lead / (spread / math.sqrt(DAYS)) if spread > 0 else math.nan
    net = sum(float(r["net"]) for r in block) / len(block)
    repeated = net > 0 and lead > 0 and t >= MIN_T
    return {**out, "status": "confirmed" if repeated else "did not repeat",
            "trades": len(block), "mean_net": net, "mean_excess": lead, "t_excess": t}  # fmt: skip


def held_calls(rows: Sequence[Row], passed: Passed) -> dict[str, Any]:
    """For calls held from `entry_on` to `exit_on`; an open call has no `exit_on` yet. Empty until
    the trial first meets its own bar; `holds` is whether the record meets it now."""

    night = first_pass(rows, passed, "exit_on")
    if night is None:
        return {}
    holds = passed([r for r in rows if r.get("exit_on")])
    return {"status": "passed", "passed_on": night.isoformat(), "holds": holds}
