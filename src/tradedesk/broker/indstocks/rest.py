"""Async REST client for the INDstocks read-only endpoints (docs/indstocks-api.md).

Scope: profile, funds, instruments, historical candles, quotes. Order placement is
deliberately absent (CLAUDE.md hard rule; Milestone M12 only).

Every call goes through `RateLimiter` and the retry policy from the doc's Error Bucket:
- 429, 5xx, NetworkException / ServiceUnavailable / GatewayTimeout → back off and retry;
- 401/403 TokenException → regenerate the token once, then retry;
- 400/404/405 and other 4xx → raise `ApiError`, no retry.

Undocumented quirk observed live (2026-09-11): a `/market/historical` call whose window
spans less than a few days AND ends at "now" silently omits the most recent day's candle,
even though the same end time in a wider window returns it correctly. Not a rate limit or
error - the response is 200 with that day simply missing. `candles_history` pads its
paging window (MIN_WINDOW_PAD) to stay clear of this; a bare `candles()` call with a
narrow recent window can still hit it - prefer `candles_history` for anything that might
run near "today".
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import perf_counter
from typing import Any

import httpx

from tradedesk.broker.indstocks.auth import TokenProvider
from tradedesk.broker.indstocks.instruments import parse_index_csv, parse_instruments_csv
from tradedesk.broker.indstocks.models import (
    IST,
    Candle,
    FullQuote,
    Funds,
    IndexInstrument,
    Instrument,
    Interval,
    LtpQuote,
    Profile,
)
from tradedesk.broker.indstocks.ratelimit import Category, RateLimiter

BASE_URL = "https://api.indstocks.com"
MAX_CANDLE_CODES_PER_CALL = 5
MIN_WINDOW_PAD = timedelta(days=6)  # stays clear of the narrow-window-near-now quirk above
MAX_QUOTE_CODES_PER_CALL = 1000
MAX_ATTEMPTS = 5
_INDEX_PREFIX = {"NSE": "NIDX_", "BSE": "BIDX_"}


def api_code(code: str) -> str:
    """The REST name of a scrip code. From 2026-11-20 the API answers index codes written
    NSE_/BSE_ + security id (ids 4000xxxx, /market/instruments?source=index) with
    DATA_NOT_AVAILABLE and serves them as NIDX_/BIDX_ + id instead, candles from 2017 and
    quotes alike (checked 2026-11-26). Stored data and every caller keep the NSE_/BSE_ code;
    only the request and the reply keys are translated here."""
    exch, _, sid = code.partition("_")
    if exch in _INDEX_PREFIX and len(sid) == 8 and sid.startswith("4000"):
        return _INDEX_PREFIX[exch] + sid
    return code
BACKOFF_BASE_SECONDS = 0.5
BACKOFF_CAP_SECONDS = 8.0

_RETRYABLE_TYPES = {
    "NetworkException",
    "ServiceUnavailableException",
    "GatewayTimeoutException",
}

log = logging.getLogger(__name__)


def _age(seconds: float | None) -> str:
    if seconds is None:
        return "unknown"
    return f"{int(seconds // 3600)}h{int(seconds % 3600 // 60):02d}m{int(seconds % 60):02d}s"


class ApiError(Exception):
    def __init__(self, status: int, message: str, error_type: str | None = None) -> None:
        super().__init__(f"HTTP {status} {error_type or ''}: {message}".replace("  ", " "))
        self.status = status
        self.message = message
        self.error_type = error_type


def _error_details(resp: httpx.Response) -> tuple[str, str | None]:
    """Doc: check HTTP status first, then whichever of error_type/debug_info/message/error."""
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200], None
    if not isinstance(body, dict):
        return str(body)[:200], None
    error_type = body.get("error_type")
    for key in ("debug_info", "message", "error"):
        if body.get(key):
            return str(body[key]), error_type
    return resp.text[:200], error_type


def _to_epoch_ms(dt: datetime) -> int:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return int(dt.timestamp() * 1000)


def _chunks(items: Sequence[str], size: int) -> Iterable[Sequence[str]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


@dataclass
class TransportStats:
    """Cumulative counters for diagnostics only; nothing in the client reads them back, so
    they can never change what is sent or retried. Where a slow run spends its time:
    waiting on the rate limiter, fetching a token, in HTTP itself, or in retry backoff."""

    requests: int = 0  # HTTP attempts, retries included
    retries: int = 0  # attempts repeated after a retryable error or a token refresh
    api_errors: int = 0  # ApiErrors raised: HTTP rejections and 200 replies marked failed
    limiter_wait_seconds: float = 0.0
    token_seconds: float = 0.0
    http_seconds: float = 0.0
    backoff_seconds: float = 0.0


class IndstocksClient:
    def __init__(
        self,
        tokens: TokenProvider,
        http: httpx.AsyncClient | None = None,
        limiter: RateLimiter | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        max_attempts: int = MAX_ATTEMPTS,
        moved: Mapping[str, str] | None = None,
    ) -> None:
        self.tokens = tokens
        self.http = http or httpx.AsyncClient(base_url=BASE_URL, timeout=30.0)
        self.limiter = limiter or RateLimiter()
        self._sleep = sleep
        self._max_attempts = max_attempts
        self.stats = TransportStats()
        self.moved = dict(moved or {})  # data/moved_scrips.py: stored code -> code served now

    def _api(self, code: str) -> str:
        return api_code(self.moved.get(code, code))

    async def aclose(self) -> None:
        await self.http.aclose()

    # ------------------------------------------------------------------ transport

    async def _request(
        self,
        method: str,
        path: str,
        *,
        category: Category,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        refreshed = False
        token_trail = ""
        stats = self.stats
        for attempt in range(1, self._max_attempts + 1):
            if attempt > 1:
                stats.retries += 1
            t0 = perf_counter()
            await self.limiter.acquire(category)
            t1 = perf_counter()
            token = await self.tokens.get_token()
            t2 = perf_counter()
            resp = await self.http.request(
                method, path, params=params, headers={"Authorization": token}
            )
            t3 = perf_counter()
            stats.requests += 1
            stats.limiter_wait_seconds += t1 - t0
            stats.token_seconds += t2 - t1
            stats.http_seconds += t3 - t2
            status = resp.status_code
            if status // 100 == 2:
                return resp
            message, error_type = _error_details(resp)

            if status in (401, 403) and not refreshed:
                # TokenException: regenerate once, then retry the same request.
                t4 = perf_counter()
                rejected_age = self.tokens.age_seconds()
                await self.tokens.refresh(rejected_token=token)
                stats.token_seconds += perf_counter() - t4
                refreshed = True
                token_trail = (
                    f"token rejected at age {_age(rejected_age)}, "
                    f"replacement age {_age(self.tokens.age_seconds())}"
                )
                log.warning("%s %s: %s", method, path, token_trail)
                continue
            if status in (401, 403):
                # Ages only, never the token: a replacement of age ~0 was freshly generated and
                # still refused; one near 24h was an old token adopted from the shared cache.
                message = f"{message} [{token_trail}, replacement rejected too]"
            retryable = status == 429 or status >= 500 or error_type in _RETRYABLE_TYPES
            if retryable and attempt < self._max_attempts:
                delay = min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2 ** (attempt - 1))
                stats.backoff_seconds += delay
                await self._sleep(delay + random.uniform(0, 0.25))
                continue
            stats.api_errors += 1
            raise ApiError(status, message, error_type)
        raise ApiError(0, "retry loop exhausted")  # pragma: no cover

    async def _get_json(
        self, path: str, *, category: Category, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        resp = await self._request("GET", path, category=category, params=params)
        body = resp.json()
        if not isinstance(body, dict):
            self.stats.api_errors += 1
            raise ApiError(resp.status_code, f"unexpected body: {str(body)[:200]}")
        # Two envelopes exist: {"status": "success", ...} and {"success": true, ...}.
        ok = body.get("success", None)
        if ok is None:
            ok = body.get("status") == "success"
        if not ok:
            self.stats.api_errors += 1
            message, error_type = _error_details(resp)
            raise ApiError(resp.status_code, message, error_type)
        return body

    # ------------------------------------------------------------------- account

    async def profile(self) -> Profile:
        body = await self._get_json("/user/profile", category=Category.NON_TRADING)
        return Profile.model_validate(body["data"])

    async def funds(self) -> Funds:
        body = await self._get_json("/funds", category=Category.NON_TRADING)
        return Funds.model_validate(body["data"])

    async def order_book(self) -> list[dict[str, Any]]:
        """Today's orders (GET /order-book: order history, a Non-Trading API), raw rows.
        READ-ONLY - nothing in this client places, modifies or cancels an order (CLAUDE.md
        hard rule; order placement is Milestone M12)."""
        body = await self._get_json("/order-book", category=Category.NON_TRADING)
        return [dict(row) for row in body.get("data") or [] if isinstance(row, dict)]

    # --------------------------------------------------------------- instruments

    async def instruments_csv(self, source: str) -> str:
        """Raw CSV for source in {equity, fno, index}."""
        if source not in {"equity", "fno", "index"}:
            raise ValueError(f"source must be equity|fno|index, got {source!r}")
        resp = await self._request(
            "GET", "/market/instruments", category=Category.DATA, params={"source": source}
        )
        return resp.text

    async def equity_instruments(self) -> list[Instrument]:
        return parse_instruments_csv(await self.instruments_csv("equity"))

    async def fno_instruments(self) -> list[Instrument]:
        return parse_instruments_csv(await self.instruments_csv("fno"))

    async def index_instruments(self) -> list[IndexInstrument]:
        return parse_index_csv(await self.instruments_csv("index"))

    # ------------------------------------------------------------------- candles

    async def candles(
        self,
        interval: Interval,
        scrip_codes: Sequence[str],
        start: datetime,
        end: datetime,
    ) -> dict[str, list[Candle]]:
        """One call: ≤5 codes, window ≤ the interval's maximum. `end` is exclusive."""
        if len(scrip_codes) > MAX_CANDLE_CODES_PER_CALL:
            raise ValueError(f"at most {MAX_CANDLE_CODES_PER_CALL} scrip codes per call")
        if start > end:
            raise ValueError("start must not be after end")
        body = await self._get_json(
            f"/market/historical/{interval.value}",
            category=Category.DATA,
            params={
                "scrip-codes": ",".join(self._api(c) for c in scrip_codes),
                "start_time": _to_epoch_ms(start),
                "end_time": _to_epoch_ms(end),
            },
        )
        data = body.get("data") or {}
        out: dict[str, list[Candle]] = {}
        for code in scrip_codes:  # codes with no data are absent from `data`
            raw = data.get(self._api(code), {}).get("candles") or []
            out[code] = [Candle.from_api(code, interval, c) for c in raw]
        return out

    async def candles_history(
        self,
        interval: Interval,
        scrip_codes: Sequence[str],
        start: datetime,
        end: datetime,
        *,
        skip_invalid: bool = False,
    ) -> dict[str, list[Candle]]:
        """Any number of codes and any span: batches of 5, paging backwards from `end`
        in windows of the interval's maximum, de-duplicated by open time, sorted ascending.

        `skip_invalid` bisects a batch the API rejects as "Invalid scrip codes" and returns
        no candles for the lone rejected code instead of failing every healthy neighbour.
        Off by default: the history loader needs that error to track dead scrips."""
        if start.tzinfo is None:
            start = start.replace(tzinfo=IST)
        if end.tzinfo is None:
            end = end.replace(tzinfo=IST)
        window = timedelta(days=interval.max_window_days)
        result: dict[str, dict[datetime, Candle]] = {c: {} for c in scrip_codes}
        for batch in _chunks(list(scrip_codes), MAX_CANDLE_CODES_PER_CALL):
            win_end = end
            while win_end > start:
                win_start = max(start, win_end - window)
                if win_end == end:
                    # The first (most recent) window is the one at risk of the narrow-
                    # window-near-now quirk above. Pad it earlier when it would otherwise
                    # be narrower than MIN_WINDOW_PAD - never past the API's max window,
                    # and later iterations are unaffected (they already end well before
                    # "now"). Extra rows this pulls in are harmless: still filtered to
                    # ts in [start, end) below.
                    win_start = max(win_end - window, min(win_start, win_end - MIN_WINDOW_PAD))
                if skip_invalid:
                    got = await self._candles_skipping_invalid(
                        interval, batch, win_start, win_end
                    )
                else:
                    got = await self.candles(interval, batch, win_start, win_end)
                for code, candles in got.items():
                    bucket = result[code]
                    for c in candles:
                        if start <= c.ts < end:  # server may return more than asked
                            bucket[c.ts] = c
                win_end = win_start
        return {code: [b[k] for k in sorted(b)] for code, b in result.items()}

    async def _candles_skipping_invalid(
        self, interval: Interval, batch: Sequence[str], start: datetime, end: datetime
    ) -> dict[str, list[Candle]]:
        try:
            return await self.candles(interval, batch, start, end)
        except ApiError as exc:
            if "invalid scrip" not in str(exc).lower():
                raise
            if len(batch) == 1:
                return {batch[0]: []}
            mid = len(batch) // 2
            left = await self._candles_skipping_invalid(interval, batch[:mid], start, end)
            right = await self._candles_skipping_invalid(interval, batch[mid:], start, end)
            return {**left, **right}

    # -------------------------------------------------------------------- quotes

    async def quotes_full(self, scrip_codes: Sequence[str]) -> dict[str, FullQuote]:
        out: dict[str, FullQuote] = {}
        for batch in _chunks(list(scrip_codes), MAX_QUOTE_CODES_PER_CALL):
            body = await self._get_json(
                "/market/quotes/full",
                category=Category.QUOTE,
                params={"scrip-codes": ",".join(self._api(c) for c in batch)},
            )
            back = {self._api(c): c for c in batch}
            for key, raw in (body.get("data") or {}).items():
                code = back.get(key, key)
                out[code] = FullQuote.from_api(code, raw)
        return out

    async def quotes_ltp(self, scrip_codes: Sequence[str]) -> dict[str, LtpQuote]:
        out: dict[str, LtpQuote] = {}
        for batch in _chunks(list(scrip_codes), MAX_QUOTE_CODES_PER_CALL):
            body = await self._get_json(
                "/market/quotes/ltp",
                category=Category.QUOTE,
                params={"scrip-codes": ",".join(self._api(c) for c in batch)},
            )
            back = {self._api(c): c for c in batch}
            for key, raw in (body.get("data") or {}).items():
                code = back.get(key, key)
                out[code] = LtpQuote(scrip_code=code, live_price=float(raw["live_price"]))
        return out

    # ---------------------------------------------------------------- options

    async def list_expiries(self, underlying: str, segment: str = "DERIVATIVE") -> list[str]:
        """Upcoming expiry dates (ascending, YYYY-MM-DD strings) for `underlying`."""
        body = await self._get_json(
            "/market/instruments/expiries",
            category=Category.DATA,
            params={"underlying": underlying, "segment": segment},
        )
        return list(body.get("data") or [])

    async def option_chain(
        self,
        exchange: str,
        segment: str,
        underlying_scrip: str,
        expiry: str,
        strike_count: int = 10,
    ) -> dict[str, Any]:
        """Raw chain payload: {"underlying_ltp": ..., "expiry": ..., "strikes": {strike:
        {"ce": {...}, "pe": {...}}}}. Returned as a plain dict (not a pydantic model) since
        the only consumer today (scripts/options_snapshot.py) reduces it to two numbers and
        never stores the raw strikes - see that script for why."""
        body = await self._get_json(
            "/market/option-chain",
            category=Category.DATA,
            params={
                "exchange": exchange,
                "segment": segment,
                "underlying-scrip": underlying_scrip,
                "expiry": expiry,
                "strike_count": strike_count,
            },
        )
        return dict(body.get("data") or {})
