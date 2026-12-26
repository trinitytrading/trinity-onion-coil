#!/usr/bin/env python3
"""Compare $3 Ship-by-Ship Shipyard compounding vs Wait-for-33 ($110 batch).

Zero-dependency Python 3 CLI for the public Solana onion / Harbor Shipyard.

  python3 fleet-coordinator/compare_ship_by_ship_vs_batch.py --markdown
  python3 fleet-coordinator/compare_ship_by_ship_vs_batch.py --json
  python3 fleet-coordinator/compare_ship_by_ship_vs_batch.py --self-test

Each launched hull is $3 of 100% pre-purchased spot inventory in 1 consolidated
Solana wallet per fleet after the original 3 founding scouts (F1-F3).
sell to open / buy to close run off that already-owned inventory
(zero margin, zero perps, zero liquidation, zero funding fees).

Simulated / Example Data — Not financial advice.
"""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from typing import Optional

HULL_UNIT_USD = 3.0
ATA_RENT_BUFFER_USD = 0.35
HULL_LAUNCH_COST_USD = HULL_UNIT_USD + ATA_RENT_BUFFER_USD
HULLS_PER_FLEET = 33
BATCH_FLEET_USD = 110.0
NAVY_CAP_FLEETS = 100
FOUNDER_FLEETS = 2
DAILY_NET_PCT = 0.01
HORIZONS = (7, 30, 90, 180, 365)
SHIPYARD_PCT = 0.10
SELF_PCT = 0.30
RESCUE_PCT = 0.30
RESERVE_PCT = 0.30


def _round2(value: float) -> float:
    return round(float(value), 2)


def _round6(value: float) -> float:
    return round(float(value), 6)


def split_net_winnings(net_usd: float) -> dict:
    """10% Shipyard off the top; remaining 90% splits 30% / 30% / 30% of net."""
    net = max(0.0, float(net_usd))
    shipyard = _round6(net * SHIPYARD_PCT)
    remaining = _round6(net - shipyard)
    self_strategy = _round6(net * SELF_PCT)
    lead_rescue = _round6(net * RESCUE_PCT)
    reserves = _round6(net * RESERVE_PCT)
    # Keep the four buckets equal to net after rounding drift.
    drift = _round6(net - (shipyard + self_strategy + lead_rescue + reserves))
    reserves = _round6(reserves + drift)
    return {
        "net_usd": _round6(net),
        "shipyard_usd": shipyard,
        "self_strategy_usd": self_strategy,
        "lead_rescue_usd": lead_rescue,
        "reserves_usd": reserves,
        "reserves_strcx_usd": _round6(reserves / 2.0),
        "reserves_jlusdc_usd": _round6(reserves - _round6(reserves / 2.0)),
        "remaining_usd": remaining,
    }


def simulate(mode: str, days: int) -> dict:
    """Daily compounding of founder hulls plus Shipyard deployments."""
    deployed = FOUNDER_FLEETS * HULLS_PER_FLEET * HULL_UNIT_USD
    shipyard = 0.0
    reserves = 0.0
    self_built_hulls = 0
    fleets = FOUNDER_FLEETS
    ata_paid = 0.0
    hulls_in_current_fleet = 0

    for _ in range(int(days)):
        net = deployed * DAILY_NET_PCT
        split = split_net_winnings(net)
        deployed = _round6(deployed + split["self_strategy_usd"] + split["lead_rescue_usd"])
        reserves = _round6(reserves + split["reserves_usd"])
        shipyard = _round6(shipyard + split["shipyard_usd"])

        if mode == "ship_by_ship":
            while (
                shipyard + 1e-12 >= HULL_LAUNCH_COST_USD
                and fleets < NAVY_CAP_FLEETS
            ):
                shipyard = _round6(shipyard - HULL_LAUNCH_COST_USD)
                deployed = _round6(deployed + HULL_UNIT_USD)
                ata_paid = _round6(ata_paid + ATA_RENT_BUFFER_USD)
                self_built_hulls += 1
                hulls_in_current_fleet += 1
                if hulls_in_current_fleet >= HULLS_PER_FLEET:
                    hulls_in_current_fleet = 0
                    fleets += 1
        elif mode == "batch_fleet":
            while shipyard + 1e-12 >= BATCH_FLEET_USD and fleets < NAVY_CAP_FLEETS:
                shipyard = _round6(shipyard - BATCH_FLEET_USD)
                deployed = _round6(deployed + HULLS_PER_FLEET * HULL_UNIT_USD)
                self_built_hulls += HULLS_PER_FLEET
                fleets += 1
        else:
            raise ValueError(f"unknown mode: {mode}")

        if fleets >= NAVY_CAP_FLEETS:
            # Post-100: leftover Shipyard scales existing fleets instead of berth 101.
            if shipyard > 0:
                deployed = _round6(deployed + shipyard)
                shipyard = 0.0

    navy = _round6(deployed + shipyard + reserves)
    return {
        "mode": mode,
        "days": int(days),
        "deployed_usd": _round2(deployed),
        "shipyard_usd": _round2(shipyard),
        "reserves_usd": _round2(reserves),
        "navy_usd": _round2(navy),
        "self_built_hulls": self_built_hulls,
        "fleets": fleets,
        "ata_rent_paid_usd": _round2(ata_paid),
        "hulls_in_current_fleet": hulls_in_current_fleet,
    }


