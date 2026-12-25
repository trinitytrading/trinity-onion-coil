"""50/50 ship funding: USDC for Long layers + spot inventory so short_v2 can sell to open."""
from __future__ import annotations

from fleet.ladder import TAKE_GROSS_PCT, TAKE_NET_PCT, ladder_plan
from fleet.mints import JUP, STRCX, USDC, resolve_decimals

PHASE1_SHIPS = 3
PHASE2_SHIPS = 30
DEFAULT_LONG_USDC = 3.0
DEFAULT_SHORT_SPOT_USD = 3.0
DEFAULT_SOL_GAS = 0.02
PHASE1_TOTAL_USD = 18.0  # 3 ships × (~$3 USDC + ~$3 spot)


def ship_funding(
    long_usdc: float = DEFAULT_LONG_USDC,
    short_spot_usd: float = DEFAULT_SHORT_SPOT_USD,
    sol_gas: float = DEFAULT_SOL_GAS,
    symbol: str = "JUP",
    mint: str = JUP,
    price: float = 0.25,
) -> dict:
    """Each ship needs USDC AND spot token. USDC alone cannot sell to open."""
    if long_usdc <= 0 or short_spot_usd <= 0:
        raise ValueError("50/50 funding needs positive USDC and positive spot inventory")
    dec = resolve_decimals(mint, require_verified=False)
    token_qty = short_spot_usd / float(price) if price else None
    long_ladder = ladder_plan(long_usdc, price)
    short_ladder = ladder_plan(short_spot_usd, price)
    total_usd = long_usdc + short_spot_usd
    return {
        "symbol": symbol,
        "mint": mint,
        "decimals": dec["decimals"],
        "decimals_source": dec["source"],
        "price": price,
        "long": {
            "side": "Long coil",
            "fund_usdc": round(long_usdc, 6),
            "opens_with": "buy token with USDC",
            "takes_with": "sell to close",
            "take_gross_pct": TAKE_GROSS_PCT,
            "take_net_pct": TAKE_NET_PCT,
            "ladder": long_ladder,
        },
        "short_v2": {
            "side": "Short short_v2 coil",
            "fund_spot_usd": round(short_spot_usd, 6),
            "fund_spot_tokens": None if token_qty is None else round(token_qty, 8),
            "opens_with": "sell to open",
            "closes_with": "buy to close",
            "why_spot": "USDC alone cannot sell to open; the ship must already hold spot inventory",
            "take_gross_pct": TAKE_GROSS_PCT,
            "take_net_pct": TAKE_NET_PCT,
            "ladder": short_ladder,
        },
        "gas": {"sol": sol_gas, "note": "small SOL reserve for fees; not part of the 50/50 trading split"},
        "split": "50/50",
        "trading_usd": round(total_usd, 6),
        "checklist": [
            f"Fund ~${long_usdc:.2f} USDC for Long layers (mint {USDC}, 6 decimals)",
            f"Fund ~${short_spot_usd:.2f} spot {symbol} so short_v2 can sell to open immediately",
            f"Keep ~{sol_gas} SOL for gas",
            "Leave dry-run ON until you type LIVE",
            f"Confirm {symbol} mint {mint} decimals = {dec['decimals']} (never assume 9)",
        ],
    }


def phase1_vanguard(price: float = 0.25) -> dict:
    ships = []
    for i in range(1, PHASE1_SHIPS + 1):
        ships.append({"name": f"S{i}", **ship_funding(price=price)})
    total = sum(s["trading_usd"] for s in ships)
    return {
        "phase": 1,
        "name": "3-Ship Vanguard",
        "symbol": "JUP",
        "mint": JUP,
        "ships": ships,
        "ship_count": PHASE1_SHIPS,
        "trading_usd_total": round(total, 6),
        "target_total_usd": PHASE1_TOTAL_USD,
        "note": "Phase 1 is three JUP ships, about $18 trading capital plus SOL gas. Dry-run stays ON.",
    }


def phase2_armada_scaffold(symbols=None) -> dict:
    """Config-driven 30-ship scaffold. Unverified mints are refused, never invented."""
    symbols = symbols or [{"symbol": "JUP", "mint": JUP, "decimals": 6}]
    verified = []
    refused = []
    for row in symbols:
        mint = row.get("mint") or ""
        try:
            dec = resolve_decimals(mint, row.get("decimals"), require_verified=True)
            verified.append({**row, "decimals": dec["decimals"], "verified": True, "source": dec["source"]})
        except Exception as e:
            refused.append({"symbol": row.get("symbol"), "mint": mint, "reason": str(e)})
    ships = []
    if verified:
        for i in range(1, PHASE2_SHIPS + 1):
            spec = verified[(i - 1) % len(verified)]
            ships.append({
                "name": f"A{i:02d}",
                "symbol": spec["symbol"],
                "mint": spec["mint"],
                "decimals": spec["decimals"],
                "funding": "50/50 USDC + spot",
                "enabled": False,  # scaffold only until the captain enables a verified mint
            })
    return {
        "phase": 2,
        "name": "30-Ship Armada",
        "ship_count": PHASE2_SHIPS,
        "verified_symbols": verified,
        "refused_symbols": refused,
        "ships": ships,
        "gate": "explicit mint/decimal verification; unverified mints are never invented",
        "reserve_tier2": {"symbol": "STRCx", "mint": STRCX, "decimals": 8, "unlevered": True},
    }
