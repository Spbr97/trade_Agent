"""scripts/option_margin.py on a tiny risk file with numbers that can be checked by hand."""

from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("option_margin", ROOT / "scripts/option_margin.py")
assert _spec and _spec.loader
om = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(om)


def _option(kind: str, strike: int, price: float, up: float, down: float) -> str:
    """Loss on one unit held: the first shock is a big rise, the second a big fall."""

    losses = "".join(f"<a>{x:.2f}</a>" for x in [up, down] + [0.0] * 14)
    return (
        f"<opt> <o>{kind}</o> <k>{strike}.00</k> <p>{price}</p> <d>0.5</d> "
        f"<ra><r>1</r>{losses}<d>0.5</d></ra> </opt>"
    )


def _file(tmp_path: Path) -> Path:
    other = "<oopPf> <pfId>7</pfId> <pfCode>BANKNIFTY</pfCode> <series><pe>20261229</pe></series></oopPf>"  # noqa: E501
    nifty = (
        "<oopPf> <pfId>510</pfId> <pfCode>NIFTY</pfCode> "
        "<series> <pe>20261229</pe> "
        + _option("C", 25000, 100.0, -2000.0, 100.0)
        + _option("P", 25000, 100.0, 100.0, -2000.0)
        + _option("C", 25300, 20.0, -1780.0, 20.0)
        + _option("P", 24700, 20.0, 20.0, -1780.0)
        + "</series> <series> <pe>20270105</pe> "
        + _option("C", 25000, 999.0, 0.0, 0.0)
        + "</series> </oopPf>"
    )
    index = "<phyPf> <pfId>508</pfId> <pfCode>NIFTY</pfCode> <phy> <p>25000.0</p> </phy> </phyPf>"
    path = tmp_path / "nsccl.20261224.s.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("nsccl.spn", f"<spanFile>{index}{other}{nifty}</spanFile>")
    return path


def test_a_plain_lot_needs_its_worst_shock_the_premium_and_two_percent_a_sold_option(
    tmp_path: Path,
) -> None:
    spot, options = om.read_risk_file(_file(tmp_path), "2026-12-29")
    need = om.margin(spot, options, om.straddle(25000), expiry_day=False)
    # A big move costs 2,000 on one side and gives back the 100 on the other: 1,900 a unit.
    assert need == pytest.approx(65 * (1900 + 200 + 2 * 25000 * 0.02))


def test_bought_options_cut_the_shock_but_not_the_charge_on_sold_ones(tmp_path: Path) -> None:
    spot, options = om.read_risk_file(_file(tmp_path), "2026-12-29")
    need = om.margin(spot, options, om.straddle(25000, 300), expiry_day=False)
    # 300 points apart, 160 of premium kept: the most it can lose is 140 a unit.
    assert need == pytest.approx(65 * (140 + 160 + 2 * 25000 * 0.02))


def test_the_charge_on_sold_options_doubles_on_expiry_day(tmp_path: Path) -> None:
    spot, options = om.read_risk_file(_file(tmp_path), "2026-12-29")
    usual = om.margin(spot, options, om.straddle(25000), expiry_day=False)
    last = om.margin(spot, options, om.straddle(25000), expiry_day=True)
    assert last - usual == pytest.approx(65 * 2 * 25000 * 0.02)


def test_an_expiry_the_file_does_not_hold_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no Nifty options expiring"):
        om.read_risk_file(_file(tmp_path), "2027-03-30")
