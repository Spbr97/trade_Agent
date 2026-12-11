"""Fetch NSE's results calendar on the laptop and load it into the server's store.

Since 2026-12-03 NSE's website answers the server with 403, so the server's own
`results-calendar` job cannot refresh results dates, and the stored dates end on 2027-01-18:
without new dates, earnings drift makes no calls in the Jan-Feb results season. The owner chose
on 2026-12-12 to fetch the calendar from his own connection instead (CLAUDE.md: routing around the
block from the server is not allowed; the owner's own connection is his call). This job:

  1. fetches NSE's public board-meeting calendar from this laptop (7 days back, 60 ahead), with
     the same parser the server job uses (tradedesk.data.results_calendar);
  2. writes the results meetings as a board-meetings CSV and pipes it over SSH to the server,
     where `tradedesk-cli data import-results` stores them (an idempotent upsert, exactly what
     the server job would have stored);
  3. alerts (desktop + ntfy) after FAILS_TO_ALERT failed runs in a row, and once when it works
     again. A run where this laptop has no internet is not a failure.

It reads and writes nothing else, never touches orders, and stores no secret. Run by a laptop
scheduled task (scripts/configure_push_results_task.ps1), weekdays 07:40 and 17:00 IST:

    python deploy/laptop/push_results.py
"""

from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from server_watch import HOST, KEY, _ssh, laptop_online  # noqa: E402

STATE = ROOT / "data" / "reports" / "push_results.json"
BACK_DAYS = 7
AHEAD_DAYS = 60
FAILS_TO_ALERT = 2
REMOTE_FILE = "/tmp/tradedesk_results_push.csv"
# Written to a fixed file the service user can read, imported, then removed.
REMOTE_COMMAND = (
    f"umask 022 && cat > {REMOTE_FILE} && "
    f"tradedesk-cli data import-results {REMOTE_FILE}; rc=$?; rm -f {REMOTE_FILE}; exit $rc"
)

Runner = Callable[..., subprocess.CompletedProcess[str]]


def to_csv(events: Sequence[Any]) -> str:
    """Board-meetings CSV in the columns `data import-results` reads."""

    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["SYMBOL", "PURPOSE", "BOARD MEETING DATE"])
    for e in sorted(events, key=lambda e: (e.event_date, e.symbol)):
        writer.writerow([e.symbol, e.purpose or "Financial Results", e.event_date.isoformat()])
    return out.getvalue()


def ist_today() -> date:
    return (datetime.now(UTC) + timedelta(hours=5, minutes=30)).date()


def fetch(today: date) -> list[Any]:
    from tradedesk.data.results_calendar import fetch_nse_board_meetings

    return fetch_nse_board_meetings(today - timedelta(days=BACK_DAYS),
                                    today + timedelta(days=AHEAD_DAYS))  # fmt: skip


def push(text: str, run: Runner = subprocess.run) -> str:
    """Pipe the CSV to the server and import it; returns the import's own line."""

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    args = [_ssh(), "-i", str(KEY), "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", HOST,
            REMOTE_COMMAND]  # fmt: skip
    done = run(args, input=text, capture_output=True, text=True, timeout=300,
               creationflags=flags)  # fmt: skip
    if done.returncode != 0:
        raise RuntimeError(f"server import failed ({done.returncode}): {done.stderr.strip()[:200]}")
    return done.stdout.strip().splitlines()[-1] if done.stdout.strip() else "imported"


def step(
    state: dict[str, Any], error: str | None, now: datetime
) -> tuple[dict[str, Any], str | None]:
    """Next state, and the alert to send (title|body) if any."""

    if error is None:
        message = None
        if state.get("alerted"):
            message = "results dates flowing again|The laptop loaded NSE's results calendar."
        return {"last_ok": now.isoformat(), "fails": 0}, message
    fails = int(state.get("fails", 0)) + 1
    new = {**state, "fails": fails, "last_error": error}
    if fails >= FAILS_TO_ALERT and not state.get("alerted"):
        new["alerted"] = True
        last = state.get("last_ok", "never")
        return new, ("RESULTS DATES NOT UPDATING|"
                     f"{fails} laptop pushes in a row failed (last success {last}): {error}\n"
                     "Earnings drift needs fresh results dates.")  # fmt: skip
    return new, None


def main() -> int:
    from tradedesk.task_health import alert

    now = datetime.now(UTC)
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if not laptop_online():
        print(f"{now.isoformat(timespec='seconds')} laptop offline: nothing pushed")
        return 0
    error = None
    try:
        events = fetch(ist_today())
        if not events:
            raise ValueError("NSE returned no results meetings")
        line = push(to_csv(events))
        print(f"{now.isoformat(timespec='seconds')} {len(events)} results meetings pushed: {line}")
    except Exception as exc:  # noqa: BLE001 - every failure is counted and reported, not raised
        error = repr(exc)[:200]
        print(f"{now.isoformat(timespec='seconds')} push failed: {error}")
    state, message = step(state, error, now)
    if message:
        title, body = message.split("|", 1)
        alert(title, body, urgent=error is not None)
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state), encoding="utf-8")
    return 1 if error else 0


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main())
