"""The outside heartbeat pings only while the server's health check is fresh, does nothing
until its URL is configured, and never lets a failure escape or the URL leak."""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
URL = "https://hc-ping.com/00000000-0000-0000-0000-000000000000"
NOW = datetime(2026, 12, 12, 3, 0, tzinfo=UTC)
IST = ZoneInfo("Asia/Kolkata")


def _load():
    spec = importlib.util.spec_from_file_location(
        "heartbeat", ROOT / "deploy" / "linux" / "heartbeat.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hb = _load()


def _health(minutes_ago: float) -> dict[str, str]:
    stamp = (NOW - timedelta(minutes=minutes_ago)).astimezone(IST)
    return {"checked_at": stamp.isoformat(), "status": "ok"}


class _Pinger:
    def __init__(self, failure: str | None = None) -> None:
        self.calls: list[str] = []
        self.failure = failure

    def __call__(self, url: str) -> str | None:
        self.calls.append(url)
        return self.failure


def test_no_url_means_no_ping() -> None:
    pinger = _Pinger()
    result = hb.run({}, NOW, _health(5), pinger=pinger)
    assert result["action"] == "skip"
    assert pinger.calls == []


def test_only_plain_https_urls_count() -> None:
    assert hb.ping_url({hb.URL_VAR: f"  {URL}\n"}) == URL
    assert hb.ping_url({hb.URL_VAR: "http://hc-ping.com/x"}) is None
    assert hb.ping_url({hb.URL_VAR: "https://hc-ping.com/a b"}) is None
    assert hb.ping_url({hb.URL_VAR: ""}) is None


def test_fresh_health_pings_once() -> None:
    pinger = _Pinger()
    result = hb.run({hb.URL_VAR: URL}, NOW, _health(65), pinger=pinger)
    assert result == {"checked_at": NOW.isoformat(timespec="seconds"), "action": "ping", "ok": True}
    assert pinger.calls == [URL]


def test_silent_health_check_holds_the_ping_so_the_outside_check_alerts() -> None:
    pinger = _Pinger()
    result = hb.run({hb.URL_VAR: URL}, NOW, _health(hb.STALE_MINUTES + 1), pinger=pinger)
    assert result["action"] == "hold"
    assert "silent for 91 min" in result["reason"]
    assert pinger.calls == []


def test_missing_or_broken_health_file_holds_the_ping() -> None:
    for health in (None, {}, {"checked_at": "not a time"}, {"checked_at": "2026-12-12T08:00:00"}):
        pinger = _Pinger()
        assert hb.run({hb.URL_VAR: URL}, NOW, health, pinger=pinger)["action"] == "hold"
        assert pinger.calls == []


def test_failed_ping_is_reported_without_the_url() -> None:
    result = hb.run({hb.URL_VAR: URL}, NOW, _health(5), pinger=_Pinger("URLError"))
    assert result["action"] == "ping" and result["ok"] is False
    assert URL not in json.dumps(result)


def test_dry_run_decides_but_never_pings() -> None:
    pinger = _Pinger()
    result = hb.run({hb.URL_VAR: URL}, NOW, _health(5), pinger=pinger, dry_run=True)
    assert result["action"] == "would_ping"
    assert pinger.calls == []


def test_send_ping_retries_then_reports_the_error_type_only() -> None:
    attempts: list[float] = []

    def boom(request, timeout):
        attempts.append(timeout)
        raise OSError(f"cannot reach {request.full_url}")

    assert hb.send_ping(URL, opener=boom, tries=2) == "OSError"
    assert attempts == [hb.TIMEOUT_S, hb.TIMEOUT_S]


def test_send_ping_accepts_2xx_and_rejects_other_statuses() -> None:
    class _Response:
        def __init__(self, status: int) -> None:
            self.status = status

        def __enter__(self):
            return self

        def __exit__(self, *exc) -> None:
            return None

    assert hb.send_ping(URL, opener=lambda r, timeout: _Response(200)) is None
    assert hb.send_ping(URL, opener=lambda r, timeout: _Response(404), tries=1) == "HTTP 404"


def test_read_health_tolerates_missing_and_bad_files(tmp_path: Path) -> None:
    assert hb.read_health(tmp_path / "absent.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert hb.read_health(bad) is None
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"checked_at": NOW.isoformat()}), encoding="utf-8")
    assert hb.read_health(good) == {"checked_at": NOW.isoformat()}


def test_install_script_installs_the_timer_and_never_writes_the_url() -> None:
    install = (ROOT / "deploy" / "linux" / "install.sh").read_text(encoding="utf-8")
    assert "systemctl enable --now heartbeat.timer" in install
    assert "DEADMAN_PING_URL=" not in install.replace("'^DEADMAN_PING_URL='", "")
    unit = (ROOT / "deploy" / "linux" / "heartbeat.service").read_text(encoding="utf-8")
    assert "EnvironmentFile=-/etc/tradedesk/env" in unit
    assert "User=tradedesk" in unit
