"""Fund → Deploy → Auto-Allocate allocator.

Launch paths:
  - Recommended starter: ~$20 3-Ship Vanguard
  - Direct: ~$90 30-Ship Armada

If a deposit exceeds the path baseline, every ship and geometric layer scales
proportionally so 50/50 USDC+spot, SOL gas, and optional STRCx ratios stay exact.
Additional capital after a fleet is live should spawn another fleet (horizontal
clone) rather than crowding more ships into one fleet.
"""
from __future__ import annotations

from fleet.funding import DEFAULT_SOL_GAS, ship_funding
from fleet.ladder import ladder_plan
from fleet.mints import JUP, STRCX
from fleet.nested import empty_ship_book

VANGUARD_BASELINE_USD = 20.0
ARMADA_BASELINE_USD = 90.0
VANGUARD_SHIPS = 3
ARMADA_SHIPS = 30
UNLOCK_REALIZED_PCT = 1.0
# Of each path baseline: trading capital vs optional STRCx / liquid buffer.
VANGUARD_TRADING_USD = 18.0
VANGUARD_BUFFER_USD = 2.0
ARMADA_TRADING_USD = 90.0
ARMADA_BUFFER_USD = 0.0

PATHS = {
    "vanguard": {
        "id": "vanguard",
        "name": "3-Ship Vanguard",
        "phase": 1,
        "ships": VANGUARD_SHIPS,
        "baseline_usd": VANGUARD_BASELINE_USD,
        "trading_usd": VANGUARD_TRADING_USD,
        "buffer_usd": VANGUARD_BUFFER_USD,
        "ship_prefix": "S",
        "recommended": True,
        "note": "Recommended starter. Fund ~$20, deploy, then unlock the Armada after +1% realized profit.",
    },
    "armada": {
        "id": "armada",
        "name": "30-Ship Armada",
        "phase": 2,
        "ships": ARMADA_SHIPS,
        "baseline_usd": ARMADA_BASELINE_USD,
        "trading_usd": ARMADA_TRADING_USD,
        "buffer_usd": ARMADA_BUFFER_USD,
        "ship_prefix": "A",
        "recommended": False,
        "note": "Direct Armada path. Fund ~$90 to deploy 30 ships immediately.",
    },
}


class AllocatorError(ValueError):
    pass


def path_spec(path: str) -> dict:
    key = (path or "vanguard").strip().lower()
    if key in ("phase1", "starter", "3", "3-ship"):
        key = "vanguard"
    if key in ("phase2", "30", "30-ship"):
        key = "armada"
    if key not in PATHS:
        raise AllocatorError("path must be vanguard (~$20) or armada (~$90)")
    return dict(PATHS[key])


def scale_factor(deposited_usd: float, baseline_usd: float) -> float:
    if baseline_usd <= 0:
        raise AllocatorError("baseline_usd must be positive")
    dep = float(deposited_usd)
    if dep <= 0:
        return 0.0
    if dep <= baseline_usd + 1e-12:
        return 1.0 if dep + 1e-12 >= baseline_usd else dep / baseline_usd
    return dep / baseline_usd


def ship_name(path: str, index: int, fleet_id: int = 1) -> str:
    spec = path_spec(path)
    if spec["id"] == "vanguard":
        base = f"S{index}"
    else:
        base = f"A{index:02d}"
    return base if fleet_id <= 1 else f"F{fleet_id}-{base}"


