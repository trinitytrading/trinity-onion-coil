#!/usr/bin/env python3
"""
Solana Sailors Fleet Kit runner.

  python fleet_runner.py --math-test
  python fleet_runner.py --plan                 # Phase 1 3-Ship Vanguard funding plan (dry-run)
  python fleet_runner.py --plan-armada          # Phase 2 30-Ship scaffold (verified mints only)
  python fleet_runner.py --verify-mints         # JUP/USDC/SOL/STRCx decimals (registry; RPC if --rpc)
  python fleet_runner.py --dry-run              # default: simulate ships, never sends
  python fleet_runner.py --inspect
  python fleet_runner.py --spawn-nested S1 --side long
  python fleet_runner.py --pause-nested S1 --side long --coil 2
  python fleet_runner.py --live                 # REFUSES unless --unlock-live and you type LIVE

Dry-run is ON by default. This file never prints or logs private keys or seed phrases.
Not financial advice.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from fleet.engine import close_demo_take, park_and_spawn, simulate_ship_cycle
from fleet.ladder import MULTIPLIERS, SPAN_PCT, TAKE_GROSS_PCT, TAKE_NET_PCT, ladder_plan
from fleet.mints import JUP, KNOWN_MINTS, STRCX, USDC, WSOL, MintError, resolve_decimals
from fleet.nested import inspect_book, pause_coil, spawn_nested
from fleet.planner import inspect_nested, plan_phase1, plan_phase2, plan_ship, plan_strcx
from fleet.sizing import assert_no_thousand_x_drift, cost_slippage_guard, ui_to_raw
from fleet.state import load_fleet, save_fleet
from fleet.strcx import verify_strcx


def math_test():
    assert_no_thousand_x_drift(1.0)
    assert ui_to_raw(1.0, 6) == 1_000_000
    assert ui_to_raw(1.0, 9) == 1_000_000_000
    assert ui_to_raw(1.0, 8) == 100_000_000
    jup = resolve_decimals(JUP, 6)
    usdc = resolve_decimals(USDC, 6)
    sol = resolve_decimals(WSOL, 9)
    stx = resolve_decimals(STRCX, 8)
    assert jup["decimals"] == 6 and usdc["decimals"] == 6 and sol["decimals"] == 9 and stx["decimals"] == 8
    try:
        resolve_decimals(JUP, 9)
        raise SystemExit("JUP with 9 decimals must fail")
    except MintError:
        pass
    try:
        resolve_decimals("NotARealMint111111111111111111111111111111", None, require_verified=True)
        raise SystemExit("unverified mint must fail")
    except MintError:
        pass
    plan = ladder_plan(3.0, 0.25)
    assert plan["multipliers"] == list(MULTIPLIERS) and abs(plan["span_pct"] - SPAN_PCT) < 1e-12
    assert abs(sum(plan["sizes_usd"]) - 3.0) < 1e-6
    g = cost_slippage_guard(0.2501, 0.25, "buy", max_slippage_bps=50)
    assert g["ok"]
    bad = cost_slippage_guard(0.26, 0.25, "buy", max_slippage_bps=50)
    assert not bad["ok"]
    verify_strcx(8)
    p1 = plan_phase1(0.25)
    assert p1["ship_count"] == 3 and abs(p1["trading_usd_total"] - 18.0) < 1e-9
    print("math-test OK: per-mint decimals (JUP/USDC=6, SOL=9, STRCx=8), no 1000x drift, "
          "50/50 Phase 1 $18, geometric 0.5x-8x in 15% span, cost/slippage guard, STRCx unlevered")


def refuse_live(args) -> bool:
    """--live actively refuses unless unlocked and confirmed. Returns True if live may proceed."""
    if not args.live:
        return False
    if not args.unlock_live:
        print("LIVE refused: dry-run stays ON. Pass --unlock-live and type LIVE to unlock. No transaction was sent.")
        return False
    if args.yes:
        print("LIVE refused: --yes is not accepted for fleet live unlock. Type LIVE at the prompt.")
        return False
    if not sys.stdin.isatty():
        print("LIVE refused: confirmation needs a terminal. Dry-run stays ON.")
        return False
    typed = input("Live fleet trading sends real swaps from your Solana wallets. Type LIVE to confirm: ").strip()
    if typed != "LIVE":
        print("LIVE refused: not confirmed. Dry-run stays ON.")
        return False
    print("LIVE unlock accepted for this process only. config.fleet.json live flag is still required to send.")
    return True


def main():
    ap = argparse.ArgumentParser(description="Solana Sailors Fleet Kit (dry-run default)")
    ap.add_argument("--math-test", action="store_true")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--plan-armada", action="store_true")
    ap.add_argument("--plan-strcx", action="store_true")
    ap.add_argument("--verify-mints", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--unlock-live", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--inspect", action="store_true")
    ap.add_argument("--spawn-nested", metavar="SHIP")
    ap.add_argument("--pause-nested", metavar="SHIP")
    ap.add_argument("--side", default="long", choices=["long", "short_v2"])
    ap.add_argument("--coil", type=int, default=2)
    ap.add_argument("--price", type=float, default=0.25)
    ap.add_argument("--rpc", default="", help="optional RPC URL for on-chain decimal verification")
    args = ap.parse_args()

    if args.math_test:
        math_test()
        return

    if args.live:
        unlocked = refuse_live(args)
        if not unlocked:
            sys.exit(2)
        cfg_path = BASE / "config.fleet.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
        if not cfg.get("live"):
            print("LIVE refused: config.fleet.json does not have \"live\": true. Dry-run stays ON.")
            sys.exit(2)
        print("Live send path is intentionally gated; this release keeps the fleet runner in simulate-first mode.")
        sys.exit(2)

    if args.verify_mints:
        rpc = None
        if args.rpc:
            import httpx
            client = httpx.Client(timeout=20.0, headers={"user-agent": "sailors-fleet/2"})

            def rpc(method, params, retries=3):
                r = client.post(args.rpc, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
                d = r.json()
                if "error" in d:
                    raise RuntimeError(d["error"])
                return d["result"]
        rows = []
        for mint, meta in KNOWN_MINTS.items():
            rows.append(resolve_decimals(mint, meta["decimals"], rpc=rpc, require_verified=True) | {"symbol": meta["symbol"]})
        print(json.dumps({"verified": rows, "note": "unknown mints are never invented"}, indent=2))
        return

    if args.plan:
        print(json.dumps(plan_phase1(args.price), indent=2))
        return
    if args.plan_armada:
        print(json.dumps(plan_phase2(), indent=2))
        return
    if args.plan_strcx:
        print(json.dumps(plan_strcx(), indent=2))
        return

    fleet = load_fleet(BASE)

    if args.inspect:
        print(json.dumps({"fleet_phase": fleet.get("phase"), "mode": "dry-run", "nested": inspect_nested(fleet),
                          "reserves": fleet.get("reserves")}, indent=2))
        return

    if args.spawn_nested:
        out = park_and_spawn(BASE, args.spawn_nested, args.side)
        print(json.dumps(out, indent=2))
        return

    if args.pause_nested:
        book = fleet["ships"][args.pause_nested]["book"]
        pause_coil(book, args.side, args.coil)
        save_fleet(BASE, fleet)
        print(json.dumps({"paused": args.coil, "inspect": inspect_book(book)}, indent=2))
        return

    # default dry-run
    results = []
    for name in fleet.get("ships") or {}:
        results.append(simulate_ship_cycle(BASE, name, args.price, mode="dry-run"))
    close_demo_take(BASE, "S1", "long", profit=0.03, fee=0.002)
    print(json.dumps({"mode": "dry-run", "live": False, "ships": results,
                      "note": "dry-run — no tx. --live refuses unless unlocked and confirmed."}, indent=2))


if __name__ == "__main__":
    main()
