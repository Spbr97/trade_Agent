"""Run a script under pythonw.exe (no console window) with its output sent to a log file.

Usage (scheduled task): pythonw.exe scripts/run_hidden.py <log-name> <script.py> [args...]
The script runs exactly as `python <script.py> [args...]` would; the special name `tradedesk`
runs the console script (`tradedesk [args...]`) instead. stdout/stderr are appended to
data/logs/<log-name>.log, and the exit code is preserved.
"""

from __future__ import annotations

import json
import os
import runpy
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BATCH_DB_LOCK_WAIT_S = "300"  # see data/candle_store.py LOCK_WAIT_ENV


def _market_holiday(log_name: str) -> bool:
    """An equity job on an exchange holiday is skipped. Any problem reading the calendar runs
    the job as usual - a missed skip costs a pointless run, a wrong skip would cost a session."""

    try:
        from tradedesk.market_calendar import skip_today

        return skip_today(log_name, datetime.now().date(), ROOT / "config" / "market_calendar.yaml")
    except Exception:  # noqa: BLE001
        return False


NSE_SITE_JOBS = frozenset({
    "filings-watch", "results-calendar", "results-short-forward", "ipo-forward",
    "convergence-forward",
})  # fmt: skip
NSE_ACCESS = Path("data") / "reports" / "nse_site_access.json"  # under ROOT
NSE_RETRY_HOURS = 6.0


def _nse_state() -> dict[str, str]:
    try:
        return dict(json.loads((ROOT / NSE_ACCESS).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return {}


def _nse_wait(log_name: str, now: datetime) -> str | None:
    """While www.nseindia.com refuses this machine (403 from its CDN, first seen 2026-12-03),
    an NSE-site job runs at most once every NSE_RETRY_HOURS; the runs between are skipped
    quietly. Retrying a block every 15 minutes only keeps the machine flagged."""

    state = _nse_state() if log_name in NSE_SITE_JOBS else {}
    if not state.get("blocked_since"):
        return None
    try:
        last = datetime.fromisoformat(state["last_try"])
    except (KeyError, ValueError):
        return None
    if (now - last).total_seconds() >= NSE_RETRY_HOURS * 3600:
        return None
    return f"NSE site refusing this server since {state['blocked_since']}; last try {last:%F %R}"


def _nse_refused(exc: BaseException) -> bool:
    """A 403 from an nseindia host anywhere in the exception chain."""

    seen: BaseException | None = exc
    while seen is not None:
        text = str(seen)
        if "403" in text and "nseindia" in text:
            return True
        seen = seen.__cause__ or seen.__context__
    return False


def _nse_record(log_name: str, now: datetime, refused: bool) -> bool:
    """Update the shared NSE state after an NSE-site job; True if this is a new block."""

    if log_name not in NSE_SITE_JOBS:
        return False
    state = _nse_state()
    if not refused:
        if state:
            (ROOT / NSE_ACCESS).unlink(missing_ok=True)
        return False
    new = not state.get("blocked_since")
    state.setdefault("blocked_since", now.isoformat(timespec="seconds"))
    state["last_try"] = now.isoformat(timespec="seconds")
    state["last_job"] = log_name
    (ROOT / NSE_ACCESS).parent.mkdir(parents=True, exist_ok=True)
    (ROOT / NSE_ACCESS).write_text(json.dumps(state, indent=1), encoding="utf-8")
    return new


def main() -> int:
    log_name, script, *args = sys.argv[1:]
    if not log_name.endswith("live-session"):
        # Batch jobs wait out another job's DuckDB lock instead of failing; a live session
        # keeps the short default so it never sits blocked during market hours.
        os.environ.setdefault("TRADEDESK_DB_LOCK_WAIT_S", BATCH_DB_LOCK_WAIT_S)
    log_dir = ROOT / "data" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    target = Path(script)
    if script != "tradedesk" and not target.is_absolute():
        target = ROOT / target
    with (log_dir / f"{log_name}.log").open("a", encoding="utf-8", buffering=1) as log:
        sys.stdout = sys.stderr = log
        log.write(f"\n=== {datetime.now().isoformat(timespec='seconds')} {target.name} {args}\n")
        if _market_holiday(log_name):
            log.write("NSE/BSE holiday (config/market_calendar.yaml): equity job skipped\n")
            return 0
        started = datetime.now()
        waiting = _nse_wait(log_name, started)
        if waiting:
            log.write(f"{waiting}; skipped until {NSE_RETRY_HOURS:g} hours after it\n")
            return 0
        sys.argv = [str(target), *args]
        try:
            if script == "tradedesk":
                sys.path.insert(0, str(ROOT))  # a console script gets no repo root
                from tradedesk.cli import app

                app()
            else:
                sys.path.insert(0, str(target.parent))
                runpy.run_path(str(target), run_name="__main__")
        except SystemExit as exit_:
            code = exit_.code
            code = code if isinstance(code, int) else (0 if code is None else 1)
            if code == 0:
                _nse_record(log_name, started, refused=False)
            return code
        except BaseException as exc:
            import traceback

            traceback.print_exc()
            nse_job = log_name in NSE_SITE_JOBS
            if nse_job and _nse_refused(exc) and not _nse_record(log_name, started, refused=True):
                log.write("NSE site still refusing this server; not counted as a new failure\n")
                return 0  # the first refusal already failed the job and pushed
            return 1
        _nse_record(log_name, started, refused=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
