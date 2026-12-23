"""Re-grade the calls the tracker marked "chased" because it read the wrong ATR field.

Until 2026-12-23 `outcome_resolver.resolve_versioned_call` read `atr` from the scan's feature
row, which names it `atr14`, so the chase line sat at the trigger itself and every open above
the trigger was graded chased (no result) instead of a trade. This replays those calls with
the fixed resolver against the stored daily bars and writes the answers BESIDE the original
records - data/reports/<market>_signal_regraded.jsonl and <market>_signal_regraded.json - and
never edits data/reports/<market>_signal_tracking.jsonl.

Run once per market when no job holds that market's store:
    python scripts/regrade_chased.py --market nse
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tradedesk.broker.indstocks.models import IST, Interval  # noqa: E402
from tradedesk.data.candle_store import CandleStore  # noqa: E402
from tradedesk.evidence import ContractKind  # noqa: E402
from tradedesk.outcome_resolver import resolve_versioned_call  # noqa: E402
from tradedesk.signal_tracker import load_log  # noqa: E402

DBS = {"nse": "data/tradedesk.duckdb", "bse": "data/bse.duckdb"}


def regrade(market: str, root: Path = ROOT) -> dict[str, Any]:
    log = root / "data" / "reports" / f"{market}_signal_tracking.jsonl"
    rows = load_log(log)
    chased = [
        r for r in rows.values()
        if r.outcome == "chased" and r.contract_kind != ContractKind.LEGACY.value
    ]  # fmt: skip
    out: list[dict[str, Any]] = []
    with CandleStore(root / DBS[market]) as store:
        for row in chased:
            fresh = copy.deepcopy(row)
            fresh.outcome = None
            result = resolve_versioned_call(
                fresh, store.load(row.scrip_code, Interval.D1, adjusted=False)
            )
            out.append({
                "signal_id": row.signal_id, "symbol": row.symbol, "setup": row.setup,
                "armed_on": row.armed_on, "contract_version": row.contract_version,
                "evidence_class": row.evidence_class, "old_outcome": row.outcome,
                "outcome": None if result is None else result.outcome,
                "outcome_state": None if result is None else result.outcome_state,
                "entry_on": None if result is None else result.entry_on,
                "net_r": None if result is None else result.net_r,
            })  # fmt: skip
    by_setup: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in out:
        by_setup[r["setup"]].append(r)

    def _sum(group: list[dict[str, Any]]) -> dict[str, Any]:
        counts: dict[str, int] = defaultdict(int)
        for r in group:
            counts[str(r["outcome"])] += 1
        traded = [r["net_r"] for r in group if r["net_r"] is not None]
        return {
            "calls": len(group), "outcomes": dict(counts), "traded": len(traded),
            "mean_net_r": round(mean(traded), 4) if traded else None,
            "won": sum(1 for x in traded if x > 0),
        }  # fmt: skip

    summary = {
        "market": market, "at": datetime.now(IST).isoformat(), "source": str(log.name),
        "graded_rows": len(rows), "chased_rows": len(chased), "all": _sum(out),
        "by_setup": {k: _sum(v) for k, v in sorted(by_setup.items())},
    }  # fmt: skip
    reports = root / "data" / "reports"
    with (reports / f"{market}_signal_regraded.jsonl").open("w", encoding="utf-8") as fh:
        for r in out:
            fh.write(json.dumps(r) + "\n")
    (reports / f"{market}_signal_regraded.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=sorted(DBS), required=True)
    ap.add_argument("--root", type=Path, default=ROOT, help="repo whose data/ to read")
    args = ap.parse_args()
    if not (args.root / "data" / "reports" / f"{args.market}_signal_tracking.jsonl").exists():
        raise SystemExit(f"no tracker log under {args.root}")
    summary = regrade(args.market, args.root)
    print(json.dumps({k: summary[k] for k in ("chased_rows", "all")}, indent=2))


if __name__ == "__main__":
    main()
