"""Dry-run planner: funding checklists, mint gates, nested inspect. Never sends."""
from __future__ import annotations

from fleet.allocator import allocate_capital, armada_unlock, funding_prompt, horizontal_recommendation
from fleet.funding import phase1_vanguard, phase2_armada_scaffold, ship_funding
from fleet.mints import JUP, STRCX, resolve_decimals
from fleet.nested import inspect_book
from fleet.sizing import assert_no_thousand_x_drift, cost_slippage_guard
from fleet.strcx import accounting, simulate_allocate, verify_strcx


def plan_ship(symbol="JUP", mint=JUP, price=0.25, long_usdc=3.0, short_spot_usd=3.0) -> dict:
    dec = resolve_decimals(mint, require_verified=True)
    funding = ship_funding(long_usdc=long_usdc, short_spot_usd=short_spot_usd, symbol=symbol, mint=mint, price=price)
    guard = cost_slippage_guard(price * 1.0004, price, "buy", max_slippage_bps=50, fee_bps=10)
    return {
        "mode": "dry-run",
        "symbol": symbol,
        "mint": mint,
        "decimals": dec["decimals"],
        "funding": funding,
        "cost_guard_sample": guard,
        "live": False,
        "note": "Planner is dry-run only. --live refuses unless unlocked and confirmed.",
    }


def plan_phase1(price=0.25) -> dict:
    assert_no_thousand_x_drift(1.0)
    v = phase1_vanguard(price=price)
    v["mode"] = "dry-run"
    v["strcx"] = verify_strcx(8)
    return v


def plan_phase2(symbols=None) -> dict:
    sc = phase2_armada_scaffold(symbols)
    sc["mode"] = "dry-run"
    return sc


def plan_strcx(liquid_usdc=6.0, allocate_usd=1.0, strcx_px=100.0, held_usd=0.0) -> dict:
    verify_strcx(8)
    sim = simulate_allocate(liquid_usdc, held_usd, allocate_usd, strcx_px)
    books = accounting(sim["liquid_usdc_after"], {"raw": sim["strcx_raw"]}, strcx_px)
    return {"mode": "dry-run", "simulation": sim, "accounting": books, "mint": STRCX, "decimals": 8}


def plan_onboard(path="vanguard", deposited_usd=0.0, price=0.25, addresses=None, balances=None) -> dict:
    alloc = allocate_capital(path=path, deposited_usd=deposited_usd or path_baseline(path), price=price)
    # Show the target allocation even before funds arrive; deposited_usd tracks the live check.
    shown = allocate_capital(path=path, deposited_usd=max(float(deposited_usd), 0.0) or alloc["baseline_usd"], price=price)
    shown["deposited_usd"] = round(float(deposited_usd), 6)
    shown["funded"] = float(deposited_usd) + 1e-12 >= shown["baseline_usd"]
    shown["shortfall_usd"] = round(max(shown["baseline_usd"] - float(deposited_usd), 0.0), 6)
    prompt = funding_prompt(shown, addresses or [], balances or {})
    return {
        "mode": "dry-run",
        "stage": "deploy" if shown["funded"] else "fund",
        "allocation": shown,
        "funding": prompt,
        "unlock": armada_unlock(0.0, shown["baseline_usd"], path),
        "horizontal": horizontal_recommendation(0.0, path, 1),
        "note": "Dry-run onboarding. Deploy Fleet allocates ratios and activates coils without sending.",
    }


def path_baseline(path="vanguard") -> float:
    from fleet.allocator import path_spec
    return path_spec(path)["baseline_usd"]


def inspect_nested(fleet: dict) -> dict:
    out = {}
    for name, ship in (fleet.get("ships") or {}).items():
        out[name] = inspect_book(ship.get("book") or {})
    return out
