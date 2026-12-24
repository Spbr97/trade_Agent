"""Results calendar: import NSE's board-meeting export and answer "results inside my
holding window?" (PLAN.md 1.2: never hold through results; 6.7: filter candidates).

NSE's export ("Corporate Actions → Board Meetings" CSV) has columns along the lines of
SYMBOL, COMPANY NAME, PURPOSE, DETAILS, BOARD MEETING DATE (or DATE). Purpose strings like
"Financial Results", "Financial Results/Dividend", "Audited Results". Matched tolerantly.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Collection, Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from tradedesk.data.corporate_actions import _find_col, parse_nse_date
from tradedesk.data.models import ResultsEvent

_RESULT_WORDS = ("result", "financial", "quarter", "audited", "unaudited")


def is_results_purpose(purpose: str) -> bool:
    low = purpose.lower()
    return any(w in low for w in _RESULT_WORDS)


def parse_nse_board_meetings_csv(
    text: str, *, results_only: bool = True, source: str = "nse"
) -> list[ResultsEvent]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    names = reader.fieldnames or []
    col_symbol = _find_col(names, "SYMBOL")
    col_purpose = _find_col(names, "PURPOSE")
    col_date = _find_col(names, "BOARD MEETING DATE", "BOARDMEETING DATE", "MEETING DATE", "DATE")
    if not (col_symbol and col_date):
        raise ValueError(f"unrecognised board-meeting CSV columns: {names}")
    out: list[ResultsEvent] = []
    for row in reader:
        symbol = (row.get(col_symbol) or "").strip()
        purpose = (row.get(col_purpose) or "").strip() if col_purpose else ""
        when = parse_nse_date(row.get(col_date) or "")
        if not symbol or when is None:
            continue
        if results_only and purpose and not is_results_purpose(purpose):
            continue
        out.append(ResultsEvent(symbol=symbol, event_date=when, purpose=purpose, source=source))
    return out


def sessions_until(event: date | None, today: date, calendar: list[date]) -> int | None:
    """Trading sessions from `today` (exclusive) to `event` (inclusive); None if no event."""
    if event is None:
        return None
    return sum(1 for d in calendar if today < d <= event)


LAST_READ = Path("reports") / "results_calendar.json"  # beside the store: data/reports/
STALE_AFTER = timedelta(hours=23)  # the calendar is read at 07:30 and 16:50 on weekdays


def in_results_season(day: date) -> bool:
    """From 11 days after a quarter ends to its filing deadline: 45 days, 60 after March."""

    quarter = (day.month - 1) // 3  # quarters finished this year
    ended = date(day.year, 3 * quarter + 1, 1) - timedelta(days=1)
    return 11 <= (day - ended).days <= (61 if ended.month == 3 else 46)


def last_read(events: list[ResultsEvent], now: datetime) -> dict[str, Any]:
    """What `refresh-results` leaves behind after a good read: when, and companies by day."""

    by_day: dict[str, set[str]] = {}
    for e in events:
        if e.event_date >= now.date():
            by_day.setdefault(e.event_date.isoformat(), set()).add(e.symbol)
    return {"read_at": now.isoformat(), "companies": {d: len(s) for d, s in by_day.items()}}


def season_alarm(
    read: Mapping[str, Any], now: datetime, holidays: Collection[date]
) -> str | None:
    """In results season: what is wrong with the stored results dates, or None. Results calls
    are found from these dates, so a silent gap there costs calls in the weeks that matter."""

    today = now.date()
    if not in_results_season(today):
        return None
    cost = "Until it does, results calls (earnings drift) can be missed. It is retried by itself."
    if not read.get("read_at"):
        return f"There is no good read of the exchange's results calendar on record. {cost}"
    at = datetime.fromisoformat(str(read["read_at"]))
    if now - at > STALE_AFTER:
        return f"The exchange's results calendar last answered on {at:%a %d %b at %H:%M}. {cost}"
    days: list[date] = []
    day = today
    while len(days) < 3:
        day += timedelta(days=1)
        if day.weekday() < 5 and day not in holidays:
            days.append(day)
    counts = read.get("companies") or {}
    if any(counts.get(d.isoformat()) for d in days):
        return None
    listed = ", ".join(f"{d:%a %d %b}" for d in days)
    return (
        f"The exchange's results calendar answered, but lists no results for {listed}. That is "
        "not normal in results season, so results calls (earnings drift) can be missed."
    )


NSE_BOARD_MEETINGS_URL = "https://www.nseindia.com/api/corporate-board-meetings"
_NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-board-meetings",
}


def parse_nse_board_meetings_json(rows: list[dict[str, str]]) -> list[ResultsEvent]:
    """Results-related meetings from NSE's public board-meetings API.

    Intimation rows carry the purpose "Board Meeting Intimation" and only say "financial
    results" in their description, so those are normalised to "Financial Results" (the
    results_events key is symbol + date + purpose, which keeps re-fetches idempotent)."""

    events: dict[tuple[str, date], ResultsEvent] = {}
    for row in rows:
        symbol = (row.get("bm_symbol") or "").strip()
        when = parse_nse_date(row.get("bm_date") or "")
        purpose = (row.get("bm_purpose") or "").strip()
        description = row.get("bm_desc") or ""
        if not symbol or when is None:
            continue
        if not (is_results_purpose(purpose) or "financial result" in description.lower()):
            continue
        if purpose == "Board Meeting Intimation":
            purpose = "Financial Results"
        events.setdefault(
            (symbol, when),
            ResultsEvent(symbol=symbol, event_date=when, purpose=purpose, source="nse-api"),
        )
    return list(events.values())


def fetch_nse_board_meetings(
    start: date, end: date, *, client: object | None = None
) -> list[ResultsEvent]:
    """Fetch NSE board meetings between two dates (public API; needs a cookie from the home
    page and browser-like headers). Raises on any non-200 response or non-list body."""

    import httpx

    def get(c: httpx.Client) -> list[ResultsEvent]:
        c.get("https://www.nseindia.com/")  # sets the cookies the API requires
        response = c.get(
            NSE_BOARD_MEETINGS_URL,
            params={
                "index": "equities",
                "from_date": start.strftime("%d-%m-%Y"),
                "to_date": end.strftime("%d-%m-%Y"),
            },
        )
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, list):
            raise ValueError(f"unexpected NSE board-meetings response: {str(body)[:120]}")
        return parse_nse_board_meetings_json(body)

    if client is not None:
        return get(client)  # type: ignore[arg-type]
    with httpx.Client(headers=_NSE_HEADERS, timeout=60, follow_redirects=True) as c:
        return get(c)
