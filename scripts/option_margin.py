"""Margin one lot of a Nifty option position needs, from NSE Clearing's published risk file.

Every broker's margin starts from this file, about 10 MB a day at
https://nsearchives.nseindia.com/archives/nsccl/span/nsccl.YYYYMMDD.s.zip (the evening file is the
one in force the next morning). It gives, for each option, the loss on one unit held under 16
shocks to the Nifty and its volatility. A position's margin is
    its worst total loss over the 16 shocks,
  + the premium it was paid, which stays blocked until it is closed,
  + 2% of the Nifty's value on every sold option, 4% on the day that option expires.
The file's minimum charge on sold options is zero, so it is not added. Checked on 2026-12-25 against
the owner's broker for the 23 Nov 2026 expiry: a sold at-the-money call Rs 1.83-1.89 lakh (broker
Rs 1.84 lakh), a sold put Rs 1.76-1.82 lakh (broker Rs 1.72 lakh). A broker may ask for more.

    python scripts/option_margin.py nsccl.20261223.s.zip --expiry 2026-12-29 --strike 25450
    ... --expiry-day when the position is held on the day it expires
"""

from __future__ import annotations

import argparse
import re
import zipfile
from collections.abc import Sequence
from pathlib import Path

LOT = 65
SHOCKS = 16
SOLD_PCT, SOLD_PCT_EXPIRY = 0.02, 0.04
Leg = tuple[str, float, int]  # "C" or "P", strike, lots (sold is negative)
Options = dict[tuple[str, float], tuple[float, list[float]]]  # price, loss under each shock


def _value(tag: str, text: str) -> float:
    found = re.search(rf"<{tag}>\s*(-?[\d.]+)\s*</{tag}>", text)
    if found is None:
        raise ValueError(f"no <{tag}> in the risk file")
    return float(found.group(1))


def read_risk_file(path: Path, expiry: str) -> tuple[float, Options]:
    """The Nifty's level and every Nifty option of one expiry (YYYY-MM-DD)."""

    with zipfile.ZipFile(path) as archive:
        raw = archive.read(archive.infolist()[0]).decode("latin-1")
    code = r"\s*<pfId>\d+</pfId>\s*<pfCode>NIFTY</pfCode>"
    index = re.search(rf"<phyPf>{code}.*?</phyPf>", raw, re.S)
    family = re.search(rf"<oopPf>{code}.*?</oopPf>", raw, re.S)
    if index is None or family is None:
        raise ValueError(f"no Nifty options in {path}")
    options: Options = {}
    for series in family.group(0).split("<series>")[1:]:
        if f"<pe>{expiry.replace('-', '')}</pe>" not in series[:200]:
            continue
        for text in series.split("<opt>")[1:]:
            kind = re.search(r"<o>\s*([CP])\s*</o>", text)
            losses = [float(x) for x in re.findall(r"<a>\s*(-?[\d.]+)\s*</a>", text)]
            if kind and len(losses) >= SHOCKS:
                key = (kind.group(1), _value("k", text))
                options[key] = (_value("p", text), losses[:SHOCKS])
    if not options:
        raise ValueError(f"no Nifty options expiring {expiry} in {path}")
    return _value("p", index.group(0)), options


def margin(spot: float, options: Options, legs: Sequence[Leg], *, expiry_day: bool) -> float:
    """Rupees one position needs, before any charge of the broker's own."""

    book = [(options[kind, strike], lots * LOT) for kind, strike, lots in legs]
    worst = max(sum(qty * losses[i] for (_, losses), qty in book) for i in range(SHOCKS))
    premium = -sum(qty * price for (price, _), qty in book)
    sold = sum(-qty for _, qty in book if qty < 0)
    pct = SOLD_PCT_EXPIRY if expiry_day else SOLD_PCT
    return max(worst, 0.0) + premium + sold * spot * pct


def straddle(strike: float, wing: float | None = None) -> list[Leg]:
    legs: list[Leg] = [("C", strike, -1), ("P", strike, -1)]
    return legs if wing is None else [*legs, ("C", strike + wing, 1), ("P", strike - wing, 1)]


def main() -> None:
    parser = argparse.ArgumentParser(description="Margin of one lot of a sold Nifty straddle")
    parser.add_argument("file", type=Path)
    parser.add_argument("--expiry", required=True)
    parser.add_argument("--strike", type=float, required=True)
    parser.add_argument("--wing", type=float, default=300.0)
    parser.add_argument("--expiry-day", action="store_true")
    args = parser.parse_args()
    spot, options = read_risk_file(args.file, args.expiry)
    for name, legs in (
        ("plain", straddle(args.strike)),
        ("protected", straddle(args.strike, args.wing)),
    ):
        need = margin(spot, options, legs, expiry_day=args.expiry_day)
        print(f"{name}: Rs {need:,.0f} (Nifty {spot:,.0f})")


if __name__ == "__main__":
    main()