def allocate_capital(
    path: str = "vanguard",
    deposited_usd: float = VANGUARD_BASELINE_USD,
    price: float = 0.25,
    strcx_usd: float | None = None,
    fleet_id: int = 1,
    sol_gas: float = DEFAULT_SOL_GAS,
) -> dict:
    """Split deposited USD into exact strategy ratios. Scales up when deposit > baseline."""
    spec = path_spec(path)
    deposited = float(deposited_usd)
    if deposited < 0:
        raise AllocatorError("deposited_usd must be >= 0")
    baseline = spec["baseline_usd"]
    funded = deposited + 1e-12 >= baseline
    scale = 1.0 if deposited <= 0 else (deposited / baseline)
    # Below baseline: still show the target ratios, but mark underfunded.
    if deposited + 1e-12 < baseline:
        scale = 1.0
    trading = spec["trading_usd"] * (deposited / baseline if deposited > baseline else 1.0)
    buffer = spec["buffer_usd"] * (deposited / baseline if deposited > baseline else 1.0)
    if deposited > baseline:
        trading = spec["trading_usd"] * scale
        buffer = deposited - trading
    elif deposited + 1e-12 >= baseline:
        trading = spec["trading_usd"]
        buffer = max(spec["buffer_usd"], deposited - trading)
    else:
        trading = spec["trading_usd"]
        buffer = spec["buffer_usd"]

    n = spec["ships"]
    per_ship_trading = trading / n
    long_usdc = per_ship_trading / 2.0
    short_spot = per_ship_trading / 2.0
    want_strcx = spec["buffer_usd"] if strcx_usd is None else float(strcx_usd)
    if deposited > baseline and strcx_usd is None:
        want_strcx = buffer
    strcx_alloc = min(max(want_strcx, 0.0), max(buffer, 0.0) if deposited + 1e-12 >= baseline else want_strcx)
    liquid = max(buffer - strcx_alloc, 0.0) if deposited + 1e-12 >= baseline else 0.0

    ships = []
    for i in range(1, n + 1):
        name = ship_name(spec["id"], i, fleet_id)
        fund = ship_funding(
            long_usdc=long_usdc,
            short_spot_usd=short_spot,
            sol_gas=sol_gas,
            price=price,
        )
        ships.append({
            "name": name,
            "fleet_id": fleet_id,
            "symbol": "JUP",
            "mint": JUP,
            "decimals": 6,
            "long_usdc": round(long_usdc, 6),
            "short_spot_usd": round(short_spot, 6),
            "sol_gas": sol_gas,
            "split": "50/50",
            "ladder_long": ladder_plan(long_usdc, price),
            "ladder_short": ladder_plan(short_spot, price),
            "funding": fund,
        })

    scaled = deposited > baseline + 1e-9
    return {
        "mode": "dry-run",
        "path": spec["id"],
        "path_name": spec["name"],
        "phase": spec["phase"],
        "fleet_id": fleet_id,
        "recommended": spec["recommended"],
        "baseline_usd": baseline,
        "target_usd": round(baseline if deposited <= baseline else deposited, 6),
        "deposited_usd": round(deposited, 6),
        "funded": funded,
        "shortfall_usd": round(max(baseline - deposited, 0.0), 6),
        "scale": round(deposited / baseline, 8) if deposited > 0 else 0.0,
        "scaled_proportionally": scaled,
        "ship_count": n,
        "per_ship_trading_usd": round(per_ship_trading, 6),
        "long_usdc_per_ship": round(long_usdc, 6),
        "short_spot_per_ship": round(short_spot, 6),
        "trading_usd": round(trading, 6),
        "sol_gas_per_ship": sol_gas,
        "strcx_usd": round(strcx_alloc if deposited + 1e-12 >= baseline else 0.0, 6),
        "liquid_usdc_buffer": round(liquid, 6),
        "strcx_mint": STRCX,
        "strcx_decimals": 8,
        "ships": ships,
        "ratios": {
            "split": "50/50",
            "long_share": 0.5,
            "short_share": 0.5,
            "ladder": "0.5x → 1x → 2x → 4x → 8x",
            "span_pct": 15,
        },
        "horizontal_rule": (
            "Additional capital should spawn additional fleets (Fleet #2, Fleet #3, …) "
            "rather than crowding more into one fleet. If a deposit into this fleet "
            f"exceeds the ${baseline:.0f} baseline, every ship and geometric layer scales "
            "proportionally so the ratios stay exact."
        ),
        "note": spec["note"],
    }


def funding_prompt(allocation: dict, addresses: list, balances: dict | None = None) -> dict:
    """CLI/agent/UI summary: addresses, target, live (or observed) balances."""
    balances = balances or {}
    rows = []
    funded_n = 0
    for addr in addresses:
        name = addr.get("name") or addr.get("ship")
        address = addr.get("address") or ""
        target = float(addr.get("target_usd") or allocation["baseline_usd"] / max(allocation["ship_count"], 1))
        bal = balances.get(name) or {}
        live = bal.get("usd")
        if live is None:
            live = float(bal.get("usdc") or 0) + float(bal.get("token_usd") or 0)
        ok = bool(address) and float(live or 0) + 1e-12 >= target
        if ok:
            funded_n += 1
        rows.append({
            "ship": name,
            "address": address or None,
            "address_set": bool(address),
            "target_usd": round(target, 6),
            "live_usd": None if live is None else round(float(live), 6),
            "funded": ok,
            "prompt": (
                f"Fund {name} at {address} with ~${target:.2f} (50/50 USDC + spot + SOL gas)."
                if address else
                f"Set the public address for {name} in config.fleet.json, then fund ~${target:.2f}."
            ),
        })
    total_live = sum(float(r["live_usd"] or 0) for r in rows)
    if rows:
        ready = funded_n == len(rows) and total_live + 1e-12 >= allocation["baseline_usd"]
    else:
        ready = bool(allocation.get("funded"))
    return {
        "path": allocation["path"],
        "path_name": allocation["path_name"],
        "target_usd": allocation["baseline_usd"],
        "deposited_usd": allocation["deposited_usd"],
        "live_total_usd": round(total_live, 6),
        "shortfall_usd": round(max(allocation["baseline_usd"] - total_live, 0.0), 6),
        "funded": bool(ready),
        "ships": rows,
        "prompt": (
            "Wallets look funded. Click Deploy Fleet to allocate 50/50 USDC + spot, SOL gas, and optional STRCx."
            if ready else
            f"Fund the wallet(s) to the ${allocation['baseline_usd']:.0f} target, then click Deploy Fleet."
        ),
        "deploy_ready": bool(ready),
    }


