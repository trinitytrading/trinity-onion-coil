"""Unlevered STRCx Tier-2 yield reserve, alongside the liquid USDC reserve.

STRCx mint Xs78JED6PFZxWc2wCEPspZW9kL3Se5J7L5TChKgsidH has 8 raw decimals (Token-2022).
This module never borrows, never loops leverage, and never invents a mint.
"""
from __future__ import annotations

from fleet.mints import STRCX, MintError, resolve_decimals
from fleet.sizing import raw_to_ui, ui_to_raw

DEFAULTS = {
    "enabled": True,
    "mint": STRCX,
    "symbol": "STRCx",
    "decimals": 8,
    "unlevered": True,
    "target_usd": 0.0,
    "address": "",
}


def verify_strcx(configured_decimals=None, rpc=None) -> dict:
    row = resolve_decimals(STRCX, configured_decimals if configured_decimals is not None else 8, rpc=rpc, require_verified=True)
    if row["decimals"] != 8:
        raise MintError(f"STRCx decimals must be 8, got {row['decimals']}")
    return row


def empty_reserve(cfg=None) -> dict:
    cfg = {**DEFAULTS, **(cfg or {})}
    if cfg.get("mint") and cfg["mint"] != STRCX:
        raise MintError("Tier-2 reserve mint must be the verified STRCx mint")
    if cfg.get("unlevered") is False:
        raise MintError("STRCx Tier-2 reserve is unlevered only")
    verify_strcx(cfg.get("decimals", 8))
    return {
        "symbol": "STRCx",
        "mint": STRCX,
        "decimals": 8,
        "unlevered": True,
        "raw": 0,
        "ui": 0.0,
        "usd": 0.0,
        "target_usd": float(cfg.get("target_usd") or 0.0),
        "address": cfg.get("address") or "",
        "enabled": bool(cfg.get("enabled", True)),
    }


def credit(reserve: dict, ui_amount: float, price_usd: float) -> dict:
    if ui_amount < 0:
        raise MintError("cannot credit a negative STRCx amount")
    raw = ui_to_raw(ui_amount, 8)
    reserve["raw"] = int(reserve.get("raw") or 0) + raw
    reserve["ui"] = raw_to_ui(reserve["raw"], 8)
    reserve["usd"] = round(reserve["ui"] * float(price_usd), 6)
    return reserve


def debit(reserve: dict, ui_amount: float, price_usd: float) -> dict:
    raw = ui_to_raw(ui_amount, 8)
    have = int(reserve.get("raw") or 0)
    if raw > have:
        raise MintError("STRCx debit exceeds reserve inventory")
    reserve["raw"] = have - raw
    reserve["ui"] = raw_to_ui(reserve["raw"], 8)
    reserve["usd"] = round(reserve["ui"] * float(price_usd), 6)
    return reserve


def simulate_allocate(liquid_usdc: float, strcx_usd: float, allocate_usd: float, strcx_px: float) -> dict:
    """Dry-run: move allocate_usd from liquid USDC into unlevered STRCx. No chain send."""
    if allocate_usd < 0:
        raise MintError("allocate_usd must be >= 0")
    if allocate_usd > liquid_usdc + 1e-12:
        raise MintError("not enough liquid USDC for the STRCx allocation")
    if strcx_px <= 0:
        raise MintError("STRCx price must be positive")
    ui = allocate_usd / strcx_px
    raw = ui_to_raw(ui, 8)
    return {
        "mode": "dry-run",
        "unlevered": True,
        "from_liquid_usdc": round(allocate_usd, 6),
        "liquid_usdc_after": round(liquid_usdc - allocate_usd, 6),
        "strcx_ui": raw_to_ui(raw, 8),
        "strcx_raw": raw,
        "strcx_usd_after": round(strcx_usd + raw_to_ui(raw, 8) * strcx_px, 6),
        "decimals": 8,
        "mint": STRCX,
        "note": "simulation only; dry-run never sends a transaction",
    }


def accounting(liquid_usdc: float, reserve: dict, strcx_px: float) -> dict:
    ui = raw_to_ui(int(reserve.get("raw") or 0), 8)
    usd = round(ui * float(strcx_px), 6)
    return {
        "liquid_usdc": round(float(liquid_usdc), 6),
        "strcx_ui": ui,
        "strcx_raw": int(reserve.get("raw") or 0),
        "strcx_decimals": 8,
        "strcx_usd": usd,
        "tier2_total_usd": round(float(liquid_usdc) + usd, 6),
        "unlevered": True,
        "mint": STRCX,
    }
