"""Nested self-healing onion coils, layers #2 through #9, inside the same wallet/symbol."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone

MAX_NEST = 9
MIN_INNER = 2


class NestedError(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def empty_coil(coil_id: int, side: str, parent=None, status: str = "flat") -> dict:
    if coil_id < 1 or coil_id > MAX_NEST:
        raise NestedError(f"coil id must be 1..{MAX_NEST}")
    if side not in ("long", "short_v2"):
        raise NestedError("side must be long or short_v2")
    return {
        "id": coil_id,
        "side": side,
        "parent": parent,
        "status": status,  # flat | open | parked | paused | taken
        "layers": [],
        "healed_usd": 0.0,
        "spawned_at": None,
        "paused": False,
    }


def empty_ship_book(ship: str, symbol: str, mint: str, decimals: int) -> dict:
    return {
        "ship": ship,
        "symbol": symbol,
        "mint": mint,
        "decimals": int(decimals),
        "long": {"coils": [empty_coil(1, "long")]},
        "short_v2": {"coils": [empty_coil(1, "short_v2")]},
    }


def coils_for(book: dict, side: str) -> list:
    key = "short_v2" if side in ("short", "short_v2") else "long"
    return book[key]["coils"]


def active_coil(book: dict, side: str):
    coils = coils_for(book, side)
    for c in reversed(coils):
        if c.get("status") in ("open", "parked") and not c.get("paused"):
            return c
    return None


def outer_coil(book: dict, side: str):
    coils = coils_for(book, side)
    return coils[0] if coils else None


def can_spawn(book: dict, side: str) -> tuple:
    coils = coils_for(book, side)
    if len(coils) >= MAX_NEST:
        return False, f"already at inner layer #{MAX_NEST}"
    outer = coils[0]
    if outer.get("status") not in ("parked", "open"):
        return False, "outer coil is not parked or stretched"
    if outer.get("status") == "open" and len(outer.get("layers") or []) < 1:
        return False, "outer coil has no layers to heal"
    nxt = len(coils) + 1
    if nxt < MIN_INNER:
        return False, "inner coils start at #2"
    return True, None


def spawn_nested(book: dict, side: str, reason: str = "outer parked") -> dict:
    """Spawn the next inner onion (#2..#9). Outer stays parked; inner harvests volatility."""
    ok, why = can_spawn(book, side)
    if not ok:
        raise NestedError(why)
    # Park the current deepest live coil so the new inner can run.
    live = active_coil(book, side) or coils_for(book, side)[-1]
    if live.get("status") == "open":
        live["status"] = "parked"
    nxt = len(coils_for(book, side)) + 1
    inner = empty_coil(nxt, "long" if side == "long" else "short_v2", parent=live["id"], status="open")
    inner["spawned_at"] = _now()
    inner["reason"] = reason
    coils_for(book, side).append(inner)
    return inner


def pause_coil(book: dict, side: str, coil_id: int) -> dict:
    for c in coils_for(book, side):
        if c["id"] == int(coil_id):
            c["paused"] = True
            c["status"] = "paused"
            return c
    raise NestedError(f"no coil #{coil_id} on {side}")


def resume_coil(book: dict, side: str, coil_id: int) -> dict:
    for c in coils_for(book, side):
        if c["id"] == int(coil_id):
            c["paused"] = False
            if c["status"] == "paused":
                c["status"] = "open" if c.get("layers") else "flat"
            return c
    raise NestedError(f"no coil #{coil_id} on {side}")


def apply_inner_profit(book: dict, side: str, coil_id: int, profit_usd: float) -> dict:
    """Feed realized inner profit back to heal the parent/outer position."""
    coils = {c["id"]: c for c in coils_for(book, side)}
    inner = coils.get(int(coil_id))
    if not inner:
        raise NestedError(f"no coil #{coil_id}")
    if inner["id"] < MIN_INNER:
        raise NestedError("only inner coils (#2-#9) heal an outer position")
    parent_id = inner.get("parent") or 1
    parent = coils.get(parent_id) or coils.get(1)
    profit = float(profit_usd)
    inner["healed_usd"] = round(float(inner.get("healed_usd") or 0) + max(profit, 0.0), 6)
    parent["healed_usd"] = round(float(parent.get("healed_usd") or 0) + max(profit, 0.0), 6)
    return {"inner": inner["id"], "parent": parent["id"], "profit_usd": round(profit, 6),
            "parent_healed_usd": parent["healed_usd"]}


def inspect_book(book: dict) -> dict:
    def pack(side):
        rows = []
        for c in coils_for(book, side):
            rows.append({
                "id": c["id"],
                "label": f"#{c['id']}",
                "status": c["status"],
                "paused": bool(c.get("paused")),
                "layers": len(c.get("layers") or []),
                "parent": c.get("parent"),
                "healed_usd": c.get("healed_usd") or 0.0,
            })
        return rows
    return {"ship": book.get("ship"), "symbol": book.get("symbol"), "long": pack("long"), "short_v2": pack("short_v2")}


def mark_parked(book: dict, side: str, coil_id: int = 1) -> dict:
    for c in coils_for(book, side):
        if c["id"] == int(coil_id):
            c["status"] = "parked"
            return c
    raise NestedError(f"no coil #{coil_id}")


def clone_book(book: dict) -> dict:
    return deepcopy(book)
