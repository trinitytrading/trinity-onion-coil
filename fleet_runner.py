#!/usr/bin/env python3
"""
Solana Sailors Fleet Kit runner.

  python fleet_runner.py --math-test
  python fleet_runner.py --plan                 # Phase 1 3-Ship Vanguard funding plan (dry-run)
  python fleet_runner.py --plan-armada          # Phase 2 30-Ship scaffold (verified mints only)
  python fleet_runner.py --onboard              # Fund → Deploy summary: addresses, target, balances
  python fleet_runner.py --generate-wallets --path vanguard|armada
  python fleet_runner.py --simulate --regime sideways --days 90
  python fleet_runner.py --backtest --regime bull --days 180 --vol 2
  python fleet_runner.py --walk-forward --path vanguard
  python fleet_runner.py --optimize-recent --regime sideways --days 90
  python fleet_runner.py --deploy               # allocate ratios and activate coils (dry-run)
  python fleet_runner.py --path vanguard|armada
  python fleet_runner.py --deposited 20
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

from fleet.allocator import (
    allocate_capital, apply_allocation_to_fleet, armada_unlock, funding_prompt,
    horizontal_recommendation, path_spec, realized_profit_usd,
)
from fleet.engine import close_demo_take, park_and_spawn, simulate_ship_cycle
from fleet.ladder import MULTIPLIERS, SPAN_PCT, TAKE_GROSS_PCT, TAKE_NET_PCT, ladder_plan
from fleet.mints import JUP, KNOWN_MINTS, STRCX, USDC, WSOL, MintError, resolve_decimals
from fleet.nested import inspect_book, pause_coil, spawn_nested
from fleet.planner import inspect_nested, plan_phase1, plan_phase2, plan_ship, plan_strcx
from fleet.sizing import assert_no_thousand_x_drift, cost_slippage_guard, ui_to_raw
from fleet.state import load_fleet, save_fleet
from fleet.strcx import verify_strcx
from fleet.simulator import (
    StrategyError, compare_strategies, optimize_recent_days, run_backtest,
    run_simulation, save_strategy_config, validate_strategy, walk_forward,
)
from fleet.wallets import WalletError, generate_fleet_wallets, public_wallet_rows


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
    v = allocate_capital("vanguard", 20.0)
    assert v["funded"] and v["ship_count"] == 3 and abs(v["long_usdc_per_ship"] - 3.0) < 1e-9
    v2 = allocate_capital("vanguard", 40.0)
    assert v2["scaled_proportionally"] and abs(v2["long_usdc_per_ship"] - 6.0) < 1e-9
    a = allocate_capital("armada", 90.0)
    assert a["ship_count"] == 30 and abs(a["trading_usd"] - 90.0) < 1e-9
    u = armada_unlock(0.20, 20.0, "vanguard")
    assert u["armada_recommended"] is True
    print("math-test OK: per-mint decimals (JUP/USDC=6, SOL=9, STRCx=8), no 1000x drift, "
          "50/50 Phase 1 $18, geometric 0.5x-8x in 15% span, cost/slippage guard, STRCx unlevered, "
          "Fund→Deploy allocator $20/$90 with proportional scale and +1% Armada unlock")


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
    ap.add_argument("--onboard", action="store_true")
    ap.add_argument("--fund-check", action="store_true")
    ap.add_argument("--deploy", action="store_true")
    ap.add_argument("--path", default="vanguard", choices=["vanguard", "armada"])
    ap.add_argument("--deposited", type=float, default=None)
    ap.add_argument("--spawn-fleet", action="store_true", help="recommend / allocate the next horizontal fleet")
    ap.add_argument("--generate-wallets", action="store_true")
    ap.add_argument("--confirm-backup", action="store_true", help="required before --deploy after generating wallets")
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--backtest", action="store_true")
    ap.add_argument("--walk-forward", action="store_true")
    ap.add_argument("--regime", default="sideways", choices=["bull", "bear", "sideways", "crash_heal"])
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--vol", type=float, default=1.0)
    ap.add_argument("--custom-usd", type=float, default=None)
    ap.add_argument("--take-pct", type=float, default=None)
    ap.add_argument("--span-pct", type=float, default=None)
    ap.add_argument("--multipliers", default=None)
    ap.add_argument("--max-nested", type=int, default=None)
    ap.add_argument("--fee-bps", type=float, default=None)
    ap.add_argument("--strcx-pct", type=float, default=None)
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--optimize-recent", action="store_true", help="scan recent ATR and preview span/take vs Trinity Default")
    ap.add_argument("--save-strategy", action="store_true")
    ap.add_argument("--trinity-default", action="store_true")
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

    strat = None
    if not args.trinity_default:
        raw = {}
        if args.take_pct is not None: raw["take_gross_pct"] = args.take_pct
        if args.span_pct is not None: raw["span_pct"] = args.span_pct
        if args.multipliers: raw["multipliers"] = args.multipliers
        if args.max_nested is not None: raw["max_nested"] = args.max_nested
        if args.fee_bps is not None: raw["fee_bps"] = args.fee_bps
        if args.strcx_pct is not None: raw["strcx_pct"] = args.strcx_pct
        if args.custom_usd is not None: raw["capital_usd"] = args.custom_usd
        if raw:
            raw["mode"] = "custom"
            strat = raw

    if strat:
        try:
            strat = validate_strategy(strat)
        except StrategyError as e:
            print(json.dumps({"error": str(e), "blocked": True}, indent=2))
            sys.exit(2)

    if args.save_strategy:
        try:
            print(json.dumps(save_strategy_config(BASE, strat or {}), indent=2))
        except StrategyError as e:
            print(json.dumps({"error": str(e), "blocked": True}, indent=2))
            sys.exit(2)
        return
    if args.optimize_recent:
        print(json.dumps(optimize_recent_days(args.regime, args.days, args.vol, args.path, args.custom_usd, strat), indent=2))
        return
    if args.compare:
        print(json.dumps(compare_strategies(args.regime, args.days, args.vol, args.path, args.custom_usd, strat), indent=2))
        return
    if args.simulate:
        print(json.dumps(run_simulation(args.regime, args.days, args.vol, args.path, args.custom_usd, strategy=strat), indent=2))
        return
    if args.backtest:
        print(json.dumps(run_backtest(args.regime, args.days, args.vol, args.path, args.custom_usd, strategy=strat), indent=2))
        return
    if args.walk_forward:
        print(json.dumps(walk_forward(args.path, args.custom_usd, args.vol, strategy=strat), indent=2))
        return

    if args.generate_wallets:
        try:
            out = generate_fleet_wallets(BASE, args.path)
        except WalletError as e:
            print(json.dumps({"ok": False, "error": str(e)}))
            sys.exit(2)
        # Public addresses only. Never print secret keys.
        print(json.dumps({
            "ok": True,
            "path": out["path"],
            "count": out["count"],
            "ships": out["ships"],
            "note": out["note"] + " Run with the Command Center to reveal/copy Base58 keys locally.",
        }, indent=2))
        return

    fleet = load_fleet(BASE)
    cfg = {}
    cfg_path = BASE / "config.fleet.json"
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    if args.onboard or args.fund_check:
        path = args.path or fleet.get("path") or "vanguard"
        spec = path_spec(path)
        deposited = args.deposited
        if deposited is None:
            deposited = float((fleet.get("onboarding") or {}).get("deposited_usd") or 0.0)
        addresses = []
        bals = fleet.get("balances") or {}
        ships_cfg = cfg.get("ships") or []
        if path == "armada":
            n = spec["ships"]
            for i in range(1, n + 1):
                name = f"A{i:02d}"
                row = next((s for s in ships_cfg if s.get("name") == name), {})
                addresses.append({"name": name, "address": row.get("address") or "",
                                  "target_usd": spec["baseline_usd"] / n})
        else:
            for s in (ships_cfg or [{"name": n} for n in ("S1", "S2", "S3")]):
                addresses.append({"name": s.get("name"), "address": s.get("address") or "",
                                  "target_usd": spec["baseline_usd"] / spec["ships"]})
        alloc = allocate_capital(path, deposited if deposited + 1e-12 >= spec["baseline_usd"] else spec["baseline_usd"], args.price)
        alloc["deposited_usd"] = round(float(deposited), 6)
        alloc["funded"] = deposited + 1e-12 >= spec["baseline_usd"]
        alloc["shortfall_usd"] = round(max(spec["baseline_usd"] - deposited, 0.0), 6)
        prompt = funding_prompt(alloc, addresses, bals)
        prompt["deposited_usd"] = deposited
        prompt["live_total_usd"] = deposited if deposited else prompt["live_total_usd"]
        if deposited + 1e-12 >= spec["baseline_usd"]:
            prompt["funded"] = True
            prompt["deploy_ready"] = True
            prompt["prompt"] = "Wallets look funded. Deploy Fleet to allocate ratios and activate coils (dry-run)."
        unlock = armada_unlock(realized_profit_usd(fleet.get("tape") or []), spec["baseline_usd"], path)
        print(json.dumps({
            "mode": "dry-run",
            "stage": "deploy" if prompt.get("deploy_ready") else "fund",
            "allocation": {k: alloc[k] for k in alloc if k != "ships"},
            "funding": prompt,
            "unlock": unlock,
            "horizontal": horizontal_recommendation(max(deposited - spec["baseline_usd"], 0.0), path, fleet.get("fleet_id") or 1),
            "note": "Fund the public addresses, then python fleet_runner.py --deploy. Dry-run stays ON.",
        }, indent=2))
        return

    if args.deploy:
        path = args.path or "vanguard"
        spec = path_spec(path)
        deposited = args.deposited
        if deposited is None:
            deposited = float((fleet.get("onboarding") or {}).get("deposited_usd") or 0.0)
        if args.confirm_backup:
            fleet["keys_backed_up"] = True
            save_fleet(BASE, fleet)
        if not fleet.get("keys_backed_up"):
            print(json.dumps({
                "ok": False, "mode": "dry-run",
                "error": "Deploy Fleet locked: back up wallet keys offline, then pass --confirm-backup.",
            }, indent=2))
            sys.exit(2)
        if deposited + 1e-12 < spec["baseline_usd"]:
            print(json.dumps({
                "ok": False, "mode": "dry-run",
                "error": f"not funded: ${deposited:.2f} < ${spec['baseline_usd']:.0f} target. Fund the wallets first.",
            }, indent=2))
            sys.exit(2)
        alloc = allocate_capital(path, deposited, args.price, fleet_id=int(fleet.get("fleet_id") or 1))
        addresses = {s.get("name"): s.get("address") or "" for s in (cfg.get("ships") or [])}
        apply_allocation_to_fleet(fleet, alloc, addresses)
        fleet.setdefault("onboarding", {})["deposited_usd"] = deposited
        save_fleet(BASE, fleet)
        activated = [simulate_ship_cycle(BASE, name, args.price) for name in fleet["ships"]]
        print(json.dumps({
            "ok": True, "mode": "dry-run", "live": False, "deployed": True,
            "path": path, "scale": alloc["scale"], "ships": len(activated),
            "note": "Deploy Fleet allocated 50/50 ratios and activated coils. dry-run — no tx.",
        }, indent=2))
        return

    if args.spawn_fleet:
        path = args.path or fleet.get("path") or "vanguard"
        extra = args.deposited if args.deposited is not None else path_spec(path)["baseline_usd"]
        rec = horizontal_recommendation(extra, path, int(fleet.get("fleet_id") or 1))
        print(json.dumps({"mode": "dry-run", "horizontal": rec}, indent=2))
        return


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
