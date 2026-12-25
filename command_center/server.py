#!/usr/bin/env python3
"""
Local HTML Web Command Center for the Solana Sailors Fleet Kit.

  python command_center/server.py              # http://127.0.0.1:8787
  python command_center/server.py --demo       # sample data, no wallets
  python command_center/server.py --no-browser

Laptop Standalone Mode: buttons call local Python (dry-run by default).
Cloud Linux Agent Mode: accessible DOM ids, labels, and status cards.

Binds 127.0.0.1 only. Never reads keys/. CSP-clean (no inline script or style).
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
BASE = HERE.parent
sys.path.insert(0, str(BASE))

from fleet.allocator import (
    allocate_capital, apply_allocation_to_fleet, armada_unlock, funding_prompt,
    horizontal_recommendation, path_spec, realized_profit_usd,
)
from fleet.engine import park_and_spawn, simulate_ship_cycle
from fleet.nested import inspect_book, pause_coil
from fleet.planner import plan_phase1, plan_strcx
from fleet.rpc import GAS_FLOOR_SOL, gas_guard, mask_rpc_url
from fleet.simulator import (
    StrategyError, compare_strategies, live_step, optimize_recent_days,
    run_backtest, save_strategy_config, walk_forward,
)
from fleet.state import default_fleet_state, load_fleet, load_json, save_fleet
from fleet.strcx import accounting
from fleet.wallets import (
    WalletError, backup_bundle, generate_fleet_wallets, import_public_addresses,
    public_wallet_rows, secret_base58,
)

HOST, PORT, TOKEN, DEMO = "127.0.0.1", 8787, secrets.token_urlsafe(24), False
DATA = BASE
RUN_LOCK = threading.Lock()
DEMO_FLEET = None
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


def python_bin():
    for c in (BASE / ".venv" / "Scripts" / "python.exe", BASE / ".venv" / "bin" / "python"):
        if c.exists():
            return str(c)
    return sys.executable


def demo_state():
    fleet = default_fleet_state()
    fleet["mode"] = "dry-run"
    fleet["demo"] = True
    # Park S1 long and spawn inner #2 so the tab strip has nested coils.
    book = fleet["ships"]["S1"]["book"]
    book["long"]["coils"][0]["status"] = "parked"
    book["long"]["coils"][0]["layers"] = [{"n": 1, "usd": 0.1, "px": 0.25, "status": "open"}]
    from fleet.nested import spawn_nested
    spawn_nested(book, "long", reason="demo parked")
    tape = [
        {"mode": "dry-run", "symbol": "JUP", "ship": "S1", "side": "sell to close",
         "profit_usd": 0.031, "fee_usd": 0.002, "sig": None, "solscan": "dry-run — no tx"},
        {"mode": "dry-run", "symbol": "JUP", "ship": "S1", "side": "buy to close",
         "profit_usd": 0.028, "fee_usd": 0.002, "sig": None, "solscan": "dry-run — no tx"},
    ]
    fleet["tape"] = tape
    fleet["reserves"]["usdc_liquid"]["usd"] = 4.5
    fleet["reserves"]["strcx"]["raw"] = 2_000_000  # 0.02 STRCx at 8 decimals
    fleet["reserves"]["strcx"]["ui"] = 0.02
    fleet["reserves"]["strcx"]["usd"] = 2.0
    fleet["path"] = "vanguard"
    fleet["deployed"] = False
    fleet["onboarding"] = {"stage": "fund", "path": "vanguard", "target_usd": 20.0, "deposited_usd": 0.0}
    fleet["balances"] = {
        "S1": {"usd": 0.0, "address": "DemoVanguardShip1111111111111111111111111"},
        "S2": {"usd": 0.0, "address": "DemoVanguardShip2222222222222222222222222"},
        "S3": {"usd": 0.0, "address": "DemoVanguardShip3333333333333333333333333"},
    }
    for name, ship in fleet["ships"].items():
        ship["address"] = fleet["balances"][name]["address"]
    return fleet


def config_addresses(path: str) -> list:
    spec = path_spec(path)
    cfg = load_json(DATA / "config.fleet.json", {}) or {}
    ships_cfg = {s.get("name"): s for s in (cfg.get("ships") or [])}
    rows = []
    if spec["id"] == "armada":
        for i in range(1, spec["ships"] + 1):
            name = f"A{i:02d}"
            row = ships_cfg.get(name) or {}
            rows.append({"name": name, "address": row.get("address") or "",
                         "target_usd": spec["baseline_usd"] / spec["ships"]})
    else:
        for name in ("S1", "S2", "S3"):
            row = ships_cfg.get(name) or {}
            addr = row.get("address") or ""
            rows.append({"name": name, "address": addr, "target_usd": spec["baseline_usd"] / spec["ships"]})
    return rows


def onboarding_view(fleet: dict) -> dict:
    path = (fleet.get("onboarding") or {}).get("path") or fleet.get("path") or "vanguard"
    spec = path_spec(path)
    deposited = float((fleet.get("onboarding") or {}).get("deposited_usd") or 0.0)
    bals = fleet.get("balances") or {}
    live = deposited
    if bals:
        live = max(live, sum(float((b or {}).get("usd") or 0) for b in bals.values()))
    alloc = allocate_capital(path, live if live > 0 else spec["baseline_usd"])
    alloc["deposited_usd"] = round(live, 6)
    alloc["funded"] = live + 1e-12 >= spec["baseline_usd"]
    alloc["shortfall_usd"] = round(max(spec["baseline_usd"] - live, 0.0), 6)
    addresses = []
    cfg_rows = {r["name"]: r for r in config_addresses(path)}
    if DEMO:
        names = [f"A{i:02d}" for i in range(1, 31)] if spec["id"] == "armada" else ["S1", "S2", "S3"]
        for name in names:
            addr = (cfg_rows.get(name) or {}).get("address") or (fleet.get("ships") or {}).get(name, {}).get("address") or ""
            if not addr:
                addr = (f"DemoArmadaShip{name[1:]}111111111111111111111111" if spec["id"] == "armada"
                        else f"DemoVanguardShip{name[-1]}1111111111111111111111111")
            addresses.append({
                "name": name,
                "address": addr,
                "target_usd": spec["baseline_usd"] / spec["ships"],
            })
    else:
        addresses = config_addresses(path)
        for row in addresses:
            ship = (fleet.get("ships") or {}).get(row["name"]) or {}
            stored = bals.get(row["name"]) or {}
            if not row["address"]:
                row["address"] = ship.get("address") or stored.get("address") or ""
    bal_map = {}
    per = (live / max(len(addresses), 1)) if addresses else 0.0
    for row in addresses:
        stored = bals.get(row["name"]) or {}
        bal_map[row["name"]] = {"usd": stored.get("usd") if stored.get("usd") is not None else per}
    prompt = funding_prompt(alloc, addresses, bal_map)
    if live + 1e-12 >= spec["baseline_usd"]:
        prompt["funded"] = True
        prompt["deploy_ready"] = True
        prompt["live_total_usd"] = round(live, 6)
        prompt["shortfall_usd"] = 0.0
        prompt["prompt"] = "Wallets look funded. Click Deploy Fleet to allocate 50/50 USDC + spot, SOL gas, and optional STRCx."
    else:
        prompt["live_total_usd"] = round(live, 6)
        prompt["shortfall_usd"] = round(spec["baseline_usd"] - live, 6)
        prompt["deploy_ready"] = False
        prompt["prompt"] = f"Fund the wallet(s) to the ${spec['baseline_usd']:.0f} target, then click Deploy Fleet."
    realized = realized_profit_usd(fleet.get("tape") or [])
    capital = float(fleet.get("baseline_usd") or spec["baseline_usd"])
    unlock = armada_unlock(realized, capital, "vanguard")
    # Banner only after the Vanguard is deployed and has cleared +1% realized profit.
    if not fleet.get("deployed") or (fleet.get("path") or "vanguard") != "vanguard":
        unlock["armada_recommended"] = False
        unlock["banner"] = None
    extra = max(live - spec["baseline_usd"], 0.0)
    return {
        "stage": "deployed" if fleet.get("deployed") else ("deploy" if prompt["deploy_ready"] else "fund"),
        "path": path,
        "target_usd": spec["baseline_usd"],
        "deposited_usd": round(live, 6),
        "allocation": alloc,
        "funding": prompt,
        "unlock": unlock,
        "horizontal": horizontal_recommendation(extra, path, int(fleet.get("fleet_id") or 1)),
        "deployed": bool(fleet.get("deployed")),
    }


def demo_fleet():
    global DEMO_FLEET
    if DEMO_FLEET is None:
        DEMO_FLEET = demo_state()
    return DEMO_FLEET


def build_state():
    if DEMO:
        fleet = demo_fleet()
    else:
        fleet = load_fleet(DATA)
        tape_path = DATA / "state" / "fleet-tape.jsonl"
        tape = []
        if tape_path.exists():
            for line in tape_path.read_text(encoding="utf-8").splitlines()[-50:]:
                try:
                    tape.append(json.loads(line))
                except ValueError:
                    pass
        fleet["tape"] = tape or fleet.get("tape") or []
    ships = []
    for name, ship in (fleet.get("ships") or {}).items():
        ships.append({
            "name": name,
            "symbol": ship.get("symbol"),
            "mint": ship.get("mint"),
            "decimals": ship.get("decimals"),
            "enabled": ship.get("enabled", True),
            "funding": ship.get("funding"),
            "nested": inspect_book(ship.get("book") or {}),
        })
    res = fleet.get("reserves") or {}
    strcx = res.get("strcx") or {}
    liquid = float((res.get("usdc_liquid") or {}).get("usd") or 0)
    return {
        "mode": "dry-run",
        "live": False,
        "demo": bool(DEMO or fleet.get("demo")),
        "phase": fleet.get("phase", 1),
        "ships": ships,
        "tape": fleet.get("tape") or [],
        "reserves": {
            "usdc_liquid": liquid,
            "strcx": accounting(liquid, strcx, 100.0) if strcx else {},
        },
        "manual": "/Captains_Manual.pdf",
        "laptop_standalone": True,
        "cloud_agent_mode": True,
        "onboarding": onboarding_view(fleet),
        "deployed": bool(fleet.get("deployed")),
        "wallets": public_wallet_rows(DATA, (fleet.get("onboarding") or {}).get("path") or fleet.get("path") or "vanguard"),
        "keys_backed_up": bool(fleet.get("keys_backed_up")),
        "gas_guard": gas_guard(fleet.get("balances") or {}),
        "rpc": {
            "custom_set": bool((fleet.get("rpc_url") or "").strip()),
            "display": mask_rpc_url(fleet.get("rpc_url") or ""),
            "fallback": "https://api.mainnet-beta.solana.com",
        },
        "gas_floor_sol": GAS_FLOOR_SOL,
    }


def do_action(body):
    action = (body or {}).get("action")
    if DEMO:
        fleet = demo_fleet()
        if action == "dry-run":
            for ship in fleet["ships"].values():
                book = ship["book"]
                long_c = book["long"]["coils"][-1]
                short_c = book["short_v2"]["coils"][-1]
                if long_c["status"] in ("flat",) or not long_c.get("layers"):
                    long_c["status"] = "open"
                    long_c["layers"] = [{"n": 1, "usd": 0.1, "px": 0.25, "status": "open"}]
                if short_c["status"] in ("flat",) or not short_c.get("layers"):
                    short_c["status"] = "open"
                    short_c["layers"] = [{"n": 1, "usd": 0.1, "px": 0.25, "status": "open"}]
            fleet.setdefault("tape", []).append({
                "mode": "dry-run", "symbol": "JUP", "ship": "S1", "side": "sell to close",
                "profit_usd": 0.03, "fee_usd": 0.002, "sig": None, "solscan": "dry-run — no tx",
            })
            return 200, {"ok": True, "demo": True, "mode": "dry-run", "action": action,
                         "note": "demo dry-run cycle complete — no tx"}
        if action == "spawn-nested":
            from fleet.nested import mark_parked, spawn_nested
            ship, side = body.get("ship") or "S1", body.get("side") or "long"
            book = fleet["ships"][ship]["book"]
            outer = book["long" if side == "long" else "short_v2"]["coils"][0]
            if outer.get("status") != "parked":
                mark_parked(book, side, 1)
            inner = spawn_nested(book, side, reason="demo parked")
            return 200, {"ok": True, "demo": True, "mode": "dry-run", "spawned": inner,
                         "note": f"spawned nested onion #{inner['id']} on {ship} {side}"}
        if action == "pause-nested":
            ship = body.get("ship") or "S1"
            pause_coil(fleet["ships"][ship]["book"], body.get("side") or "long", int(body.get("coil") or 2))
            return 200, {"ok": True, "demo": True, "paused": True, "mode": "dry-run",
                         "note": "inner coil paused (demo)"}
        if action == "plan-strcx":
            return 200, plan_strcx()
        if action in ("plan", "inspect"):
            return 200, plan_phase1() if action == "plan" else build_state()
        if action == "choose-path":
            path = body.get("path") or "vanguard"
            spec = path_spec(path)
            fleet["path"] = spec["id"]
            fleet["phase"] = spec["phase"]
            fleet.setdefault("onboarding", {})
            fleet["onboarding"].update({
                "path": spec["id"], "target_usd": spec["baseline_usd"],
                "deposited_usd": 0.0, "stage": "fund",
            })
            fleet["deployed"] = False
            fleet["balances"] = {}
            return 200, {"ok": True, "demo": True, "path": spec["id"],
                         "note": f"{spec['name']} selected. Fund ~${spec['baseline_usd']:.0f}, then Deploy Fleet."}
        if action in ("fund-check", "simulate-fund"):
            path = body.get("path") or fleet.get("path") or "vanguard"
            spec = path_spec(path)
            if action == "simulate-fund":
                fleet.setdefault("onboarding", {})["deposited_usd"] = spec["baseline_usd"]
                fleet["onboarding"]["path"] = spec["id"]
                per = spec["baseline_usd"] / spec["ships"]
                bals = {}
                names = [f"A{i:02d}" for i in range(1, 31)] if spec["id"] == "armada" else ["S1", "S2", "S3"]
                for n in names:
                    bals[n] = {"usd": per}
                fleet["balances"] = bals
            view = onboarding_view(fleet)
            return 200, {"ok": True, "demo": True, "onboarding": view,
                         "note": ("Dry-run funding recorded at the target. Click Deploy Fleet."
                                  if action == "simulate-fund" else view["funding"]["prompt"])}
        if action == "generate-wallets":
            path = body.get("path") or fleet.get("path") or "vanguard"
            try:
                out = generate_fleet_wallets(DATA, path)
            except WalletError as e:
                return 400, {"error": str(e)}
            fleet["keys_backed_up"] = False
            for row in out["ships"]:
                fleet.setdefault("ships", {}).setdefault(row["ship"], {})["address"] = row["address"]
            return 200, {"ok": True, "ships": out["ships"], "note": out["note"]}
        if action == "import-addresses":
            path = body.get("path") or fleet.get("path") or "vanguard"
            try:
                out = import_public_addresses(DATA, path, body.get("addresses") or {})
            except WalletError as e:
                return 400, {"error": str(e)}
            return 200, {"ok": True, "ships": out["ships"], "note": out["note"]}
        if action == "confirm-backup":
            if not body.get("confirmed"):
                return 400, {"error": "check I have backed up my wallet keys offline"}
            fleet["keys_backed_up"] = True
            return 200, {"ok": True, "keys_backed_up": True, "note": "Backup confirmed. Deploy Fleet can unlock after funding."}
        if action == "save-rpc":
            url = (body.get("rpc_url") or "").strip()
            fleet["rpc_url"] = url
            return 200, {"ok": True, "rpc": mask_rpc_url(url), "note": "RPC saved locally. Public Solana RPC remains the fallback."}
        if action == "deploy":
            path = body.get("path") or fleet.get("path") or "vanguard"
            spec = path_spec(path)
            deposited = float((fleet.get("onboarding") or {}).get("deposited_usd") or 0.0)
            if not fleet.get("keys_backed_up"):
                return 400, {"error": "Deploy Fleet locked: confirm you have backed up wallet keys offline"}
            guard = gas_guard(fleet.get("balances") or {})
            if guard["pause_new_layers"]:
                return 400, {"error": guard["banner"]}
            if deposited + 1e-12 < spec["baseline_usd"]:
                return 400, {"error": f"not funded: ${deposited:.2f} < ${spec['baseline_usd']:.0f} target"}
            alloc = allocate_capital(path, deposited)
            apply_allocation_to_fleet(fleet, alloc)
            fleet["tape"] = fleet.get("tape") or []
            for ship in fleet["ships"].values():
                book = ship["book"]
                book["long"]["coils"][0]["status"] = "open"
                book["long"]["coils"][0]["layers"] = [{"n": 1, "usd": ship["funding"]["long_usdc"] * 0.5 / 15.5 * 0.5, "px": 0.25, "status": "open"}]
                book["short_v2"]["coils"][0]["status"] = "open"
                book["short_v2"]["coils"][0]["layers"] = [{"n": 1, "usd": ship["funding"]["short_spot_usd"] * 0.5 / 15.5 * 0.5, "px": 0.25, "status": "open"}]
            return 200, {"ok": True, "demo": True, "deployed": True, "path": path,
                         "note": "Deploy Fleet allocated 50/50 ratios and activated coils. dry-run — no tx."}
        if action == "spawn-fleet":
            path = body.get("path") or fleet.get("path") or "vanguard"
            rec = horizontal_recommendation(path_spec(path)["baseline_usd"], path, int(fleet.get("fleet_id") or 1))
            return 200, {"ok": True, "demo": True, "horizontal": rec, "note": rec["note"]}
        if action == "backtest":
            try:
                return 200, run_backtest(body.get("regime") or "sideways", int(body.get("days") or 90), float(body.get("vol") or 1), body.get("path") or "vanguard", body.get("custom_usd"), strategy=body.get("strategy"))
            except StrategyError as e:
                return 400, {"error": str(e)}
        if action == "walk-forward":
            try:
                return 200, walk_forward(body.get("path") or "vanguard", body.get("custom_usd"), float(body.get("vol") or 1), strategy=body.get("strategy"))
            except StrategyError as e:
                return 400, {"error": str(e)}
        if action == "sim-step":
            try:
                return 200, live_step(body.get("state"), body.get("regime") or "sideways", float(body.get("vol") or 1), body.get("path") or "vanguard", body.get("custom_usd"), strategy=body.get("strategy"))
            except StrategyError as e:
                return 400, {"error": str(e)}
        if action == "compare":
            try:
                return 200, compare_strategies(body.get("regime") or "sideways", int(body.get("days") or 90), float(body.get("vol") or 1), body.get("path") or "vanguard", body.get("custom_usd"), body.get("strategy"))
            except StrategyError as e:
                return 400, {"error": str(e)}
        if action == "optimize-recent":
            try:
                return 200, optimize_recent_days(
                    body.get("regime") or "sideways",
                    int(body.get("days") or 90),
                    float(body.get("vol") or 1),
                    body.get("path") or "vanguard",
                    body.get("custom_usd"),
                    body.get("strategy"),
                )
            except StrategyError as e:
                return 400, {"error": str(e)}
        if action == "save-strategy":
            if body.get("confirm") != "SAVE":
                return 400, {"error": "save needs confirm=SAVE"}
            try:
                return 200, save_strategy_config(DATA, body.get("strategy") or {})
            except StrategyError as e:
                return 400, {"error": str(e)}
        return 400, {"error": "unknown action"}
    if action == "dry-run":
        fleet = load_fleet(DATA)
        out = [simulate_ship_cycle(DATA, name, float(body.get("price") or 0.25)) for name in fleet.get("ships") or {}]
        return 200, {"ok": True, "mode": "dry-run", "ships": out, "note": "dry-run cycle complete — no tx"}
    if action == "spawn-nested":
        ship, side = body.get("ship") or "S1", body.get("side") or "long"
        out = park_and_spawn(DATA, ship, side)
        out["ok"] = True
        out["note"] = f"spawned nested onion #{out['spawned']['id']} on {ship} {side}"
        return 200, out
    if action == "pause-nested":
        fleet = load_fleet(DATA)
        ship = body.get("ship") or "S1"
        pause_coil(fleet["ships"][ship]["book"], body.get("side") or "long", int(body.get("coil") or 2))
        save_fleet(DATA, fleet)
        return 200, {"ok": True, "paused": True, "mode": "dry-run", "note": "inner coil paused"}
    if action == "plan":
        return 200, plan_phase1()
    if action == "plan-strcx":
        return 200, plan_strcx()
    if action == "inspect":
        return 200, build_state()
    if action == "choose-path":
        fleet = load_fleet(DATA)
        spec = path_spec(body.get("path") or "vanguard")
        fleet["path"] = spec["id"]
        fleet["phase"] = spec["phase"]
        fleet["deployed"] = False
        fleet["balances"] = {}
        fleet.setdefault("onboarding", {})
        fleet["onboarding"].update({
            "path": spec["id"], "target_usd": spec["baseline_usd"],
            "deposited_usd": 0.0, "stage": "fund",
        })
        save_fleet(DATA, fleet)
        return 200, {"ok": True, "path": spec["id"],
                     "note": f"{spec['name']} selected. Fund ~${spec['baseline_usd']:.0f}, then Deploy Fleet."}
    if action == "fund-check":
        return 200, {"ok": True, "onboarding": onboarding_view(load_fleet(DATA)),
                     "note": onboarding_view(load_fleet(DATA))["funding"]["prompt"]}
    if action == "simulate-fund":
        fleet = load_fleet(DATA)
        spec = path_spec(body.get("path") or fleet.get("path") or "vanguard")
        fleet.setdefault("onboarding", {})
        fleet["onboarding"]["path"] = spec["id"]
        fleet["onboarding"]["deposited_usd"] = spec["baseline_usd"]
        fleet["onboarding"]["target_usd"] = spec["baseline_usd"]
        save_fleet(DATA, fleet)
        return 200, {"ok": True, "mode": "dry-run",
                     "note": "Dry-run funding recorded at the target. Click Deploy Fleet. No tx."}
    if action == "deploy":
        fleet = load_fleet(DATA)
        path = body.get("path") or fleet.get("path") or "vanguard"
        spec = path_spec(path)
        deposited = float((fleet.get("onboarding") or {}).get("deposited_usd") or 0.0)
        if not fleet.get("keys_backed_up"):
            return 400, {"error": "Deploy Fleet locked: confirm you have backed up wallet keys offline"}
        guard = gas_guard(fleet.get("balances") or {})
        if guard["pause_new_layers"]:
            return 400, {"error": guard["banner"]}
        if deposited + 1e-12 < spec["baseline_usd"]:
            return 400, {"error": f"not funded: ${deposited:.2f} < ${spec['baseline_usd']:.0f} target"}
        alloc = allocate_capital(path, deposited, fleet_id=int(fleet.get("fleet_id") or 1))
        apply_allocation_to_fleet(fleet, alloc)
        fleet["keys_backed_up"] = True
        save_fleet(DATA, fleet)
        activated = [simulate_ship_cycle(DATA, name, float(body.get("price") or 0.25)) for name in list(fleet["ships"])]
        return 200, {"ok": True, "mode": "dry-run", "deployed": True, "ships": len(activated),
                     "note": "Deploy Fleet allocated 50/50 ratios and activated coils. dry-run — no tx."}
    if action == "spawn-fleet":
        fleet = load_fleet(DATA)
        path = body.get("path") or fleet.get("path") or "vanguard"
        rec = horizontal_recommendation(path_spec(path)["baseline_usd"], path, int(fleet.get("fleet_id") or 1))
        return 200, {"ok": True, "horizontal": rec, "note": rec["note"]}
    if action == "generate-wallets":
        fleet = load_fleet(DATA)
        path = body.get("path") or fleet.get("path") or "vanguard"
        try:
            out = generate_fleet_wallets(DATA, path)
        except WalletError as e:
            return 400, {"error": str(e)}
        fleet["keys_backed_up"] = False
        for row in out["ships"]:
            if row["ship"] in (fleet.get("ships") or {}):
                fleet["ships"][row["ship"]]["address"] = row["address"]
        save_fleet(DATA, fleet)
        return 200, {"ok": True, "ships": out["ships"], "note": out["note"]}
    if action == "import-addresses":
        fleet = load_fleet(DATA)
        path = body.get("path") or fleet.get("path") or "vanguard"
        try:
            out = import_public_addresses(DATA, path, body.get("addresses") or {})
        except WalletError as e:
            return 400, {"error": str(e)}
        save_fleet(DATA, fleet)
        return 200, {"ok": True, "ships": out["ships"], "note": out["note"]}
    if action == "confirm-backup":
        if not body.get("confirmed"):
            return 400, {"error": "check I have backed up my wallet keys offline"}
        fleet = load_fleet(DATA)
        fleet["keys_backed_up"] = True
        save_fleet(DATA, fleet)
        return 200, {"ok": True, "keys_backed_up": True, "note": "Backup confirmed. Deploy Fleet can unlock after funding."}
    if action == "backtest":
        try:
            return 200, run_backtest(
                body.get("regime") or "sideways",
                int(body.get("days") or 90),
                float(body.get("vol") or 1),
                body.get("path") or "vanguard",
                body.get("custom_usd"),
                strategy=body.get("strategy"),
            )
        except StrategyError as e:
            return 400, {"error": str(e)}
    if action == "walk-forward":
        try:
            return 200, walk_forward(body.get("path") or "vanguard", body.get("custom_usd"), float(body.get("vol") or 1), strategy=body.get("strategy"))
        except StrategyError as e:
            return 400, {"error": str(e)}
    if action == "sim-step":
        try:
            return 200, live_step(
                body.get("state"),
                body.get("regime") or "sideways",
                float(body.get("vol") or 1),
                body.get("path") or "vanguard",
                body.get("custom_usd"),
                strategy=body.get("strategy"),
            )
        except StrategyError as e:
            return 400, {"error": str(e)}
    if action == "compare":
        try:
            return 200, compare_strategies(
                body.get("regime") or "sideways",
                int(body.get("days") or 90),
                float(body.get("vol") or 1),
                body.get("path") or "vanguard",
                body.get("custom_usd"),
                body.get("strategy"),
            )
        except StrategyError as e:
            return 400, {"error": str(e)}
    if action == "optimize-recent":
        try:
            return 200, optimize_recent_days(
                body.get("regime") or "sideways",
                int(body.get("days") or 90),
                float(body.get("vol") or 1),
                body.get("path") or "vanguard",
                body.get("custom_usd"),
                body.get("strategy"),
            )
        except StrategyError as e:
            return 400, {"error": str(e)}
    if action == "save-strategy":
        if body.get("confirm") != "SAVE":
            return 400, {"error": "save needs confirm=SAVE"}
        try:
            return 200, save_strategy_config(DATA, body.get("strategy") or {})
        except Exception as e:
            return 400, {"error": str(e)}
    if action == "save-rpc":
        fleet = load_fleet(DATA)
        url = (body.get("rpc_url") or "").strip()
        fleet["rpc_url"] = url
        save_fleet(DATA, fleet)
        cfg_path = DATA / "config.fleet.json"
        if cfg_path.exists():
            cfg = load_json(cfg_path, {}) or {}
            cfg["rpc_url"] = url
            cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        return 200, {"ok": True, "rpc": mask_rpc_url(url), "note": "RPC saved locally. Public Solana RPC remains the fallback."}
    return 400, {"error": "unknown action"}


class Handler(BaseHTTPRequestHandler):
    server_version = "FleetCC/2"

    def log_message(self, *a):
        pass

    def _host_ok(self):
        host = (self.headers.get("Host") or "").lower()
        origin = self.headers.get("Origin")
        allowed = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        if host not in allowed:
            return False
        if origin and origin.lower() not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            return False
        return True

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode("utf-8")
        self.send_response(code)
        for k, v in (
            ("Content-Type", ctype),
            ("Content-Length", str(len(data))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "no-referrer"),
            ("Content-Security-Policy", CSP),
        ):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _guard(self, api=False):
        path = urlparse(self.path).path
        if "keys" in path.lower() or ".." in path:
            self._send(403, {"error": "forbidden"})
            return None
        if not self._host_ok():
            self._send(403, {"error": "bad host/origin"})
            return None
        if api and not secrets.compare_digest(self.headers.get("X-Fleet-Token", ""), TOKEN):
            self._send(403, {"error": "bad token"})
            return None
        return path

    def do_GET(self):
        path = urlparse(self.path).path
        api = path.startswith("/api/")
        path = self._guard(api=api)
        if path is None:
            return
        if path in ("/", "/index.html"):
            html = (STATIC / "index.html").read_text(encoding="utf-8").replace("__FLEET_TOKEN__", TOKEN)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        static_map = {
            "/app.css": ("app.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "application/javascript; charset=utf-8"),
            "/logo.svg": ("../../assets/trinity-sailboat-logo.svg", "image/svg+xml"),
        }
        if path in static_map:
            rel, ctype = static_map[path]
            fp = (STATIC / rel).resolve() if not rel.startswith("../") else (HERE / rel).resolve()
            if path == "/logo.svg":
                fp = (BASE / "assets" / "trinity-sailboat-logo.svg").resolve()
            if not fp.exists():
                return self._send(404, {"error": "missing " + path})
            return self._send(200, fp.read_bytes(), ctype)
        if path in ("/Captains_Manual.pdf", "/docs/Captains_Manual.pdf"):
            pdf = BASE / "docs" / "Captains_Manual.pdf"
            if not pdf.exists():
                return self._send(404, {"error": "Captains_Manual.pdf not generated yet"})
            return self._send(200, pdf.read_bytes(), "application/pdf")
        if path == "/api/state":
            try:
                return self._send(200, build_state())
            except Exception as e:
                return self._send(500, {"error": f"{type(e).__name__}: {e}"[:300]})
        if path == "/api/wallet-backup":
            try:
                fleet = demo_fleet() if DEMO else load_fleet(DATA)
                bundle = backup_bundle(DATA, (fleet.get("onboarding") or {}).get("path") or "vanguard")
                raw = json.dumps(bundle, indent=2).encode("utf-8")
                self.send_response(200)
                for k, v in (
                    ("Content-Type", "application/json; charset=utf-8"),
                    ("Content-Length", str(len(raw))),
                    ("Content-Disposition", "attachment; filename=trinity-fleet-wallet-backup.json"),
                    ("Cache-Control", "no-store"),
                    ("X-Content-Type-Options", "nosniff"),
                    ("Content-Security-Policy", CSP),
                ):
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)
                return
            except WalletError as e:
                return self._send(400, {"error": str(e)})
        if path == "/favicon.ico":
            ico = BASE / "assets" / "trinity-sailboat-logo.ico"
            if ico.exists():
                return self._send(200, ico.read_bytes(), "image/x-icon")
            return self._send(204, b"")
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        path = self._guard(api=True)
        if path is None:
            return
        if path not in ("/api/action", "/api/wallet-reveal"):
            return self._send(404, {"error": "not found"})
        if (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
            return self._send(415, {"error": "json only"})
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 65536)) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad json"})
        if path == "/api/wallet-reveal":
            ship = (body.get("ship") or "").strip()
            try:
                secret = secret_base58(DATA, ship)
            except WalletError as e:
                return self._send(400, {"error": str(e)})
            return self._send(200, {
                "ship": ship,
                "secret_base58": secret,
                "hide_after_s": 30,
                "note": "Local only. Auto-hide after 30 seconds. Never paste this into chat.",
            })
        if body.get("action") == "live":
            return self._send(403, {"error": "LIVE refused from the Command Center. Dry-run stays ON."})
        try:
            with RUN_LOCK:
                code, out = do_action(body)
        except Exception as e:
            code, out = 500, {"error": f"{type(e).__name__}: {e}"[:300]}
        return self._send(code, out)


def make_server(port=8787, demo=False, base=None):
    global PORT, DEMO, DATA, TOKEN
    PORT = int(port)
    DEMO = bool(demo)
    DATA = Path(base) if base else BASE
    TOKEN = secrets.token_urlsafe(24)
    global DEMO_FLEET
    DEMO_FLEET = None
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    real_port = httpd.server_address[1]
    PORT = real_port
    return httpd, real_port, TOKEN


def main():
    global PORT, DEMO
    ap = argparse.ArgumentParser(description="Trinity Fleet Command Center (local only)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("FLEET_PORT", 8787)))
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    httpd, port, _token = make_server(port=args.port, demo=args.demo, base=BASE)
    url = f"http://127.0.0.1:{port}/"
    print(f"Trinity Fleet Command on {url}  (local only; dry-run default)")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