def realized_profit_usd(tape: list) -> float:
    tot = 0.0
    for row in tape or []:
        if row.get("profit_usd") is not None:
            tot += float(row["profit_usd"])
    return round(tot, 6)


def armada_unlock(realized_usd: float, capital_usd: float, path: str = "vanguard") -> dict:
    spec = path_spec(path)
    capital = float(capital_usd) if capital_usd else spec["baseline_usd"]
    pct = (float(realized_usd) / capital * 100.0) if capital else 0.0
    unlocked = spec["id"] == "vanguard" and pct + 1e-12 >= UNLOCK_REALIZED_PCT
    return {
        "path": spec["id"],
        "realized_usd": round(float(realized_usd), 6),
        "capital_usd": round(capital, 6),
        "realized_pct": round(pct, 6),
        "unlock_pct": UNLOCK_REALIZED_PCT,
        "armada_recommended": unlocked,
        "banner": (
            "Vanguard cleared +1% realized profit. You can launch the 30-Ship Armada (~$90) whenever you are ready."
            if unlocked else None
        ),
    }


def horizontal_recommendation(extra_usd: float, path: str = "vanguard", fleet_count: int = 1) -> dict:
    spec = path_spec(path)
    extra = float(extra_usd)
    baseline = spec["baseline_usd"]
    clones = int(extra // baseline) if extra >= baseline else 0
    return {
        "prefer_horizontal": True,
        "extra_usd": round(extra, 6),
        "baseline_usd": baseline,
        "next_fleet_id": fleet_count + 1,
        "fleets_affordable": clones,
        "recommend_spawn": extra + 1e-12 >= baseline,
        "note": (
            f"Additional capital should spawn Fleet #{fleet_count + 1} "
            f"(another {spec['name']} at ~${baseline:.0f}) rather than crowding more into Fleet #{fleet_count}."
            if extra + 1e-12 >= baseline else
            "Keep extra below one baseline on this fleet, or save until you can spawn the next fleet."
        ),
        "proportional_if_kept": extra > 0,
    }


def apply_allocation_to_fleet(fleet: dict, allocation: dict, addresses: dict | None = None) -> dict:
    """Write allocated ships into fleet state and mark coils ready to activate. Dry-run only."""
    addresses = addresses or {}
    ships = {}
    for row in allocation["ships"]:
        name = row["name"]
        ships[name] = {
            "name": name,
            "fleet_id": allocation["fleet_id"],
            "symbol": "JUP",
            "mint": JUP,
            "decimals": 6,
            "address": addresses.get(name) or (fleet.get("ships") or {}).get(name, {}).get("address") or "",
            "enabled": True,
            "funding": {
                "long_usdc": row["long_usdc"],
                "short_spot_usd": row["short_spot_usd"],
                "sol_gas": row["sol_gas"],
                "split": "50/50",
                "scale": allocation["scale"],
            },
            "book": empty_ship_book(name, "JUP", JUP, 6),
        }
    fleet["ships"] = ships
    fleet["phase"] = allocation["phase"]
    fleet["path"] = allocation["path"]
    fleet["fleet_id"] = allocation["fleet_id"]
    fleet["baseline_usd"] = allocation["baseline_usd"]
    fleet["deployed"] = True
    fleet["scale"] = allocation["scale"]
    fleet["mode"] = "dry-run"
    fleet["live"] = False
    fleet.setdefault("reserves", {})
    fleet["reserves"]["usdc_liquid"] = {"usd": allocation["liquid_usdc_buffer"], "mint_decimals": 6}
    strcx = fleet["reserves"].get("strcx") or {}
    strcx["target_usd"] = allocation["strcx_usd"]
    strcx["usd"] = allocation["strcx_usd"]
    fleet["reserves"]["strcx"] = strcx
    fleet.setdefault("fleets", [])
    rec = {
        "id": allocation["fleet_id"],
        "path": allocation["path"],
        "baseline_usd": allocation["baseline_usd"],
        "deposited_usd": allocation["deposited_usd"],
        "scale": allocation["scale"],
        "ship_count": allocation["ship_count"],
    }
    fleet["fleets"] = [f for f in fleet["fleets"] if f.get("id") != allocation["fleet_id"]] + [rec]
    fleet["onboarding"] = {
        "stage": "deployed",
        "path": allocation["path"],
        "target_usd": allocation["baseline_usd"],
        "deposited_usd": allocation["deposited_usd"],
    }
    return fleet


def clone_horizontal_fleet(path: str, deposited_usd: float, fleet_id: int, price: float = 0.25) -> dict:
    return allocate_capital(path=path, deposited_usd=deposited_usd, price=price, fleet_id=fleet_id)
