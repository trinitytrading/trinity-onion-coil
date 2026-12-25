"""Two-sided dry-run engine: every ship runs a Long coil and a short_v2 coil together."""
from __future__ import annotations

from fleet.ladder import (
    TAKE_GROSS_PCT,
    layer_sizes,
    long_add_prices,
    long_take_price,
    short_add_prices,
    short_close_price,
    unit_from_budget,
)
from fleet.nested import NestedError, mark_parked, spawn_nested
from fleet.rpc import GAS_FLOOR_SOL, gas_guard
from fleet.sizing import cost_slippage_guard, sell_raw_amount
from fleet.state import load_fleet, record_tape, save_fleet


def _open_layer(coil, n, usd, px, tokens, kind):
    coil.setdefault("layers", []).append({
        "n": n, "usd": round(usd, 6), "px": round(px, 8), "tokens": round(tokens, 8),
        "kind": kind, "status": "open",
    })
    coil["status"] = "open"


def simulate_ship_cycle(base, ship_name: str, price: float, mode: str = "dry-run") -> dict:
    """One dry-run pass for a ship: maybe open long + short_v2 starters. Never sends."""
    if mode != "dry-run":
        raise RuntimeError("engine.simulate_ship_cycle is dry-run only")
    fleet = load_fleet(base)
    ship = fleet["ships"][ship_name]
    book = ship["book"]
    mint, dec = ship["mint"], int(ship["decimals"])
    long_budget = float(ship["funding"]["long_usdc"])
    short_budget = float(ship["funding"]["short_spot_usd"])
    unit_l = unit_from_budget(long_budget)
    unit_s = unit_from_budget(short_budget)
    sizes_l, sizes_s = layer_sizes(unit_l), layer_sizes(unit_s)
    actions = []

    long_c = book["long"]["coils"][-1]
    short_c = book["short_v2"]["coils"][-1]
    guard_gas = gas_guard({ship_name: (fleet.get("balances") or {}).get(ship_name) or {}})
    if guard_gas["pause_new_layers"]:
        save_fleet(base, fleet)
        return {
            "mode": "dry-run", "ship": ship_name, "price": price, "actions": [],
            "paused_new_layers": True, "gas_guard": guard_gas, "sent": False,
            "note": guard_gas["banner"],
        }

    if long_c["status"] in ("flat",) or (long_c["status"] == "open" and not long_c.get("layers")):
        usd = sizes_l[0]
        tokens = usd / price
        _open_layer(long_c, 1, usd, price, tokens, "long_buy")
        actions.append({"kind": "long_starter", "side": "buy", "usd": usd, "tokens": tokens})

    if short_c["status"] in ("flat",) or (short_c["status"] == "open" and not short_c.get("layers")):
        usd = sizes_s[0]
        tokens = usd / price
        raw = sell_raw_amount(tokens, mint, dec)
        _open_layer(short_c, 1, usd, price, tokens, "sell_to_open")
        actions.append({"kind": "short_sell_to_open", "side": "sell to open", "usd": usd, "tokens": tokens, "raw": raw})

    # Mark parked when the outer long is open but price is inside the band (demo heal path).
    if long_c["status"] == "open" and len(long_c.get("layers") or []) >= 1:
        take = long_take_price(price, TAKE_GROSS_PCT)
        long_c["take_line"] = round(take, 8)
        long_c["add_prices"] = [round(p, 8) for p in long_add_prices(price)]
    if short_c["status"] == "open" and len(short_c.get("layers") or []) >= 1:
        short_c["buy_to_close"] = round(short_close_price(price, TAKE_GROSS_PCT), 8)
        short_c["add_prices"] = [round(p, 8) for p in short_add_prices(price)]

    guard = cost_slippage_guard(price, price, "buy")
    save_fleet(base, fleet)
    return {
        "mode": "dry-run",
        "ship": ship_name,
        "price": price,
        "actions": actions,
        "cost_guard": guard,
        "long_status": long_c["status"],
        "short_status": short_c["status"],
        "sent": False,
    }


def park_and_spawn(base, ship_name: str, side: str = "long") -> dict:
    fleet = load_fleet(base)
    book = fleet["ships"][ship_name]["book"]
    mark_parked(book, side, 1)
    inner = spawn_nested(book, side, reason="outer parked")
    save_fleet(base, fleet)
    return {"mode": "dry-run", "ship": ship_name, "side": side, "spawned": inner, "sent": False}


def close_demo_take(base, ship_name: str, side: str, profit: float, fee: float) -> dict:
    """Record a dry-run close on the tape. No signature."""
    kind = "sell to close" if side == "long" else "buy to close"
    row = {
        "mode": "dry-run",
        "ship": ship_name,
        "symbol": load_fleet(base)["ships"][ship_name]["symbol"],
        "side": kind,
        "profit_usd": round(profit, 6),
        "fee_usd": round(fee, 6),
        "sig": None,
        "solscan": "dry-run — no tx",
    }
    record_tape(base, row)
    return row
