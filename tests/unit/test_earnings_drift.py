from __future__ import annotations

import dataclasses
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tradedesk import earnings_drift as ed
from tradedesk.broker.indstocks.models import IST


def _panels(n_sessions: int = 30, *, jump: float = 0.12, volume_x: float = 4.0) -> ed.Panels:
    """30 weekday sessions, 12 flat liquid stocks plus JUMPY, which reports on the day
    before the last session and closes `jump` higher on `volume_x` its usual volume."""

    days, d = [], date(2026, 9, 1)
    while len(days) < n_sessions:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    codes = [f"NSE_{i}" for i in range(12)] + ["NSE_J"]
    close = pd.DataFrame(500.0, index=days, columns=codes)
    volume = pd.DataFrame(1_000_000.0, index=days, columns=codes)
    close.iloc[-1, -1] = 500.0 * (1 + jump)
    volume.iloc[-1, -1] = 1_000_000.0 * volume_x
    symbols = {f"S{i}": f"NSE_{i}" for i in range(12)} | {"JUMPY": "NSE_J"}
    events = pd.DataFrame({"symbol": ["JUMPY"], "event_date": [days[-2] + timedelta(days=0)]})
    events.loc[0, "event_date"] = (
        days[-1] - timedelta(days=1) if days[-1].weekday() > 0 else days[-2]
    )
    return ed.Panels(close.copy(), close, volume, symbols, events)


def test_a_liquid_results_jump_on_volume_is_a_call() -> None:
    found = ed.candidates(_panels())
    assert [c["symbol"] for c in found] == ["JUMPY"]
    assert abs(found[0]["jump_vs_market"] - 0.12) < 0.02 and found[0]["volume_x"] >= 2


def test_a_call_made_on_a_market_down_day_is_marked_weaker() -> None:
    calm = ed.candidates(_panels())[0]
    assert calm["down_day"] is False and calm["market_day_move"] == pytest.approx(0.12 / 13)
    p = _panels()
    p.close.iloc[-1, :12] = 500.0 * 0.97  # the rest of the market falls 3% that session
    falling = ed.candidates(p)[0]
    assert falling["down_day"] is True
    assert falling["market_day_move"] == pytest.approx((12 * -0.03 + 0.12) / 13)
    assert falling["symbol"] == "JUMPY"  # still a call: the mark never withholds one


def test_calls_from_before_the_mark_are_annotated_once(tmp_path: Path) -> None:
    p = _panels()
    p.close.iloc[-1, :12] = 500.0 * 0.97
    old = {"event": "call", "call_id": "JUMPY:x", "at": "t", "symbol": "JUMPY",
           "scrip_code": "NSE_J", "reaction_close_on": p.sessions[-1].isoformat()}  # fmt: skip
    marks = ed.annotate(p, [old], datetime.now(IST))
    assert [m["event"] for m in marks] == ["annotated"] and marks[0]["down_day"] is True
    merged = ed.positions([old, *marks])["JUMPY:x"]
    assert merged["down_day"] is True and merged["symbol"] == "JUMPY"
    assert ed.annotate(p, [old, *marks], datetime.now(IST)) == []


def test_calls_from_before_the_nifty_trend_mark_get_only_that_field() -> None:
    base = _panels(n_sessions=230)
    rising = pd.Series(np.linspace(20_000, 25_000, 230), index=base.sessions)  # NIFTY above
    p = dataclasses.replace(base, nifty=rising)
    old = {"event": "call", "call_id": "JUMPY:x", "at": "t", "symbol": "JUMPY",
           "scrip_code": "NSE_J", "reaction_close_on": p.sessions[-1].isoformat(),
           "down_day": False, "market_day_move": 0.002}  # fmt: skip
    marks = ed.annotate(p, [old], datetime.now(IST))
    assert len(marks) == 1 and marks[0]["nifty_vs_200dma"] == "above"
    assert "down_day" not in marks[0]  # the call's own down-day mark is kept as recorded
    assert ed.annotate(p, [old, *marks], datetime.now(IST)) == []