def comparison_rows(horizons: tuple[int, ...] = HORIZONS) -> list[dict]:
    rows = []
    for days in horizons:
        ship = simulate("ship_by_ship", days)
        batch = simulate("batch_fleet", days)
        rows.append({
            "days": days,
            "ship_by_ship": ship,
            "batch_fleet": batch,
            "navy_advantage_usd": _round2(ship["navy_usd"] - batch["navy_usd"]),
            "hull_advantage": ship["self_built_hulls"] - batch["self_built_hulls"],
        })
    return rows


def render_markdown(rows: Optional[list[dict]] = None) -> str:
    rows = rows if rows is not None else comparison_rows()
    lines = [
        "| Day | Ship-by-Ship navy | Wait-for-33 navy | SBS deployed | Batch deployed | SBS hulls | Batch hulls | SBS ATA rent | Navy advantage |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        ship = row["ship_by_ship"]
        batch = row["batch_fleet"]
        lines.append(
            "| {days} | ${sbs_navy:.2f} | ${batch_navy:.2f} | ${sbs_dep:.2f} | "
            "${batch_dep:.2f} | {sbs_hulls} | {batch_hulls} | ${ata:.2f} | ${adv:.2f} |".format(
                days=row["days"],
                sbs_navy=ship["navy_usd"],
                batch_navy=batch["navy_usd"],
                sbs_dep=ship["deployed_usd"],
                batch_dep=batch["deployed_usd"],
                sbs_hulls=ship["self_built_hulls"],
                batch_hulls=batch["self_built_hulls"],
                ata=ship["ata_rent_paid_usd"],
                adv=row["navy_advantage_usd"],
            )
        )
    lines.append("")
    lines.append(
        "Simulated / Example Data — 1.00% daily net on deployed hull capital, "
        "starting from 2 founder fleets (66 × $3 hulls). "
        "Profit flow: 10% Shipyard / 30% self / 30% deepest lead rescue / "
        "30% Harbor 50/50 STRCx+jlUSDC. Ship-by-Ship pays $0.35 one-time "
        "Solana ATA rent per new hull. Not financial advice."
    )
    return "\n".join(lines)


def render_json(rows: Optional[list[dict]] = None) -> str:
    payload = {
        "assumptions": {
            "hull_unit_usd": HULL_UNIT_USD,
            "ata_rent_buffer_usd": ATA_RENT_BUFFER_USD,
            "hull_launch_cost_usd": HULL_LAUNCH_COST_USD,
            "hulls_per_fleet": HULLS_PER_FLEET,
            "batch_fleet_usd": BATCH_FLEET_USD,
            "navy_cap_fleets": NAVY_CAP_FLEETS,
            "founder_fleets": FOUNDER_FLEETS,
            "daily_net_pct": DAILY_NET_PCT,
            "profit_flow": "10% Shipyard / 30% self / 30% deepest lead rescue / 30% Harbor 50/50 STRCx+jlUSDC",
            "wallets": "1 consolidated Solana wallet per fleet after founding scouts F1-F3",
            "inventory": "100% pre-purchased spot inventory; sell to open / buy to close",
        },
        "rows": rows if rows is not None else comparison_rows(),
        "not_financial_advice": True,
    }
    return json.dumps(payload, indent=2)


class CompareShipyardTests(unittest.TestCase):
    def test_profit_split_is_10_30_30_30(self):
        split = split_net_winnings(100.0)
        self.assertEqual(split["shipyard_usd"], 10.0)
        self.assertEqual(split["self_strategy_usd"], 30.0)
        self.assertEqual(split["lead_rescue_usd"], 30.0)
        self.assertEqual(split["reserves_usd"], 30.0)
        self.assertEqual(split["reserves_strcx_usd"], 15.0)
        self.assertEqual(split["reserves_jlusdc_usd"], 15.0)

    def test_day_7_neither_mode_has_launched_a_hull(self):
        ship = simulate("ship_by_ship", 7)
        batch = simulate("batch_fleet", 7)
        self.assertEqual(ship["self_built_hulls"], 0)
        self.assertEqual(batch["self_built_hulls"], 0)
        self.assertEqual(ship["navy_usd"], batch["navy_usd"])

    def test_ship_by_ship_launches_before_wait_for_33(self):
        ship = simulate("ship_by_ship", 30)
        batch = simulate("batch_fleet", 30)
        self.assertGreaterEqual(ship["self_built_hulls"], 1)
        self.assertEqual(batch["self_built_hulls"], 0)
        self.assertGreater(ship["ata_rent_paid_usd"], 0.0)
        self.assertGreater(ship["deployed_usd"], batch["deployed_usd"])

    def test_ata_rent_is_one_time_per_new_hull(self):
        ship = simulate("ship_by_ship", 90)
        self.assertGreater(ship["self_built_hulls"], 0)
        self.assertAlmostEqual(
            ship["ata_rent_paid_usd"],
            round(ship["self_built_hulls"] * ATA_RENT_BUFFER_USD, 2),
        )

    def test_ship_by_ship_navy_leads_by_day_365(self):
        ship = simulate("ship_by_ship", 365)
        batch = simulate("batch_fleet", 365)
        self.assertGreater(ship["navy_usd"], batch["navy_usd"])
        self.assertGreater(ship["self_built_hulls"], batch["self_built_hulls"])
        self.assertLessEqual(ship["fleets"], NAVY_CAP_FLEETS)
        self.assertLessEqual(batch["fleets"], NAVY_CAP_FLEETS)

    def test_locked_example_numbers(self):
        expected = {
            7: (212.11, 212.11, 0, 0),
            30: (262.92, 262.87, 1, 0),
            90: (439.58, 433.37, 7, 0),
            180: (887.93, 836.61, 20, 0),
            365: (3380.72, 2981.43, 95, 66),
        }
        for days, (sbs_navy, batch_navy, sbs_hulls, batch_hulls) in expected.items():
            ship = simulate("ship_by_ship", days)
            batch = simulate("batch_fleet", days)
            self.assertEqual(ship["navy_usd"], sbs_navy, msg=f"sbs navy day {days}")
            self.assertEqual(batch["navy_usd"], batch_navy, msg=f"batch navy day {days}")
            self.assertEqual(ship["self_built_hulls"], sbs_hulls, msg=f"sbs hulls day {days}")
            self.assertEqual(batch["self_built_hulls"], batch_hulls, msg=f"batch hulls day {days}")

    def test_markdown_table_has_header_and_horizons(self):
        text = render_markdown()
        self.assertIn("| Day | Ship-by-Ship navy | Wait-for-33 navy |", text)
        self.assertIn("| 365 |", text)
        self.assertIn("Not financial advice.", text)
        self.assertIn("$0.35", text)


def run_self_test() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CompareShipyardTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    total = result.testsRun
    failed = len(result.failures) + len(result.errors)
    print(f"{total - failed}/{total} passed")
    return 0 if result.wasSuccessful() else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Compare $3 Ship-by-Ship Shipyard compounding vs Wait-for-33 ($110). "
            "Simulated / Example Data. Not financial advice."
        )
    )
    parser.add_argument("--markdown", action="store_true", help="print the comparison table")
    parser.add_argument("--json", action="store_true", help="print the comparison as JSON")
    parser.add_argument("--self-test", action="store_true", help="run the built-in unit tests")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        return run_self_test()
    rows = comparison_rows()
    if args.json:
        print(render_json(rows))
        print("Not financial advice.")
        return 0
    if args.markdown or not (args.json or args.self_test):
        print(render_markdown(rows))
        return 0
    build_parser().print_help()
    print("\nNot financial advice.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
