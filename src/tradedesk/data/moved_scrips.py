"""NSE stocks whose broker id changed because NSE moved them out of the EQ series.

NSE gives a share a new security id when it moves to trade-for-trade settlement (series BE, or
BZ): Raymond went from 2859 to 6005 on 2026-12-11. INDstocks then drops the old id (an empty
answer, no error) and serves the whole history under the new one, so a stock went dark in the
store just as it came under surveillance, and any record still open on it could not be followed.

`data sync-instruments` writes {stored EQ code: code the broker serves now} next to the store.
The broker client asks for the new id and everything stored keeps the old code, so a position
stays one series. The map is rebuilt on every sync: a stock back in EQ leaves it and its bars
continue under its own id. Moved stocks are followed, never called: the evening scan and
earnings drift issue nothing new on them (shares cannot be sold the same day in BE/BZ)."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path

from tradedesk.broker.indstocks.models import Instrument

NAME = "moved_scrips.json"
TRADE_FOR_TRADE = ("BE", "BZ")


def path_for(db: Path) -> Path:
    return Path(db).with_name(NAME)


def find(stored: Mapping[str, str], master: Iterable[Instrument]) -> dict[str, str]:
    """`stored` is {scrip code: trading symbol} of the store's NSE EQ stocks. A stock moved when
    the master no longer lists its code as EQ and lists its symbol exactly once as BE/BZ, with
    no EQ row for that symbol (which would be the same company under yet another id)."""

    live: set[str] = set()
    listed: set[str] = set()
    restricted: dict[str, list[str]] = defaultdict(list)
    for i in master:
        if i.exch.upper() != "NSE" or i.instrument_name.upper() != "EQUITY":
            continue
        if i.is_cash_equity:
            live.add(i.scrip_code)
            listed.add(i.trading_symbol)
        elif i.series.upper() in TRADE_FOR_TRADE:
            restricted[i.trading_symbol].append(i.scrip_code)
    return {
        code: restricted[symbol][0]
        for code, symbol in sorted(stored.items())
        if code not in live and symbol not in listed and len(restricted.get(symbol, ())) == 1
    }


def read(path: Path) -> dict[str, str]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def write(path: Path, moved: Mapping[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(moved), indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
