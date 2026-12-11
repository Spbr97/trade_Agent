"""Outside dead man's switch: tell a service off this server that the server is alive.

A dead server sends no alerts. The laptop's `deploy/laptop/server_watch.py` catches that, but
only while the laptop is on; with the laptop shut, a server that dies at night stays silent
until someone looks. This job closes that gap. Every 5 minutes (heartbeat.timer) it pings an
outside "dead man's switch" check (healthchecks.io or any service that alerts when pings
stop, pointed at the same ntfy topic), so the alert comes from outside when pings stop.

It pings only while the server's own hourly health check is still writing
`data/reports/health.json` (fresh within STALE_MINUTES, the same line the laptop uses). So
the outside alert means "the server, or its health check, has gone quiet" - the two cases in
which the server cannot tell you itself. Job failures are not its business: the health check
already pushes those through ntfy.

Off until the owner puts the check's ping URL in the root-only env file:
    DEADMAN_PING_URL=https://hc-ping.com/<uuid>     (in /etc/tradedesk/env)
With no URL it prints "not configured" and exits 0. The URL is never printed or logged.

    python deploy/linux/heartbeat.py [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
HEALTH = ROOT / "data" / "reports" / "health.json"
STATE = ROOT / "data" / "reports" / "heartbeat.json"
URL_VAR = "DEADMAN_PING_URL"
STALE_MINUTES = 90  # same line as deploy/laptop/server_watch.py
TIMEOUT_S = 10
TRIES = 2


def ping_url(env: Mapping[str, str]) -> str | None:
    """The configured ping URL, or None when it is missing or not a plain https address."""

    url = env.get(URL_VAR, "").strip()
    if not url.startswith("https://") or any(ch.isspace() for ch in url):
        return None
    return url


def health_problem(health: Mapping[str, Any] | None, now: datetime) -> str | None:
    """Why the server should NOT ping (its health check is silent), or None when it should."""

    if health is None:
        return "health.json missing or unreadable"
    stamp = health.get("checked_at") or health.get("generated_at")
    try:
        checked = datetime.fromisoformat(str(stamp))
    except ValueError:
        return "health.json has no readable timestamp"
    if checked.tzinfo is None:
        return "health.json timestamp has no time zone"
    age = now - checked
    if age > timedelta(minutes=STALE_MINUTES):
        return f"health check silent for {int(age.total_seconds() // 60)} min"
    return None


def read_health(path: Path = HEALTH) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def send_ping(
    url: str,
    opener: Callable[..., Any] = urllib.request.urlopen,
    tries: int = TRIES,
) -> str | None:
    """GET the ping URL; None on success, else a short reason (never the URL itself)."""

    reason = "not tried"
    for _ in range(max(1, tries)):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "tradedesk-heartbeat"})
            with opener(request, timeout=TIMEOUT_S) as response:
                status = int(getattr(response, "status", 200))
            if 200 <= status < 300:
                return None
            reason = f"HTTP {status}"
        except Exception as exc:  # noqa: BLE001 - every failure is reported, not raised
            reason = type(exc).__name__
    return reason


def run(
    env: Mapping[str, str],
    now: datetime,
    health: Mapping[str, Any] | None,
    pinger: Callable[[str], str | None] = send_ping,
    dry_run: bool = False,
) -> dict[str, Any]:
    """One heartbeat decision. Returns what happened, for the state file and the log."""

    result: dict[str, Any] = {"checked_at": now.isoformat(timespec="seconds")}
    url = ping_url(env)
    if url is None:
        result.update(action="skip", reason=f"{URL_VAR} not configured")
        return result
    problem = health_problem(health, now)
    if problem is not None:
        # Stay silent on purpose: the outside check alerts once pings stop.
        result.update(action="hold", reason=problem)
        return result
    if dry_run:
        result.update(action="would_ping")
        return result
    failure = pinger(url)
    result.update(action="ping", ok=failure is None)
    if failure is not None:
        result["reason"] = failure
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="decide, but do not ping")
    args = parser.parse_args(argv)
    result = run(os.environ, datetime.now(UTC), read_health(), dry_run=args.dry_run)
    if not args.dry_run:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))
    return 1 if result.get("action") == "ping" and not result.get("ok") else 0


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main())
