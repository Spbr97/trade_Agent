from __future__ import annotations

from pathlib import Path

from tradedesk.broker.indstocks.models import Instrument
from tradedesk.data import moved_scrips as ms


def _row(sid: str, symbol: str, series: str, exch: str = "NSE") -> Instrument:
    return Instrument(exch=exch, segment="E", security_id=sid, instrument_name="EQUITY",
                      trading_symbol=symbol, symbol_name=symbol, series=series)  # fmt: skip


def test_only_a_stock_found_once_in_trade_for_trade_has_moved() -> None:
    stored = {"NSE_2859": "RAYMOND", "NSE_1": "STAYS", "NSE_2": "GONE", "NSE_3": "REISSUED",
              "NSE_4": "TWICE", "NSE_5": "BROKE"}  # fmt: skip
    master = [
        _row("6005", "RAYMOND", "BE"), _row("500330", "RAYMOND", "A", exch="BSE"),
        _row("1", "STAYS", "EQ"), _row("11", "STAYS", "BE"),
        _row("33", "REISSUED", "EQ"), _row("34", "REISSUED", "BE"),
        _row("44", "TWICE", "BE"), _row("45", "TWICE", "BZ"),
        _row("55", "BROKE", "BZ"), _row("22", "GONE", "SM"),
    ]  # fmt: skip
    assert ms.find(stored, master) == {"NSE_2859": "NSE_6005", "NSE_5": "NSE_55"}
    # back in EQ under its own id: no longer moved
    assert ms.find({"NSE_2859": "RAYMOND"}, [_row("2859", "RAYMOND", "EQ")]) == {}


def test_the_map_round_trips_and_a_missing_or_broken_file_is_empty(tmp_path: Path) -> None:
    path = ms.path_for(tmp_path / "tradedesk.duckdb")
    assert path == tmp_path / "moved_scrips.json" and ms.read(path) == {}
    ms.write(path, {"NSE_2859": "NSE_6005"})
    assert ms.read(path) == {"NSE_2859": "NSE_6005"}
    path.write_text("{", encoding="utf-8")
    assert ms.read(path) == {}
