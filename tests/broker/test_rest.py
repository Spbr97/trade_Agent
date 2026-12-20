from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
import respx

from tradedesk.broker.indstocks.models import IST, Interval
from tradedesk.broker.indstocks.rest import BASE_URL, ApiError, IndstocksClient, api_code

HIST = f"{BASE_URL}/market/historical"


def candle(ts: datetime, px: float = 100.0) -> dict[str, Any]:
    return {"ts": int(ts.timestamp()), "o": px, "h": px + 1, "l": px - 1, "c": px, "v": 10}


@respx.mock
async def test_profile_uses_authorization_header(client: IndstocksClient) -> None:
    route = respx.get(f"{BASE_URL}/user/profile").mock(
        return_value=httpx.Response(
            200, json={"status": "success", "data": {"user_id": "u1", "ucc": "ABC"}}
        )
    )
    p = await client.profile()
    assert p.user_id == "u1" and p.ucc == "ABC"
    assert route.calls[0].request.headers["Authorization"] == "tok-0"


@respx.mock
async def test_candles_single_window_parses_ts_as_seconds(client: IndstocksClient) -> None:
    t = datetime(2026, 9, 10, 9, 15, tzinfo=IST)
    route = respx.get(f"{HIST}/15minute").mock(
        return_value=httpx.Response(
            200,
            json={"success": True, "data": {"NSE_3045": {"candles": [candle(t, 788.8)]}}},
        )
    )
    got = await client.candles(Interval.M15, ["NSE_3045", "NSE_2885"], t, t + timedelta(days=1))
    c = got["NSE_3045"][0]
    assert c.ts == t and c.close == 788.8 and c.volume == 10
    assert c.close_time == t + timedelta(minutes=15)
    assert got["NSE_2885"] == []  # absent from data => no candles, not an error
    params = dict(route.calls[0].request.url.params)
    assert params["scrip-codes"] == "NSE_3045,NSE_2885"
    assert params["start_time"] == str(int(t.timestamp() * 1000))  # request times are ms


async def test_candles_rejects_more_than_five_codes(client: IndstocksClient) -> None:
    t = datetime(2026, 9, 10, tzinfo=IST)
    with pytest.raises(ValueError, match="at most 5"):
        await client.candles(Interval.D1, [f"NSE_{i}" for i in range(6)], t, t)


