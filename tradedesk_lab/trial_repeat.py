"""One extra step for the forward paper trials: a first pass has to repeat once on fresh trades.

WHY. Each trial's bar is read every night, so a rule with no edge gets a new chance to look good
on every one of them. Simulated with no edge: a day trade meets its bar on some night of the
first 80 in 4.4% of cases, a weekly rule within 100 weeks in 10.8%. One repeat makes that 0.7%
and 1.6%.

RULE (written 2026-12-25, before any trial had passed). The trials' own bars are unchanged. The
first night a trial meets its bar it has passed once. Then one fresh block, entered after that
night, is read once when it is complete: the next 20 days with a trade for the two day trades,
the next 12 weeks with an entry for convergence and IPOs. It repeats only if, on that block
alone, the mean net is above zero after charges, the mean lead over the market is above zero and
its t is at least 1.0, one day (or week) as one unit. Repeated: "confirmed", a proposal to the
owner, never a live call. Not repeated: "did not repeat", which is final for that rule.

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
DAYS, WEEKS = 20, 12
MIN_T = 1.0


def _day(value: Any) -> date:
    return date.fromisoformat(str(value))


def _week(value: Any) -> date:
    """The Monday of that day's week."""

    day = _day(value)
    return date.fromordinal(day.toordinal() - day.weekday())


def first_pass(rows: Sequence[Row], passed: Passed, known: str) -> date | None:
    """The first night the trial's own bar was met by what had closed by then."""

    closed = [r for r in rows if r.get(known)]
    for night in sorted({str(r[known]) for r in closed}):
        if passed([r for r in closed if str(r[known]) <= night]):
            return _day(night)
    return None


def _read(
    rows: Sequence[Row], passed: Passed, today: date, *,
    entered: str, known: str, unit: Callable[[Any], date], need: int,
) -> dict[str, Any]:  # fmt: skip
    night = first_pass(rows, passed, known)
    if night is None:
        return {}
    fresh = [r for r in rows if _day(r[entered]) > night]
    units = sorted({unit(r[entered]) for r in fresh})[:need]
    block = [r for r in fresh if unit(r[entered]) in units]
    out: dict[str, Any] = {
        "status": "repeating", "passed_on": night.isoformat(), "fresh": len(units), "needed": need,
    }  # fmt: skip
    if len(units) < need or unit(today) <= units[-1] or not all(r.get(known) for r in block):
        return out
    means = []
    for u in units:
        leads = [float(r["excess"]) for r in block if unit(r[entered]) == u]
        means.append(sum(leads) / len(leads))
    lead = sum(means) / need
    spread = math.sqrt(sum((m - lead) ** 2 for m in means) / (need - 1))
    t = lead / (spread / math.sqrt(need)) if spread > 0 else math.nan
    net = sum(float(r["net"]) for r in block) / len(block)
    repeated = net > 0 and lead > 0 and t >= MIN_T
    return {**out, "status": "confirmed" if repeated else "did not repeat",
            "trades": len(block), "mean_net": net, "mean_excess": lead, "t_excess": t}  # fmt: skip


def day_trades(rows: Sequence[Row], passed: Passed, today: date) -> dict[str, Any]:
    """For trades opened and closed on `day`. Empty until the trial first meets its own bar."""

    return _read(rows, passed, today, entered="day", known="day", unit=_day, need=DAYS)


def held_calls(rows: Sequence[Row], passed: Passed, today: date) -> dict[str, Any]:
    """For calls held from `entry_on` to `exit_on`; an open call has no `exit_on` yet."""

    return _read(rows, passed, today, entered="entry_on", known="exit_on", unit=_week, need=WEEKS)