def test_the_call_push_says_skip_a_down_day_call_only_in_a_falling_market() -> None:
    call = {"symbol": "CYIENT", "reference_close": 1200.0, "jump_vs_market": 0.09, "volume_x": 3.0}
    falling = {**call, "symbol": "GRWRHITECH", "down_day": True, "nifty_vs_200dma": "below"}
    rising = {**call, "symbol": "TECHM", "down_day": True, "nifty_vs_200dma": "above"}
    result = {"issued": [call, falling, rising],
              "exit_tomorrow": [], "exited": [], "verdict": {"status": "live"}}  # fmt: skip
    body = ed.messages(result)[0][1]
    assert body.count("FALLING-MARKET DOWN DAY - skip with real money") == 1
    assert "lost -1.5% a call" in body and "With real money, skip them" in body
    plain = ed.messages({**result, "issued": [call, rising]})[0][1]
    assert "DOWN DAY" not in plain  # a down day in a rising market is a normal call
    assert ed.skip_real_money(falling) and not ed.skip_real_money(rising)


def test_small_jumps_or_quiet_volume_are_not_calls() -> None:
    assert ed.candidates(_panels(jump=0.03)) == []
    assert ed.candidates(_panels(volume_x=1.2)) == []


def test_a_call_is_entered_at_the_real_open_and_closed_after_20_sessions(tmp_path: Path) -> None:
    p = _panels()
    ledger = tmp_path / "calls.jsonl"
    call = ed.candidates(p)[0]
    ed._append([{"event": "call", "call_id": "JUMPY:x", "at": "t", **call}], ledger)
    # extend the market 20 more sessions with JUMPY drifting up 4%
    extra, d = [], p.sessions[-1] + timedelta(days=1)
    while len(extra) < 20:
        if d.weekday() < 5:
            extra.append(d)
        d += timedelta(days=1)
    close = pd.concat([p.close, pd.DataFrame(500.0, index=extra, columns=p.close.columns)])
    close.loc[extra, "NSE_J"] = np.linspace(560, 582.4, 20)
    opens = close.copy()
    longer = ed.Panels(
        opens,
        close,
        pd.concat([p.volume, p.volume.iloc[-20:].set_axis(extra)]),
        p.symbols,
        p.events,
    )

    moves = ed.advance(longer, ed.read_ledger(ledger), datetime.now(IST))
    entered = next(m for m in moves if m["event"] == "entered")
    exited = next(m for m in moves if m["event"] == "exited")
    assert entered["entry_on"] == extra[0].isoformat() and entered["entry_price"] == 560.0
    assert entered["qty"] == int(10_000 // 560)
    assert exited["exit_on"] == extra[19].isoformat()  # the 20th session, entry day counted
    assert exited["excess_return"] > 0.03 and exited["net_return"] < exited["excess_return"]


def _pricey(tmp_path: Path, open_price: float) -> tuple[ed.Panels, Path]:
    """A call whose next open is `open_price`, with 20 sessions after it to exit in."""

    p = _panels()
    ledger = tmp_path / "calls.jsonl"
    ed._append([{"event": "call", "call_id": "JUMPY:x", "at": "t", **ed.candidates(p)[0]}], ledger)
    extra, d = [], p.sessions[-1] + timedelta(days=1)
    while len(extra) < 20:
        if d.weekday() < 5:
            extra.append(d)
        d += timedelta(days=1)
    close = pd.concat([p.close, pd.DataFrame(500.0, index=extra, columns=p.close.columns)])
    close.loc[extra, "NSE_J"] = open_price * 1.03
    opens = close.copy()
    opens.loc[extra[0], "NSE_J"] = open_price
    vol = pd.concat([p.volume, p.volume.iloc[-20:].set_axis(extra)])
    return ed.Panels(opens, close, vol, p.symbols, p.events), ledger


def test_a_call_one_share_of_which_costs_more_than_the_call_is_never_entered(
    tmp_path: Path,
) -> None:
    longer, ledger = _pricey(tmp_path, 12_342.0)  # DIXON on 2026-11-03
    moves = ed.advance(longer, ed.read_ledger(ledger), datetime.now(IST))
    assert [m["event"] for m in moves] == ["unfillable"]
    ed._append(moves, ledger)
    # Nothing more happens to it, and it never reaches the record as a -6,155% exit.
    assert ed.advance(longer, ed.read_ledger(ledger), datetime.now(IST)) == []
    card = ed.scorecard(ed.read_ledger(ledger), {"NSE_J": 12_700.0}, as_of=None)
    assert card["unfillable"] == 1 and card["open"] == 0 and card["closed"] == 0


def test_a_call_entered_with_no_shares_before_the_fix_is_closed_as_unfillable(
    tmp_path: Path,
) -> None:
    longer, ledger = _pricey(tmp_path, 12_342.0)
    entry_on = longer.sessions[-20].isoformat()
    ed._append([{"event": "entered", "call_id": "JUMPY:x", "at": "t", "entry_on": entry_on,
                 "entry_price": 12_342.0, "qty": 0}], ledger)  # fmt: skip
    moves = ed.advance(longer, ed.read_ledger(ledger), datetime.now(IST))
    assert [m["event"] for m in moves] == ["unfillable"]  # not "exited" at -6,155%
    assert moves[0]["entry_on"] == entry_on


def test_new_calls_stop_when_live_results_trail_the_market() -> None:
    losing = [
        {"event": "call", "call_id": f"X{i}:d", "at": "t", "symbol": f"X{i}", "scrip_code": f"C{i}"}
        for i in range(25)
    ] + [
        {"event": "exited", "call_id": f"X{i}:d", "at": "t", "exit_on": f"2026-10-{1 + i % 28:02d}",
         "net_return": -0.04 - 0.001 * i, "excess_return": -0.03 - 0.001 * i, "net_inr": -400.0}
        for i in range(25)
    ]  # fmt: skip
    assert ed.verdict(losing)["status"] == "stopped"
    assert ed.verdict(losing[:30])["status"] == "live"  # too few closed calls to judge


def test_messages_name_the_stock_amount_and_exit_rule() -> None:
    result = {
        "issued": [{"symbol": "TECHM", "reference_close": 1790.0, "jump_vs_market": 0.144, "volume_x": 8.1}],  # noqa: E501
        "exit_tomorrow": ["WIPRO"], "exited": [], "verdict": {"status": "live"}, "last_session": "x",  # noqa: E501
    }  # fmt: skip
    msgs = dict(ed.messages(result))
    body = msgs["EARNINGS DRIFT: 1 call(s) for the next open"]
    assert "TECHM BUY at next open" in body and "~5 sh for Rs 10,000" in body and "+14.4%" in body
    assert msgs["EARNINGS DRIFT: exit tomorrow at the close"] == "WIPRO"


def test_each_call_says_whether_the_market_is_above_its_200_day_average() -> None:
    from datetime import date as _date
    from datetime import timedelta as _td

    import pandas as _pd

    from tradedesk import earnings_drift as ed

    days = [_date(2026, 1, 1) + _td(days=i) for i in range(250)]
    rising = _pd.Series([100.0 + i for i in range(250)], index=days)
    p = ed.Panels(_pd.DataFrame(), _pd.DataFrame(), _pd.DataFrame(), {}, _pd.DataFrame(), rising)
    assert ed.market_state(p, days[-1]) == "above"
    assert ed.market_state(p, days[100]) is None  # fewer than 200 sessions
    falling = ed.Panels(p.open, p.close, p.volume, {}, p.events,
                        _pd.Series([400.0 - i for i in range(250)], index=days))  # fmt: skip
    assert ed.market_state(falling, days[-1]) == "below"
    line = ed._state_line([{"nifty_vs_200dma": "below"}])
    assert "below its 200-day average" in line and "+0.4% after costs" in line
    assert ed._state_line([{}]) == ""
    assert ed.HISTORY["mean_excess"] < 0.01  # the corrected, after-cost figure


def _with_highs(gap_open: float | None) -> tuple[ed.Panels, list[date]]:
    p = _panels()
    extra, d = [], p.sessions[-1] + timedelta(days=1)
    while len(extra) < 20:
        if d.weekday() < 5:
            extra.append(d)
        d += timedelta(days=1)
    close = pd.concat([p.close, pd.DataFrame(500.0, index=extra, columns=p.close.columns)])
    close.loc[extra, "NSE_J"] = 560.0
    opens, high = close.copy(), close.copy()
    high.loc[extra[5], "NSE_J"] = 620.0  # the +10% target (616) is reached on day 6
    if gap_open is not None:
        opens.loc[extra[5], "NSE_J"] = gap_open
    volume = pd.concat([p.volume, p.volume.iloc[-20:].set_axis(extra)])
    return ed.Panels(opens, close, volume, p.symbols, p.events, None, high), extra


def test_a_call_is_sold_when_it_first_reaches_the_10_percent_target(tmp_path: Path) -> None:
    for gap_open, expected in ((None, 616.0), (630.0, 630.0)):
        p, extra = _with_highs(gap_open)
        ledger = tmp_path / f"calls{gap_open}.jsonl"
        ed._append([{"event": "call", "call_id": "JUMPY:x", "at": "t", **ed.candidates(
            ed.Panels(p.open.iloc[:30], p.close.iloc[:30], p.volume.iloc[:30], p.symbols, p.events)
        )[0]}], ledger)  # fmt: skip
        exited = next(m for m in ed.advance(p, ed.read_ledger(ledger), datetime.now(IST))
                      if m["event"] == "exited")  # fmt: skip
        assert exited["exit_on"] == extra[5].isoformat() and exited["exit_reason"] == "+10% target"
        assert exited["exit_price"] == pytest.approx(expected)  # a gap fills at the open


def test_the_call_message_says_where_to_sell() -> None:
    result = {"issued": [{"symbol": "TECHM", "reference_close": 1790.0, "jump_vs_market": 0.144,
                          "volume_x": 8.1}], "exit_tomorrow": [], "exited": [],
              "verdict": {"status": "live"}}  # fmt: skip
    body = ed.messages(result)[0][1]
    assert "sell at +10% (~Rs 1,969.00) or the close of the 20th session" in body
    assert "place a sell order (GTT) at 1.10x your buy price" in body


def _closed(i: int, net: float) -> list[dict]:
    cid = f"S{i}:d"
    return [
        {"event": "call", "call_id": cid, "at": "t", "symbol": f"S{i}", "scrip_code": f"C{i}"},
        {"event": "entered", "call_id": cid, "at": "t", "entry_price": 100.0, "qty": 100},
        {"event": "exited", "call_id": cid, "at": "t", "exit_on": f"2026-11-{1 + i % 28:02d}",
         "exit_price": 100 * (1 + net), "net_return": net, "excess_return": net,
         "net_inr": 10_000 * net},
    ]  # fmt: skip


def test_the_scorecard_compares_the_paper_record_with_what_is_normal() -> None:
    techm = {"call_id": "TECHM:d", "at": "t", "symbol": "TECHM", "scrip_code": "NSE_T"}
    wipro = {"call_id": "WIPRO:d", "at": "t", "symbol": "WIPRO", "scrip_code": "NSE_W"}
    open_call = [
        {"event": "call", **techm},
        {"event": "entered", "call_id": "TECHM:d", "at": "t", "entry_price": 1790.0, "qty": 5},
        {"event": "call", **wipro},
    ]
    early = ed.scorecard(open_call + _closed(1, -0.05), {"NSE_T": 1850.0}, as_of="x")
    assert early["calls"] == 3 and early["waiting_entry"] == 1 and early["open"] == 1
    assert early["open_mean_net"] == pytest.approx(1850 / 1790 - 1 - 0.00564)
    assert early["status"] == "too early to judge"  # one losing call says nothing

    # realistic swings: half the calls +10%, half -8% (average +1%, about history's spread)
    normal = [row for i in range(30) for row in _closed(i, 0.10 if i % 2 else -0.08)]
    card = ed.scorecard(normal, {}, as_of="x")
    low, high = card["normal_range_80"]
    assert low < card["closed_mean_net"] < high and card["status"] == "in line with history"
    assert card["closed_calls_for_proof"] > 50 and not card["proven"]

    bad = [row for i in range(30) for row in _closed(i, -0.05)]
    assert ed.scorecard(bad, {}, as_of="x")["status"] == "worse than history - watch closely"

    title, body = ed.scorecard_message(card)
    assert title == "Earnings-drift paper record (as if Rs 10,000 each)"
    assert "Closed: 15 of 30 won" in body and "Normal for 30 closed calls" in body
    assert "losing runs are normal" in body and "market down day" not in body  # none marked
    assert ed.scorecard_message({}) is None


def test_the_paper_record_reports_down_day_calls_apart() -> None:
    rows = [
        {"event": "call", "call_id": "A:d", "at": "t", "symbol": "A", "scrip_code": "NSE_A",
         "down_day": True},
        {"event": "entered", "call_id": "A:d", "at": "t", "entry_price": 100.0, "qty": 100},
        *_closed(1, 0.04),
    ]  # fmt: skip
    rows[2] = {**rows[2], "down_day": False}
    card = ed.scorecard(rows, {"NSE_A": 95.0}, as_of="x")
    split = card["by_market_day"]
    assert split["down_day"]["open"] == 1 and split["down_day"]["closed"] == 0
    assert split["other_days"] == {"open": 0, "open_mean_net": None, "closed": 1,
                                   "closed_mean_net": 0.04}  # fmt: skip
    body = ed.scorecard_message(card)[1]
    assert "Made on a market down day: 1 open -5.6%; other days: 1 closed +4.0%" in body
    assert "200-day average" not in body  # no call carries the trend mark here


def test_the_paper_record_reports_calls_above_and_below_nifty_200dma_apart() -> None:
    rows = [
        {"event": "call", "call_id": "A:d", "at": "t", "symbol": "A", "scrip_code": "NSE_A",
         "nifty_vs_200dma": "below"},
        {"event": "entered", "call_id": "A:d", "at": "t", "entry_price": 100.0, "qty": 100},
        *_closed(1, 0.04),
    ]  # fmt: skip
    rows[2] = {**rows[2], "nifty_vs_200dma": "above"}
    card = ed.scorecard(rows, {"NSE_A": 95.0}, as_of="x")
    trend = card["by_nifty_trend"]
    assert trend["below_200dma"]["open"] == 1 and trend["above_200dma"]["closed"] == 1
    body = ed.scorecard_message(card)[1]
    assert "NIFTY above its 200-day average: 1 closed +4.0%; below: 1 open -5.6%" in body
    assert "skip with real money" not in body  # no call is a falling-market down day


def test_the_paper_record_reports_the_skip_with_real_money_calls_apart() -> None:
    rows = [
        {"event": "call", "call_id": "A:d", "at": "t", "symbol": "A", "scrip_code": "NSE_A",
         "down_day": True, "nifty_vs_200dma": "below"},
        {"event": "entered", "call_id": "A:d", "at": "t", "entry_price": 100.0, "qty": 100},
        *_closed(1, 0.04),
    ]  # fmt: skip
    rows[2] = {**rows[2], "down_day": True, "nifty_vs_200dma": "above"}  # a rising-market down day
    card = ed.scorecard(rows, {"NSE_A": 95.0}, as_of="x")
    money = card["by_real_money"]
    assert money["skip"]["open"] == 1 and money["skip"]["closed"] == 0
    assert money["take"] == {"open": 0, "open_mean_net": None, "closed": 1,
                             "closed_mean_net": 0.04}  # fmt: skip
    body = ed.scorecard_message(card)[1]
    assert "Marked skip with real money: 1 open -5.6%; calls to take: 1 closed +4.0%" in body


def test_a_trade_for_trade_stock_gets_no_new_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tradedesk.data import moved_scrips

    monkeypatch.setattr(ed, "load", lambda db, now=None: _panels())
    monkeypatch.setattr(ed, "SCORECARD", tmp_path / "card.json")
    db = tmp_path / "tradedesk.duckdb"
    moved_scrips.write(moved_scrips.path_for(db), {"NSE_J": "NSE_99"})
    assert ed.run(db=db, ledger_path=tmp_path / "a.jsonl")["issued"] == []
    moved_scrips.write(moved_scrips.path_for(db), {})
    issued = ed.run(db=db, ledger_path=tmp_path / "b.jsonl")["issued"]
    assert [c["symbol"] for c in issued] == ["JUMPY"]


def test_a_reaction_the_job_never_judged_is_recorded_as_missed_never_entered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JUMPY reacted on the second-to-last session (say a Sunday special session the job
    skipped); tonight's run records it as missed and issues no call for it."""

    p = _panels(31)
    close, volume = p.close.copy(), p.volume.copy()
    close.iloc[-1, -1] = close.iloc[-2, -1]  # yesterday's reaction holds; today is flat
    close.iloc[-2, -1], volume.iloc[-2, -1], volume.iloc[-1, -1] = 560.0, 4e6, 1e6
    events = pd.DataFrame({"symbol": ["JUMPY"], "event_date": [p.close.index[-3]]})
    late = ed.Panels(close.copy(), close, volume, p.symbols, events)
    monkeypatch.setattr(ed, "load", lambda db, now=None: late)
    card = tmp_path / "card.json"
    card.write_text(json.dumps({"as_of": p.close.index[-3].isoformat()}), encoding="utf-8")
    monkeypatch.setattr(ed, "SCORECARD", card)
    ledger = tmp_path / "ledger.jsonl"
    result = ed.run(db=tmp_path / "x.duckdb", ledger_path=ledger)
    assert result["issued"] == []
    [m] = result["missed"]
    assert m["symbol"] == "JUMPY" and m["reason"] == "the job did not run on that session"
    assert m["reaction_close_on"] == p.close.index[-2].isoformat()
    assert ed.positions(ed.read_ledger(ledger)) == {}  # recorded, never a call
    assert ed.run(db=tmp_path / "x.duckdb", ledger_path=ledger)["missed"] == []  # once only
    title, body = next(m for m in ed.messages(result) if "MISSED" in m[0])
    assert "JUMPY" in body and "not entered" in body


def test_a_call_already_issued_is_not_missed() -> None:
    p = _panels(31)
    close = p.close.copy()
    close.iloc[-2, -1], close.iloc[-1, -1] = 560.0, 560.0
    volume = p.volume.copy()
    volume.iloc[-2, -1], volume.iloc[-1, -1] = 4e6, 1e6
    late = ed.Panels(close.copy(), close, volume, p.symbols,
                     pd.DataFrame({"symbol": ["JUMPY"], "event_date": [p.close.index[-3]]}))
    [c] = ed.candidates(late, on=late.sessions[:-1])
    issued = [{"event": "call", "call_id": f"JUMPY:{c['results_date']}", "at": "t", **c}]
    now = datetime(2026, 12, 23, 18, tzinfo=IST)
    assert ed.find_missed(late, issued, now) == []
    assert len(ed.find_missed(late, [], now)) == 1


def test_the_live_record_is_judged_after_charges() -> None:
    # 0.4% ahead of the market before charges is 0.16% behind it after the 0.56% round trip
    rows = [{"event": "call", "call_id": f"X{i}:d", "at": "t", "symbol": f"X{i}",
             "scrip_code": f"C{i}"} for i in range(30)] + [
        {"event": "exited", "call_id": f"X{i}:d", "at": "t", "exit_on": f"2026-10-{1 + i % 28:02d}",
         "net_return": 0.0244 + 0.0001 * i, "market_return": 0.026,
         "excess_return": 0.004 + 0.0001 * i, "net_inr": 244.0} for i in range(30)]  # fmt: skip
    assert ed.verdict(rows)["mean_excess"] < 0
    assert ed.calls_for_proof() > 1000


def _filing(root: Path, symbol: str, filed_at: str, text: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    row = {"symbol": symbol, "filed_at": f"{filed_at}+05:30", "category": "results",
           "desc": "Outcome of Board Meeting", "text": text,
           "seq_id": f"{symbol}{filed_at}"}  # fmt: skip
    with (root / f"{filed_at[:10]}.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row) + "\n")


RESULTS_TEXT = "X Limited has submitted to the Exchange, the financial results for the period ended"


def test_a_results_filing_dates_the_results_as_the_calendar_would(tmp_path: Path) -> None:
    _filing(tmp_path, "EVENING", "2026-11-05T16:50:00", RESULTS_TEXT)
    _filing(tmp_path, "MIDNIGHT", "2026-11-06T00:40:00", RESULTS_TEXT)  # Thursday's board meeting
    _filing(tmp_path, "NOTICE", "2026-11-05T17:00:00", "to consider financial results")
    got = ed.filed_results(date(2026, 11, 1), datetime(2026, 11, 6, 16, tzinfo=IST), tmp_path)
    day = date(2026, 11, 5)
    assert list(got.itertuples(index=False, name=None)) == [("EVENING", day), ("MIDNIGHT", day)]


def test_the_calendars_date_wins_and_a_corrected_copy_is_not_new_results() -> None:
    def frame(*rows: tuple[str, date]) -> pd.DataFrame:
        return pd.DataFrame(list(rows), columns=["symbol", "event_date"])

    calendar = frame(("HAS", date(2026, 11, 4)))
    filed = frame(("HAS", date(2026, 11, 5)), ("LATE", date(2026, 11, 5)),
                  ("LATE", date(2026, 11, 20)))  # fmt: skip
    got = [(s, pd.Timestamp(d).date()) for s, d in ed.with_filed(calendar, filed).to_numpy()]
    assert got == [("HAS", date(2026, 11, 4)), ("LATE", date(2026, 11, 5))]


def test_a_results_date_the_calendar_lacks_still_makes_the_call() -> None:
    p = _panels()
    filed = pd.DataFrame({"symbol": ["JUMPY"], "event_date": [p.sessions[-2]]})
    without = dataclasses.replace(p, events=p.events.iloc[:0])
    assert ed.candidates(without) == []
    found = ed.candidates(dataclasses.replace(p, events=ed.with_filed(without.events, filed)))
    assert [c["symbol"] for c in found] == ["JUMPY"]


def test_a_missed_call_is_followed_apart_from_the_live_record(tmp_path: Path) -> None:
    p = _panels()
    call = ed.candidates(p)[0]
    missed = {"event": "missed", "call_id": "JUMPY:x", "at": "t", **call}
    days, d = [], p.sessions[-1]
    while len(days) < 20:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    more = pd.DataFrame(500.0, index=days, columns=p.close.columns)
    more["NSE_J"] = 560.0
    more.iloc[-1, -1] = 504.0  # sold at the 20th close, 10% under its entry
    close = pd.concat([p.close, more])
    volume = pd.concat([p.volume, pd.DataFrame(1e6, index=days, columns=p.volume.columns)])
    longer = ed.Panels(close.copy(), close, volume, p.symbols, p.events)
    now = datetime.now(IST)
    short = close.iloc[:-1]
    waiting = ed.Panels(short.copy(), short, volume.iloc[:-1], p.symbols, p.events)
    assert ed.follow_missed(waiting, [missed], now) == []  # not closed yet
    [result] = ed.follow_missed(longer, [missed], now)
    assert result["event"] == "missed_result"
    assert result["net_return"] == pytest.approx(-0.105, abs=0.002)  # -10% and the charges
    ledger = [missed, result]
    assert ed.follow_missed(longer, ledger, now) == []  # once
    assert ed.positions(ledger) == {} and ed.verdict(ledger)["closed"] == 0  # never the live record
    won = [{"event": "call", "call_id": "W:x", "at": "t", "symbol": "W", "scrip_code": "NSE_1"},
           {"event": "exited", "call_id": "W:x", "at": "t", "exit_on": "2026-10-01",
            "exit_price": 110.0, "net_return": 0.0944, "market_return": 0.01,
            "excess_return": 0.09, "net_inr": 944.0}]  # fmt: skip
    card = ed.scorecard([*won, *ledger], {}, as_of=None)
    assert card["closed"] == 1 and card["closed_mean_net"] == pytest.approx(0.0944)
    both = card["with_missed"]
    assert both["missed"] == 1 and both["closed"] == 2
    assert both["mean_net"] == pytest.approx((0.0944 + result["net_return"]) / 2)
    _, body = ed.scorecard_message(card) or ("", "")
    assert "With the 1 the agent missed: 2 closed" in body
    assert ed.scorecard(won, {}, as_of=None)["with_missed"] is None