@respx.mock
async def test_history_pages_backwards_in_max_windows_and_dedups(
    client: IndstocksClient,
) -> None:
    # 20 days of 15-minute candles → max window is 7 days → 3 calls, walking backwards.
    end = datetime(2026, 9, 11, tzinfo=IST)
    start = end - timedelta(days=20)
    seen_windows: list[tuple[int, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        s, e = int(p["start_time"]), int(p["end_time"])
        seen_windows.append((s, e))
        # Server returns one candle at the window start, plus a duplicate straddling
        # the boundary and one *outside* the window (doc: wider requests get max window).
        ts0 = datetime.fromtimestamp(s / 1000, tz=IST)
        candles = [candle(ts0), candle(ts0 + timedelta(days=1)), candle(end + timedelta(days=1))]
        return httpx.Response(200, json={"success": True, "data": {"NSE_1": {"candles": candles}}})

    respx.get(f"{HIST}/15minute").mock(side_effect=handler)
    got = await client.candles_history(Interval.M15, ["NSE_1"], start, end)

    assert len(seen_windows) == 3
    widths = [(e - s) / 86_400_000 for s, e in seen_windows]
    assert widths == [7, 7, 6]  # last window is the remainder
    assert seen_windows[0][1] == int(end.timestamp() * 1000)  # first call ends at `end`
    assert seen_windows[-1][0] == int(start.timestamp() * 1000)  # last call starts at `start`
    ts = [c.ts for c in got["NSE_1"]]
    assert ts == sorted(ts) and len(ts) == len(set(ts))
    assert all(start <= t < end for t in ts)  # out-of-window candle dropped


@respx.mock
async def test_history_batches_codes_five_at_a_time(client: IndstocksClient) -> None:
    end = datetime(2026, 9, 11, tzinfo=IST)
    codes = [f"NSE_{i}" for i in range(7)]
    route = respx.get(f"{HIST}/1day").mock(
        return_value=httpx.Response(200, json={"success": True, "data": {}})
    )
    got = await client.candles_history(Interval.D1, codes, end - timedelta(days=30), end)
    assert route.call_count == 2
    assert set(got) == set(codes)
    first = route.calls[0].request.url.params["scrip-codes"].split(",")
    assert len(first) == 5


def test_api_code_renames_only_index_codes() -> None:
    assert api_code("NSE_40000001") == "NIDX_40000001"  # NIFTY 50
    assert api_code("BSE_40000006") == "BIDX_40000006"  # SENSEX
    assert api_code("NSE_2885") == "NSE_2885"
    assert api_code("NSE_766875") == "NSE_766875"
    assert api_code("CDX_BTCINR") == "CDX_BTCINR"


@respx.mock
async def test_index_codes_go_out_as_nidx_and_come_back_as_stored(
    client: IndstocksClient,
) -> None:
    t = datetime(2026, 11, 20, tzinfo=IST)
    route = respx.get(f"{HIST}/1day").mock(
        return_value=httpx.Response(200, json={"success": True, "data": {
            "NIDX_40000001": {"candles": [candle(t, 25800.6)]},
            "NSE_2885": {"candles": [candle(t, 1367.0)]},
        }})  # fmt: skip
    )
    got = await client.candles(Interval.D1, ["NSE_40000001", "NSE_2885"], t, t + timedelta(1))
    assert dict(route.calls[0].request.url.params)["scrip-codes"] == "NIDX_40000001,NSE_2885"
    assert got["NSE_40000001"][0].close == 25800.6 and got["NSE_2885"][0].close == 1367.0
    assert got["NSE_40000001"][0].scrip_code == "NSE_40000001"
    respx.get(f"{BASE_URL}/market/quotes/ltp").mock(
        return_value=httpx.Response(200, json={"status": "success", "data": {
            "NIDX_40000107": {"live_price": 17.73}}})  # fmt: skip
    )
    q = await client.quotes_ltp(["NSE_40000107"])
    assert q["NSE_40000107"].live_price == 17.73


@respx.mock
async def test_quotes_full_chunks_at_1000(client: IndstocksClient) -> None:
    codes = [f"NSE_{i}" for i in range(1001)]

    def handler(request: httpx.Request) -> httpx.Response:
        batch = request.url.params["scrip-codes"].split(",")
        data = {
            c: {"live_price": 1.5, "volume": 7, "52week_high": 9.0, "market_depth": {}}
            for c in batch
        }
        return httpx.Response(200, json={"status": "success", "data": data})

    route = respx.get(f"{BASE_URL}/market/quotes/full").mock(side_effect=handler)
    got = await client.quotes_full(codes)
    assert route.call_count == 2
    assert len(got) == 1001
    q = got["NSE_0"]
    assert q.live_price == 1.5 and q.volume == 7 and q.week52_high == 9.0


@respx.mock
async def test_429_backs_off_then_succeeds(client: IndstocksClient, sleeps: list[float]) -> None:
    route = respx.get(f"{BASE_URL}/market/quotes/ltp").mock(
        side_effect=[
            httpx.Response(429, json={"error": "Rate limit exceeded", "success": False}),
            httpx.Response(503, json={"status": "error", "error_type": "NetworkException"}),
            httpx.Response(200, json={"status": "success", "data": {"NSE_1": {"live_price": 2}}}),
        ]
    )
    got = await client.quotes_ltp(["NSE_1"])
    assert got["NSE_1"].live_price == 2.0
    assert route.call_count == 3
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0]  # exponential


@respx.mock
async def test_400_is_not_retried(client: IndstocksClient, sleeps: list[float]) -> None:
    route = respx.get(f"{HIST}/1day").mock(
        return_value=httpx.Response(
            400, json={"debug_info": "invalid interval.", "message": "Bad request"}
        )
    )
    t = datetime(2026, 9, 10, tzinfo=IST)
    with pytest.raises(ApiError, match="invalid interval") as exc:
        await client.candles(Interval.D1, ["NSE_1"], t, t + timedelta(days=1))
    assert exc.value.status == 400
    assert route.call_count == 1 and sleeps == []


@respx.mock
async def test_403_refreshes_token_once(client: IndstocksClient) -> None:
    respx.post(f"{BASE_URL}/generate/token").mock(
        return_value=httpx.Response(200, json={"token": "tok-1"})
    )
    route = respx.get(f"{BASE_URL}/funds").mock(
        side_effect=[
            httpx.Response(403, json={"status": "error", "error_type": "TokenException"}),
            httpx.Response(200, json={"status": "success", "data": {"eq_charges": 12.5}}),
        ]
    )
    funds = await client.funds()
    assert funds.eq_charges == 12.5
    assert route.calls[0].request.headers["Authorization"] == "tok-0"
    assert route.calls[1].request.headers["Authorization"] == "tok-1"


@respx.mock
async def test_403_twice_raises(client: IndstocksClient) -> None:
    respx.post(f"{BASE_URL}/generate/token").mock(
        return_value=httpx.Response(200, json={"token": "tok-1"})
    )
    respx.get(f"{BASE_URL}/funds").mock(
        return_value=httpx.Response(403, json={"status": "error", "error_type": "TokenException"})
    )
    with pytest.raises(ApiError) as exc:
        await client.funds()
    assert exc.value.error_type == "TokenException"
    # The next occurrence must say which it was, without ever showing a token.
    assert "token rejected at age 0h00m00s, replacement age 0h00m00s" in str(exc.value)
    assert "replacement rejected too" in str(exc.value)
    assert "tok-" not in str(exc.value)


@respx.mock
async def test_a_recovered_403_logs_the_token_ages_and_never_the_token(
    client: IndstocksClient, clock: Any, caplog: pytest.LogCaptureFixture
) -> None:
    clock.advance(86_000)  # inside its 24 hours, so it is still used
    respx.post(f"{BASE_URL}/generate/token").mock(
        return_value=httpx.Response(200, json={"token": "tok-1"})
    )
    respx.get(f"{BASE_URL}/funds").mock(
        side_effect=[
            httpx.Response(403, json={"status": "error", "error_type": "TokenException"}),
            httpx.Response(200, json={"status": "success", "data": {"eq_charges": 12.5}}),
        ]
    )
    with caplog.at_level("WARNING"):
        await client.funds()
    assert "token rejected at age 23h53m20s, replacement age 0h00m00s" in caplog.text
    assert "tok-" not in caplog.text


@respx.mock
async def test_success_false_envelope_raises(client: IndstocksClient) -> None:
    respx.get(f"{BASE_URL}/market/quotes/ltp").mock(
        return_value=httpx.Response(200, json={"message": "invalid scrip", "success": False})
    )
    with pytest.raises(ApiError, match="invalid scrip"):
        await client.quotes_ltp(["NSE_X"])


@respx.mock
async def test_instruments_csv_is_returned_raw(client: IndstocksClient) -> None:
    csv = "EXCH,SEGMENT,SECURITY_ID\nNSE,NIFTY 50,40000001\n"
    respx.get(f"{BASE_URL}/market/instruments").mock(
        return_value=httpx.Response(200, text=csv, headers={"content-type": "text/csv"})
    )
    idx = await client.index_instruments()
    assert idx[0].name == "NIFTY 50" and idx[0].scrip_code == "NSE_40000001"
    with pytest.raises(ValueError):
        await client.instruments_csv("bonds")


@respx.mock
async def test_history_pads_the_first_window_near_now(client: IndstocksClient) -> None:
    """Live API quirk (2026-09-11): a window ending at/near `end` shorter than
    MIN_WINDOW_PAD silently drops the most recent day. An incremental load for a code
    already up to date through yesterday calls candles_history(start=today, end=now) -
    exactly that shape. The first window must be padded earlier; later windows must not
    change (they already end well before `end`, so the quirk does not apply there)."""
    end = datetime(2026, 9, 11, 21, 0, tzinfo=IST)
    start = end.replace(hour=0, minute=0, second=0, microsecond=0)  # a few hours of span
    seen: list[tuple[int, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        seen.append((int(p["start_time"]), int(p["end_time"])))
        return httpx.Response(200, json={"success": True, "data": {"NSE_1": {"candles": []}}})

    respx.get(f"{HIST}/1day").mock(side_effect=handler)
    await client.candles_history(Interval.D1, ["NSE_1"], start, end)

    assert len(seen) == 1  # padded window already reaches back past `start`
    s, e = seen[0]
    assert e == int(end.timestamp() * 1000)
    span_days = (e - s) / 86_400_000
    assert span_days >= 6  # MIN_WINDOW_PAD, not the few-hour natural span


@respx.mock
async def test_history_padding_does_not_change_later_windows(
    client: IndstocksClient,
) -> None:
    """Regression: only the first (most recent) window may be padded; a plain backward
    paging call over many days must page exactly as before (windows sized to the max,
    remainder last, never past `start`)."""
    end = datetime(2026, 9, 11, tzinfo=IST)
    start = end - timedelta(days=20)
    seen: list[tuple[int, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        seen.append((int(p["start_time"]), int(p["end_time"])))
        return httpx.Response(200, json={"success": True, "data": {"NSE_1": {"candles": []}}})

    respx.get(f"{HIST}/15minute").mock(side_effect=handler)
    await client.candles_history(Interval.M15, ["NSE_1"], start, end)

    assert len(seen) == 3
    widths = [(e - s) / 86_400_000 for s, e in seen]
    assert widths == [7, 7, 6]
    assert seen[-1][0] == int(start.timestamp() * 1000)


@respx.mock
async def test_transport_stats_count_requests_retries_and_errors(
    client: IndstocksClient,
) -> None:
    respx.get(f"{BASE_URL}/market/quotes/ltp").mock(
        side_effect=[
            httpx.Response(429, json={"error": "Rate limit exceeded", "success": False}),
            httpx.Response(200, json={"status": "success", "data": {"NSE_1": {"live_price": 2}}}),
        ]
    )
    await client.quotes_ltp(["NSE_1"])
    assert client.stats.requests == 2
    assert client.stats.retries == 1
    assert client.stats.api_errors == 0
    assert client.stats.backoff_seconds > 0
    assert client.stats.http_seconds >= 0 and client.stats.limiter_wait_seconds >= 0

    respx.get(f"{HIST}/1day").mock(
        return_value=httpx.Response(400, json={"debug_info": "Invalid scrip codes."})
    )
    t = datetime(2026, 9, 10, tzinfo=IST)
    with pytest.raises(ApiError):
        await client.candles(Interval.D1, ["NSE_1"], t, t + timedelta(days=1))
    assert client.stats.requests == 3
    assert client.stats.retries == 1  # a 400 is not retried
    assert client.stats.api_errors == 1


@respx.mock
async def test_a_moved_stock_is_asked_for_by_its_new_id_and_kept_under_the_old(
    client: IndstocksClient,
) -> None:
    client.moved = {"NSE_2859": "NSE_6005"}
    t = datetime(2026, 12, 14, tzinfo=IST)
    route = respx.get(f"{HIST}/1day").mock(
        return_value=httpx.Response(200, json={"success": True, "data": {
            "NSE_6005": {"candles": [candle(t, 1204.7)]},
        }})  # fmt: skip
    )
    got = await client.candles(Interval.D1, ["NSE_2859"], t, t + timedelta(1))
    assert dict(route.calls[0].request.url.params)["scrip-codes"] == "NSE_6005"
    assert list(got) == ["NSE_2859"]
    assert (got["NSE_2859"][0].scrip_code, got["NSE_2859"][0].close) == ("NSE_2859", 1204.7)
    respx.get(f"{BASE_URL}/market/quotes/ltp").mock(
        return_value=httpx.Response(
            200, json={"success": True, "data": {"NSE_6005": {"live_price": 1125.1}}}
        )
    )
    assert (await client.quotes_ltp(["NSE_2859"]))["NSE_2859"].live_price == 1125.1
