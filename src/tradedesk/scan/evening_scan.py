"""Evening scan (PLAN.md 2, 6): after the close, build tomorrow's watchlist.

Pipeline: market data as of `on` -> regime -> scan_day (the same function the backtester
runs) -> score/grade -> sizing -> filters (net R:R after costs, ATR band, turnover,
surveillance, regime) -> Watchlist, saved as JSON under data/watchlists/.

Parity rule (M6 'done when'): the signals on the watchlist for any past date are exactly
the backtester's signals for that date, because both call `build_snapshot` + `scan_day`.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from numbers import Real
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from tradedesk.backtest.runner import (
    BacktestConfig,
    MarketData,
    build_snapshot,
    prepare_market,
    regime_on,
)
from tradedesk.broker.indstocks.models import IST, Interval
from tradedesk.config.models import Settings
from tradedesk.data.candle_store import CandleStore
from tradedesk.engine.engine import scan_day
from tradedesk.engine.filters import apply_filters
from tradedesk.engine.regime import RegimeSnapshot
from tradedesk.engine.scoring import (
    EligibilityPolicy,
    Grade,
    Score,
    ScoreInputs,
    TrackRecord,
    no_evidence,
    pattern_quality,
    room_in_r,
    score_signal,
    trend_strength,
)
from tradedesk.engine.signals import SetupKind, Signal
from tradedesk.markets import Market, nse_market
from tradedesk.models import Side, TradeType, price_decimal
from tradedesk.profit_gate import AlertingSetup
from tradedesk.risk.sizing import SizeInputs, gap95_pct, position_size


@dataclass(frozen=True)
class OpenPositionInfo:
    """What the scan needs to know about a held position (from the journal in M9, or
    entered by hand until then)."""

    scrip_code: str
    entry: float
    stop: float
    qty: float
    sector: str | None = None


class WatchlistEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    signal: Signal
    score: int
    grade: Grade
    score_components: dict[str, float]
    score_notes: list[str]
    alertable: bool
    qty: float
    risk_amount: float
    risk_pct: float
    position_value: float
    size_caps: list[str]
    costs_round_trip: float
    net_rr_t1: float | None
    net_rr_t2: float | None
    results_in_sessions: int | None
    heat_before_pct: float
    heat_after_pct: float
    atr_pct: float | None
    avg_turnover: float | None
    rejected_for: list[str] = Field(default_factory=list)
    chart_path: str | None = None  # set by `tradedesk scan --charts`; attached to alerts
    # Set by prediction/predict.py::apply_probability (shadow or enabled) - the model's
    # p(T1 before stop), scored for every entry with computable features INCLUDING rejected
    # ones (2026-09-15) since it's purely informational there, never affecting alertability.
    # None until scored (ml disabled/shadow off entirely, no bundle for this setup, or a
    # stale model_version was skipped - see predict.py::is_current).
    probability: float | None = None
    sector: str | None = None
    sector_percentile: float | None = None
    # The exact adjusted feature row visible at decision time. This is deliberately a
    # compact source snapshot, not a later reload from mutable candle storage.
    source_bar: dict[str, float] = Field(default_factory=dict)
    # Exact scorer identity captured with the prediction. None means no current model
    # scored this entry; that is different from a model returning a low probability.
    model_version: str | None = None
    model_kind: str | None = None
    feature_version: str | None = None

    @property
    def on_watchlist(self) -> bool:
        return not self.rejected_for


class Watchlist(BaseModel):
    model_config = ConfigDict(frozen=True)

    on: date
    generated_at: datetime
    regime: RegimeSnapshot | None
    capital: float
    entries: list[WatchlistEntry]  # sorted by score, highest first; includes rejected ones
    open_positions: list[dict[str, Any]]
    # Frozen fee/tax/slippage inputs used to create the displayed net R:R. Historical
    # watchlists load with an empty mapping rather than receiving invented assumptions.
    execution_assumptions: dict[str, Any] = Field(default_factory=dict)

    @property
    def active(self) -> list[WatchlistEntry]:
        return [e for e in self.entries if e.on_watchlist]

    def by_grade(self, grade: Grade) -> list[WatchlistEntry]:
        return [e for e in self.active if e.grade is grade]


def scan_config(
    settings: Settings,
    on: date,
    setups: Sequence[SetupKind] | None = None,
    market: Market | None = None,
    *,
    fallback_to_all_if_none_enabled: bool = True,
    include_retired: bool = False,
) -> BacktestConfig:
    """`market` defaults to NSE (nse_market(settings)) so every existing caller - the CLI,
    mcp_server.py, run_evening_scan's own default - is unaffected; pass crypto_market(settings)
    to scan a different market (M13 Phase 4).

    `fallback_to_all_if_none_enabled` (added 2026-09-13): a REAL bug, found while
    investigating why the ML layer's per-setup numbers looked as bad as they did -
    config/setups.yaml marks every setup `enabled: false` with the comment "All ship
    disabled until backtested (M5) and reviewed", but when no `setups` were explicitly
    passed AND none were individually enabled, this function silently fell back to
    `list(SetupKind)` - every setup, "disabled" flag notwithstanding. The live `tradedesk
    scan` scheduled task calls this with no explicit setup filter, so that "ships disabled"
    safety gate has never actually been in effect: all three setups have been live and
    alerting the whole time. Kept `True` by default so `backtest`/`train`/research callers
    that omit `--setup` still get the old "test everything" convenience (that's a
    reasonable default when you're the one choosing to run the research tool) - the live
    `scan` CLI command below is the one place this is now explicitly set `False`."""
    market = market or nse_market(settings)
    # `include_retired`: the per-market signal trackers keep scanning a setup retired on
    # their market so it stays shadow-tracked (learning continues, it just stops being a
    # call) - see SetupConfig.retired_markets.
    kinds = (
        list(setups)
        if setups
        else [
            SetupKind(k)
            for k, v in settings.setups.setups.items()
            if (v.runs_on(market.name) if include_retired else v.active_on(market.name))
        ]
    )
    nothing_enabled = not any(v.enabled for v in settings.setups.setups.values())
    if not kinds and fallback_to_all_if_none_enabled and nothing_enabled:
        kinds = list(SetupKind)
    return BacktestConfig(
        setups=kinds,
        start=on,
        end=on,
        capital=float(settings.risk.trading_capital),
        risk=settings.risk,
        engine=settings.engine,
        setup_params={k: v.model_dump() for k, v in settings.setups.setups.items()},
        universe_rules=market.universe_rules,
        slippage_pct=float(market.costs.slippage_pct),
        costs=market.costs,
        qty_step=market.qty_step,
        min_notional=market.min_notional_inr,
        vix_required=market.vix_required,
    )


def _heat(positions: Sequence[OpenPositionInfo], capital: float) -> float:
    if capital <= 0:
        return 0.0
    return sum(max(0.0, p.entry - p.stop) * p.qty for p in positions) / capital


def _round_trip_cost(sig: Signal, qty: float, market: Market) -> float:
    if qty <= 0:
        return 0.0
    buy = market.costs.leg_cost(
        side=Side.BUY,
        trade_type=TradeType.DELIVERY,
        qty=qty,
        price=price_decimal(sig.trigger),
    )
    sell = market.costs.leg_cost(
        side=Side.SELL,
        trade_type=TradeType.DELIVERY,
        qty=qty,
        price=price_decimal(sig.t1),
    )
    return float(buy.total + sell.total)


def _eligibility_policy(settings: Settings) -> EligibilityPolicy:
    e = settings.setups.eligibility
    return EligibilityPolicy(
        min_score=e.min_score,
        min_trades=e.min_trades,
        min_oos_trades=e.min_oos_trades,
        accuracy_gate_enabled=e.accuracy_gate_enabled,
        min_win_rate=e.min_win_rate,
        min_win_rate_wilson_lb=e.min_win_rate_wilson_lb,
        min_expectancy_r=e.min_expectancy_r,
        must_beat_random_by_r=e.must_beat_random_by_r,
    )


# Owner-approved 2026-10-28: the rule setups that buy recent winners (r_high52_break, r_tsmom*,
# r_donchian*, r_ema20_bounce, ...) win or lose together, so on one evening their alertable
# calls share ONE full position's risk budget, best score first. Mean-reversion rules are a
# different bet and are not counted.
REVERSION_TRIGGERS = (
    "crsi2_dip", "double7_dip", "ibs_low", "bullish_engulfing", "rsi2_dip", "bollinger_dip",
    "rsi14_turn",
)  # fmt: skip
MOMENTUM_CLASS_REASON = "momentum class risk cap"


def momentum_class(setup: str) -> bool:
    return setup.startswith("r_") and not any(f"r_{t}_" in setup for t in REVERSION_TRIGGERS)


def cap_momentum_class(entries: Sequence[Any], budget_pct: float) -> list[Any]:
    """The entries with alertable momentum-class calls past `budget_pct` of capital (their
    combined risk, best score first - pass them sorted) turned into rejections."""
    used = 0.0
    out = []
    for entry in entries:
        if entry.alertable and momentum_class(entry.signal.setup.value):
            if used + entry.risk_pct > budget_pct + 1e-12:
                reason = (
                    f"{MOMENTUM_CLASS_REASON}: momentum rules already use {used:.2%} of the "
                    f"{budget_pct:.2%} they share tonight"
                )
                entry = entry.model_copy(
                    update={"alertable": False, "rejected_for": [*entry.rejected_for, reason]}
                )
            else:
                used += entry.risk_pct
        out.append(entry)
    return out


RETIRED_REASON_PREFIX = "retired by self-review on"
RESEARCH_ONLY_REASON_PREFIX = "research-only on"


def build_watchlist(
    md: MarketData,
    cfg: BacktestConfig,
    settings: Settings,
    on: date,
    *,
    open_positions: Sequence[OpenPositionInfo] = (),
    track_records: Mapping[str, TrackRecord] | None = None,
    surveillance: Mapping[str, str] | None = None,
    sector_percentile: Mapping[str, float] | None = None,
    market: Market | None = None,
    alerting: Mapping[str, AlertingSetup] | None = None,
    exclude_codes: Collection[str] = (),
) -> Watchlist:
    """`market` defaults to NSE, same reasoning as scan_config - pass crypto_market(settings)
    to build a crypto watchlist (M13 Phase 4). `cfg` should come from the matching
    scan_config(..., market=market) call so cfg.costs/universe_rules agree with it.

    `alerting` (profit_gate.alerting_setups) names setups whose profit verdict lets them
    alert on this market: TRADEABLE at full size, PROVISIONAL at a quarter. Such a setup's
    evidence comes from that verdict instead of the empty paper book, and its research-only
    flag no longer blocks it; the score floor, regime, filters and risk limits still apply.

    `exclude_codes` get no signal at all (data/moved_scrips.py: trade-for-trade stocks)."""
    market = market or nse_market(settings)
    policy = _eligibility_policy(settings)
    regime = regime_on(md, on, cfg)
    held = {p.scrip_code for p in open_positions}
    snapshot = build_snapshot(md, on, cfg, regime=regime, exclude=held | set(exclude_codes))
    signals = scan_day(
        snapshot, cfg.setups, cfg.setup_params, max_hold_sessions=cfg.risk.max_hold_sessions
    )

    capital = cfg.capital
    heat_before = _heat(open_positions, capital)
    regime_name = regime.regime.value if regime else None
    mult = regime.size_multiplier if regime else 1.0
    entries: list[WatchlistEntry] = []
    for sig in signals:
        feats = snapshot.features[sig.scrip_code]
        last = feats.iloc[-1]
        track = (track_records or {}).get(sig.setup.value) or no_evidence(policy)
        allowed = (alerting or {}).get(sig.setup.value)
        if allowed is not None:
            track = TrackRecord(
                trades=allowed.history_trades,
                expectancy_r=allowed.history_net_r,
                oos_trades=allowed.history_trades,
                eligible=True,
            )
        size_factor = allowed.size_factor if allowed is not None else 1.0
        size = position_size(
            SizeInputs(
                equity=capital,
                entry=sig.trigger,
                stop=sig.stop,
                max_risk_pct=float(cfg.risk.max_risk_per_trade_pct),
                max_position_value_pct=float(cfg.risk.max_position_value_pct),
                size_multiplier=(
                    mult if mult > 0 else 1.0
                )  # size shown even when risk_off blocks it
                * size_factor,
                gap_risk_cap_pct=float(cfg.risk.gap_risk_cap_pct),
                gap95_pct=gap95_pct(feats),
                available_heat_pct=float(cfg.risk.max_portfolio_heat_pct) - heat_before,
                qty_step=cfg.qty_step,
                min_notional=cfg.min_notional,
            )
        )
        atr_pct = float(last["atr_pct"]) if last.get("atr_pct") == last.get("atr_pct") else None
        turnover = (
            float((feats["close"] * feats["volume"]).iloc[-20:].mean())
            if len(feats) >= 20
            else None
        )
        flt = apply_filters(
            sig,
            qty=size.qty,
            atr_pct=atr_pct,
            avg_turnover=turnover,
            regime=regime_name,
            costs=market.costs,
            min_net_rr=cfg.risk.min_net_rr,
            min_avg_daily_turnover_inr=Decimal(str(market.universe_rules.min_avg_turnover_inr)),
            atr_pct_band=market.atr_pct_band,
            surveillance=surveillance,
        )
        score: Score = score_signal(  # policy passed below so the score floor is config-driven
            ScoreInputs(
                signal=sig,
                trend_strength=trend_strength(last),
                rs_percentile=sig.rs_percentile,
                sector_percentile=(sector_percentile or {}).get(sig.scrip_code),
                pattern_quality=pattern_quality(sig),
                room_r=room_in_r(sig),
                net_rr_t2=flt.net_rr_t2,
                regime=regime_name,
                track=track,
            ),
            policy,
        )
        rejected = list(flt.reasons)
        if not size.viable:
            rejected.append("size 0: " + (", ".join(size.caps) or "risk budget below one qty step"))
        if regime_name == "neutral" and score.grade is not Grade.A:
            rejected.append("neutral regime: A-grade only")
        # NO TRADE is the default answer (SDD section 1). `score.no_trade_reasons` already
        # carries the evidence-gate failures, the bench flag and the score floor, so the
        # entry records exactly why it is not alertable instead of just going quiet - a
        # NO-TRADE output with its reasons is a successful outcome, not a failure
        # (SDD section 17).
        rejected.extend(score.no_trade_reasons)
        setup_cfg = settings.setups.setups.get(sig.setup.value)
        if setup_cfg is not None and market.name in setup_cfg.retired_markets:
            rejected.append(f"{RETIRED_REASON_PREFIX} {market.name} (shadow-tracked only)")
        if (
            allowed is None
            and setup_cfg is not None
            and market.name in setup_cfg.research_only_markets
        ):
            rejected.append(
                f"{RESEARCH_ONLY_REASON_PREFIX} {market.name} "
                "(awaiting accuracy qualification; shadow-tracked only)"
            )
        if allowed is not None:
            score.notes.append(
                f"{allowed.status.upper()} ({allowed.size_factor:g}x size): {allowed.reason}"
                if allowed.status == "provisional"
                else f"TRADEABLE: {allowed.reason}"
            )
        entries.append(
            WatchlistEntry(
                signal=sig,
                score=score.total,
                grade=score.grade,
                score_components=score.components,
                score_notes=score.notes,
                alertable=score.alertable and not rejected,
                qty=size.qty,
                risk_amount=size.risk_amount,
                risk_pct=size.risk_pct,
                position_value=size.position_value,
                size_caps=size.caps,
                costs_round_trip=_round_trip_cost(sig, size.qty, market),
                net_rr_t1=flt.net_rr_t1,
                net_rr_t2=flt.net_rr_t2,
                results_in_sessions=snapshot.results_in_sessions.get(sig.scrip_code),
                heat_before_pct=heat_before,
                heat_after_pct=heat_before + size.risk_pct,
                atr_pct=atr_pct,
                avg_turnover=turnover,
                rejected_for=rejected,
                sector=md.sector_of.get(sig.scrip_code),
                sector_percentile=(sector_percentile or {}).get(sig.scrip_code),
                source_bar={
                    str(name): float(value)
                    for name, value in last.items()
                    if isinstance(value, Real) and value == value
                },
            )
        )
    entries.sort(key=lambda e: (-e.score, e.signal.scrip_code))
    entries = cap_momentum_class(entries, float(cfg.risk.max_risk_per_trade_pct))
    schedule = getattr(market.costs, "schedule", None)
    execution_assumptions = {
        "cost_model": type(market.costs).__name__,
        "slippage_pct": str(market.costs.slippage_pct),
        "fee_tax_schedule": (
            schedule.model_dump(mode="json") if schedule is not None else None
        ),
    }
    return Watchlist(
        on=on,
        generated_at=datetime.now(IST),
        regime=regime,
        capital=capital,
        entries=entries,
        open_positions=[p.__dict__ for p in open_positions],
        execution_assumptions=execution_assumptions,
    )


def run_evening_scan(
    store: CandleStore,
    settings: Settings,
    on: date,
    *,
    benchmark_code: str,
    codes: Sequence[str] | None = None,
    setups: Sequence[SetupKind] | None = None,
    vix_code: str | None = None,
    market: Market | None = None,
    **kw: Any,
) -> Watchlist:
    """`market` (default NSE) is threaded through both scan_config and build_watchlist so
    cfg.costs/universe_rules always agree with the market build_watchlist actually prices
    against - never pass a different market via **kw."""
    market = market or nse_market(settings)
    cfg = scan_config(settings, on, setups, market=market)
    cfg.vix_code = vix_code
    universe = (
        list(codes)
        if codes
        else [c for c in store.codes(Interval.D1) if c not in (benchmark_code, vix_code)]
    )
    md = prepare_market(store, universe, benchmark_code, cfg)
    return build_watchlist(md, cfg, settings, on, market=market, **kw)


def save_watchlist(wl: Watchlist, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{wl.on.isoformat()}.json"
    path.write_text(json.dumps(wl.model_dump(mode="json"), indent=2), encoding="utf-8")
    return path


def load_watchlist(path: Path) -> Watchlist:
    return Watchlist.model_validate_json(path.read_text(encoding="utf-8"))
