#!/usr/bin/env python3
"""100-Fleet Harbor Multi-Fleet Coordinator and 50/50 Shannon's Demon Treasury Engine.

Self-contained Python 3 CLI for the public Solana onion / multi-fleet Harbor strategy.
Default Shipyard mode is ship_by_ship: launch $3 hulls one-by-one. After the
original 3 founding scouts (F1-F3), each fleet uses 1 consolidated Solana wallet.
Long coils take profit with sell to close. short_v2 coils enter with sell to open
and exit with buy to close, using 100% pre-purchased spot inventory already owned
in the Solana wallet (zero margin, zero perps, zero liquidation, zero funding fees).

  python3 fleet-coordinator/fleet_coordinator.py --self-test
  python3 fleet-coordinator/fleet_coordinator.py --once
  python3 fleet-coordinator/fleet_coordinator.py --once --config fleet-coordinator/coordinator_config.example.json

Dry-run is the default. execute_swaps stays false. This file never reads keypair,
secret, private, or .env files, never prints secrets, and never sends a swap.

Not financial advice.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE / "coordinator_config.example.json"

STRCX_MINT = "Xs78JED6PFZxWc2wCEPspZW9kL3Se5J7L5TChKgsidH"
JLUSDC_MINT = "9BEcn9aPEmhSPbPQeFGjidRiEKki46fVQDyPpSQXPA2D"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

MAX_FLEETS = 100
HARBOR_ARMOR_FIRST_BERTH = 91
FOUNDER_FUNDED_FLEETS = 2
FLEET_UNIT_COST_USD = 110.0
SHIPYARD_OFF_THE_TOP_PCT = 0.10
DEFAULT_DEPLOYMENT_MODE = "ship_by_ship"
HULL_UNIT_USD = 3.0
ATA_RENT_BUFFER_USD = 0.35
ATA_RENT_SOL_PER_MINT = 0.00204
HULLS_PER_FLEET = 33
SWEEP_CHUNK_USD = 3.0
JLUSDC_PARK_CHUNK_USD = 1.50
CONSOLIDATED_WALLET_NOTE = (
    "After the original 3 founding scouts (F1-F3), each fleet uses "
    "1 consolidated Solana wallet. sell to open / buy to close run off "
    "100% pre-purchased spot inventory already owned in the Solana wallet "
    "(zero margin, zero perps, zero liquidation, zero funding fees)."
)
SCOUT_COUNT = 3
SCOUT_BUDGET_USD = 20.0
MAIN_VESSEL_COUNT = 30
MAIN_BUDGET_USD = 90.0
BATON_COOLDOWN_MINUTES = 15
BATON_MIN_DRAWDOWN_MARGIN_PCT = 0.25
SHANNON_MIN_MOVE_USD = 1.50
SHANNON_AVERAGE_DOWN_BELOW = 95.0
SHANNON_HOLD_HIGH = 99.0
TARGET_STRCX_PCT = 0.50
TARGET_JLUSDC_PCT = 0.50

UNSAFE_FILENAME_MARKERS = ("keypair", "secret", "private", ".env")


def _assert_safe_read_path(path) -> Path:
    """Refuse any filename containing keypair, secret, private, or .env."""
    p = Path(path)
    filename = p.name.lower()
    for marker in UNSAFE_FILENAME_MARKERS:
        if marker in filename:
            raise PermissionError(
                f"refusing to read unsafe filename containing {marker!r}: {p.name}"
            )
    text = str(p)
    if len(text) >= 2 and text[1] == ":" and text[0].isalpha():
        raise PermissionError("refusing to read a drive-letter path; use a relative path")
    return p


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(value: Any) -> Optional[datetime]:
    if value in (None, "", False):
        return None
    if isinstance(value, datetime):
        ts = value
    else:
        text = str(value).replace("Z", "+00:00")
        ts = datetime.fromisoformat(text)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def _round2(value: float) -> float:
    return round(float(value), 2)


def _round6(value: float) -> float:
    return round(float(value), 6)


def compute_compressed_bands(funded_fleets: int) -> dict:
    """Compress scout and main bands as more fleets are funded.

    main_drag_pct = -round(max(2.0, min(10.0, 100.0 / max(10, funded_fleets))), 2)
    scout_band_pct = round(max(1.0, abs(main_drag_pct) / 2.0), 2)
    """
    n = max(0, int(funded_fleets))
    raw = 100.0 / max(10, n)
    clamped = max(2.0, min(10.0, raw))
    main_drag_pct = -round(clamped, 2)
    scout_band_pct = round(max(1.0, abs(main_drag_pct) / 2.0), 2)
    return {
        "funded_fleets": n,
        "main_drag_pct": main_drag_pct,
        "scout_band_pct": scout_band_pct,
        "scout_win_pct": scout_band_pct,
        "scout_drawdown_pct": -scout_band_pct,
    }


def evaluate_staged_launch(
    lead_pnl_pct: float,
    funded_fleets: int,
    scouts_launched: bool = False,
    main_launched: bool = False,
) -> dict:
    """3 Scouts ($20) launch on win momentum or drawdown. 30 Main Vessels ($90) wait for main drag."""
    bands = compute_compressed_bands(funded_fleets)
    scout_band = float(bands["scout_band_pct"])
    main_drag = float(bands["main_drag_pct"])
    pnl = float(lead_pnl_pct)

    scout_reason = None
    scouts_signal = False
    if pnl >= scout_band:
        scouts_signal = True
        scout_reason = "win_momentum"
    elif pnl <= -scout_band:
        scouts_signal = True
        scout_reason = "drawdown"

    # Main vessels stay reserved strictly for lead_pnl_pct <= main_drag_pct.
    # Positive gains never launch the 30-ship Armada.
    main_signal = pnl <= main_drag

    return {
        "lead_pnl_pct": pnl,
        "funded_fleets": int(funded_fleets),
        "bands": bands,
        "scout_count": SCOUT_COUNT,
        "scout_budget_usd": SCOUT_BUDGET_USD,
        "launch_scouts": bool(scouts_signal and not scouts_launched),
        "scouts_signal": scouts_signal,
        "scout_reason": scout_reason,
        "scouts_already_launched": bool(scouts_launched),
        "main_vessel_count": MAIN_VESSEL_COUNT,
        "main_budget_usd": MAIN_BUDGET_USD,
        "launch_main": bool(main_signal and not main_launched),
        "main_signal": main_signal,
        "main_already_launched": bool(main_launched),
        "main_reserved_for_drag": True,
    }


def _active_fleets(fleets: Iterable[dict]) -> list[dict]:
    rows = []
    for fleet in fleets or []:
        if fleet.get("active", True) is False:
            continue
        if fleet.get("funded", True) is False:
            continue
        rows.append(fleet)
    return rows


def select_lead_fleet(
    fleets: Iterable[dict],
    current_lead_id: Optional[str] = None,
    last_handoff_at: Any = None,
    now: Optional[datetime] = None,
    cooldown_minutes: float = BATON_COOLDOWN_MINUTES,
    min_drawdown_margin_pct: float = BATON_MIN_DRAWDOWN_MARGIN_PCT,
) -> dict:
    """Deepest open_pnl_pct drawdown takes the baton, guarded by cooldown and margin."""
    now = now or _utc_now()
    active = _active_fleets(fleets)
    if not active:
        return {
            "lead_fleet_id": None,
            "lead_fleet": None,
            "handoff": False,
            "reason": "no_active_funded_fleets",
            "cooldown_minutes": cooldown_minutes,
            "min_drawdown_margin_pct": min_drawdown_margin_pct,
        }

    deepest = min(active, key=lambda row: float(row.get("open_pnl_pct") or 0.0))
    current = None
    if current_lead_id:
        current = next((row for row in active if row.get("id") == current_lead_id), None)

    if current is None:
        return {
            "lead_fleet_id": deepest.get("id"),
            "lead_fleet": deepest,
            "handoff": True,
            "reason": "initial_or_missing_lead",
            "deepest_fleet_id": deepest.get("id"),
            "deepest_open_pnl_pct": float(deepest.get("open_pnl_pct") or 0.0),
            "cooldown_minutes": cooldown_minutes,
            "min_drawdown_margin_pct": min_drawdown_margin_pct,
            "receives": ["reserve_tailwind", "profit_rescue"],
        }

    current_pnl = float(current.get("open_pnl_pct") or 0.0)
    deepest_pnl = float(deepest.get("open_pnl_pct") or 0.0)
    margin = current_pnl - deepest_pnl  # positive when deepest is worse than current

    if deepest.get("id") == current.get("id"):
        return {
            "lead_fleet_id": current.get("id"),
            "lead_fleet": current,
            "handoff": False,
            "reason": "lead_still_deepest",
            "deepest_fleet_id": deepest.get("id"),
            "deepest_open_pnl_pct": deepest_pnl,
            "current_open_pnl_pct": current_pnl,
            "drawdown_margin_pct": 0.0,
            "cooldown_minutes": cooldown_minutes,
            "min_drawdown_margin_pct": min_drawdown_margin_pct,
            "receives": ["reserve_tailwind", "profit_rescue"],
        }

    if margin + 1e-12 < float(min_drawdown_margin_pct):
        return {
            "lead_fleet_id": current.get("id"),
            "lead_fleet": current,
            "handoff": False,
            "reason": "margin_guardrail",
            "challenger_id": deepest.get("id"),
            "deepest_fleet_id": deepest.get("id"),
            "deepest_open_pnl_pct": deepest_pnl,
            "current_open_pnl_pct": current_pnl,
            "drawdown_margin_pct": _round6(margin),
            "cooldown_minutes": cooldown_minutes,
            "min_drawdown_margin_pct": min_drawdown_margin_pct,
            "receives": ["reserve_tailwind", "profit_rescue"],
        }

    last = _parse_ts(last_handoff_at)
    if last is not None:
        elapsed_min = (now - last).total_seconds() / 60.0
        if elapsed_min < float(cooldown_minutes):
            return {
                "lead_fleet_id": current.get("id"),
                "lead_fleet": current,
                "handoff": False,
                "reason": "cooldown_guardrail",
                "challenger_id": deepest.get("id"),
                "deepest_fleet_id": deepest.get("id"),
                "deepest_open_pnl_pct": deepest_pnl,
                "current_open_pnl_pct": current_pnl,
                "drawdown_margin_pct": _round6(margin),
                "elapsed_minutes": _round6(elapsed_min),
                "cooldown_minutes": cooldown_minutes,
                "min_drawdown_margin_pct": min_drawdown_margin_pct,
                "receives": ["reserve_tailwind", "profit_rescue"],
            }

    return {
        "lead_fleet_id": deepest.get("id"),
        "lead_fleet": deepest,
        "handoff": True,
        "reason": "deeper_drawdown",
        "previous_lead_id": current.get("id"),
        "deepest_fleet_id": deepest.get("id"),
        "deepest_open_pnl_pct": deepest_pnl,
        "current_open_pnl_pct": current_pnl,
        "drawdown_margin_pct": _round6(margin),
        "cooldown_minutes": cooldown_minutes,
        "min_drawdown_margin_pct": min_drawdown_margin_pct,
        "receives": ["reserve_tailwind", "profit_rescue"],
    }


def evaluate_shannon_cycle(
    strcx_price_usd: float,
    strcx_usd: float,
    jlusdc_usd: float,
    idle_usdc: float = 0.0,
    jlusdc_yield_usd: float = 0.0,
    min_move_usd: float = SHANNON_MIN_MOVE_USD,
) -> dict:
    """50/50 STRCx <-> Jupiter Lend jlUSDC Shannon's Demon reserve cycle. Dry-run plan only."""
    price = float(strcx_price_usd)
    strcx_usd = float(strcx_usd)
    jlusdc_usd = float(jlusdc_usd)
    idle_usdc = float(idle_usdc)
    yield_usd = float(jlusdc_yield_usd)
    min_move = float(min_move_usd)

    book = strcx_usd + jlusdc_usd + idle_usdc
    target_each = book / 2.0 if book else 0.0
    stables = jlusdc_usd + idle_usdc
    actions: list[dict] = []

    if price < SHANNON_AVERAGE_DOWN_BELOW:
        zone = "average_down"
        buy_usd = 0.0
        sources = []
        if yield_usd >= min_move:
            buy_usd += yield_usd
            sources.append("jlusdc_yield")
        excess_stables = max(0.0, stables - target_each)
        if excess_stables >= min_move:
            buy_usd += excess_stables
            sources.append("excess_stables_above_50pct")
        if buy_usd > 0:
            actions.append({
                "action": "buy_strcx",
                "usd": _round6(buy_usd),
                "from": sources,
                "why": "STRCx below $95: average down with jlUSDC yield and excess stables",
            })
        note = "STRCx < $95: jlUSDC yield (>= $1.50) and excess stables above 50% buy STRCx"
    elif price <= SHANNON_HOLD_HIGH:
        zone = "hold"
        if idle_usdc >= min_move:
            actions.append({
                "action": "park_jlusdc",
                "usd": _round6(idle_usdc),
                "why": "hold band: idle USDC >= $1.50 parks in jlUSDC",
            })
        note = "$95 <= STRCx <= $99: hold band; idle USDC parks in jlUSDC"
    else:
        zone = "trim_excess_strcx"
        excess_strcx = max(0.0, strcx_usd - target_each)
        if excess_strcx >= min_move:
            actions.append({
                "action": "sell_excess_strcx_to_jlusdc",
                "usd": _round6(excess_strcx),
                "keep_base_50pct_usd": _round6(target_each),
                "why": "STRCx > $99: sell only excess STRCx above 50% back into jlUSDC",
            })
        note = "STRCx > $99 (99% par): sell ONLY excess STRCx above 50%; keep the base 50% intact"

    return {
        "zone": zone,
        "strcx_price_usd": price,
        "strcx_mint": STRCX_MINT,
        "jlusdc_mint": JLUSDC_MINT,
        "target_strcx_pct": TARGET_STRCX_PCT,
        "target_jlusdc_pct": TARGET_JLUSDC_PCT,
        "strcx_usd": _round6(strcx_usd),
        "jlusdc_usd": _round6(jlusdc_usd),
        "idle_usdc": _round6(idle_usdc),
        "jlusdc_yield_usd": _round6(yield_usd),
        "book_usd": _round6(book),
        "target_each_usd": _round6(target_each),
        "min_move_usd": min_move,
        "actions": actions,
        "execute_swaps": False,
        "note": note,
    }


def split_net_winnings(net_usd: float) -> dict:
    """10% Shipyard Fund off the top; remaining 90% splits 30% / 30% / 30%."""
    net = float(net_usd)
    if net <= 0:
        return {
            "net_usd": _round6(max(net, 0.0)),
            "shipyard_usd": 0.0,
            "remaining_usd": 0.0,
            "self_strategy_usd": 0.0,
            "lead_rescue_usd": 0.0,
            "reserves_usd": 0.0,
            "reserves_strcx_usd": 0.0,
            "reserves_jlusdc_usd": 0.0,
            "shipyard_pct": SHIPYARD_OFF_THE_TOP_PCT,
            "remaining_split": "30/30/30 of net (1/3 of remaining 90%)",
        }

    shipyard = _round6(net * SHIPYARD_OFF_THE_TOP_PCT)
    remaining = _round6(net - shipyard)
    self_strategy = _round6(remaining / 3.0)
    lead_rescue = _round6(remaining / 3.0)
    reserves = _round6(remaining - self_strategy - lead_rescue)
    reserves_strcx = _round6(reserves / 2.0)
    reserves_jlusdc = _round6(reserves - reserves_strcx)
    return {
        "net_usd": _round6(net),
        "shipyard_usd": shipyard,
        "remaining_usd": remaining,
        "self_strategy_usd": self_strategy,
        "lead_rescue_usd": lead_rescue,
        "reserves_usd": reserves,
        "reserves_strcx_usd": reserves_strcx,
        "reserves_jlusdc_usd": reserves_jlusdc,
        "shipyard_pct": SHIPYARD_OFF_THE_TOP_PCT,
        "remaining_split": "30/30/30 of net (1/3 of remaining 90%)",
        "reserve_split": "50/50 STRCx / jlUSDC (15% + 15% of net)",
    }


def _normalize_deployment_mode(value: Any) -> str:
    mode = str(value or DEFAULT_DEPLOYMENT_MODE).strip().lower()
    if mode in {"batch_fleet", "batch", "wait_for_33", "wait-for-33"}:
        return "batch_fleet"
    return "ship_by_ship"


def _hull_launch_cost_usd(hull_unit_usd: float, ata_rent_buffer_usd: float) -> float:
    return _round6(float(hull_unit_usd) + float(ata_rent_buffer_usd))


def _next_hull_number(hulls_launched: int, hulls_per_fleet: int) -> int:
    launched = max(0, min(int(hulls_launched), int(hulls_per_fleet)))
    if launched >= int(hulls_per_fleet):
        return 1
    return launched + 1


def _progress_pct(balance_usd: float, target_usd: float) -> float:
    if target_usd <= 0:
        return 0.0
    return round(min(100.0, max(0.0, float(balance_usd) / float(target_usd) * 100.0)), 2)


def _sweep_action(
    balance_usd: float,
    ready_to_launch: bool,
    park_chunk_usd: float,
) -> str:
    if ready_to_launch:
        return "launch_hull"
    if float(balance_usd) + 1e-12 >= float(park_chunk_usd):
        return "park_jlusdc"
    return "accrue_ledger"


def evaluate_shipyard(
    balance_usd: float,
    founder_funded_fleets: int = FOUNDER_FUNDED_FLEETS,
    self_built_fleets: int = 0,
    fleet_unit_cost_usd: float = FLEET_UNIT_COST_USD,
    max_fleets: int = MAX_FLEETS,
    incoming_usd: float = 0.0,
    deployment_mode: str = DEFAULT_DEPLOYMENT_MODE,
    hull_unit_usd: float = HULL_UNIT_USD,
    ata_rent_buffer_usd: float = ATA_RENT_BUFFER_USD,
    ata_rent_sol_per_mint: float = ATA_RENT_SOL_PER_MINT,
    hulls_per_fleet: int = HULLS_PER_FLEET,
    hulls_launched_in_current_fleet: int = 0,
    navy_cap_fleets: Optional[int] = None,
    sweep_chunk_usd: float = SWEEP_CHUNK_USD,
    jlusdc_park_chunk_usd: float = JLUSDC_PARK_CHUNK_USD,
    fleet_unit_usd: Optional[float] = None,
) -> dict:
    """Deploy Shipyard capital. Default ship_by_ship launches $3 hulls; batch_fleet waits for $110."""
    founder = int(founder_funded_fleets)
    self_built = int(self_built_fleets)
    unit = float(fleet_unit_usd if fleet_unit_usd is not None else fleet_unit_cost_usd)
    cap = int(navy_cap_fleets if navy_cap_fleets is not None else max_fleets)
    balance = _round6(float(balance_usd) + float(incoming_usd))
    total = founder + self_built
    mode_name = _normalize_deployment_mode(deployment_mode)
    hull_unit = float(hull_unit_usd)
    ata_buffer = float(ata_rent_buffer_usd)
    hulls_per = max(1, int(hulls_per_fleet))
    launched = max(0, int(hulls_launched_in_current_fleet))
    park_chunk = float(jlusdc_park_chunk_usd)
    sweep_chunk = float(sweep_chunk_usd)
    hull_cost = _hull_launch_cost_usd(hull_unit, ata_buffer)

    shared = {
        "deployment_mode": mode_name,
        "founder_funded_fleets": founder,
        "self_built_fleets": self_built,
        "total_fleets": total,
        "max_fleets": cap,
        "navy_cap_fleets": cap,
        "balance_usd": balance,
        "fleet_unit_cost_usd": unit,
        "fleet_unit_usd": unit,
        "hull_unit_usd": hull_unit,
        "ata_rent_buffer_usd": ata_buffer,
        "ata_rent_sol_per_mint": float(ata_rent_sol_per_mint),
        "hull_launch_cost_usd": hull_cost,
        "hulls_per_fleet": hulls_per,
        "sweep_chunk_usd": sweep_chunk,
        "jlusdc_park_chunk_usd": park_chunk,
        "wallets_per_fleet": 1,
        "consolidated_solana_wallet_per_fleet": True,
        "pre_purchased_spot_inventory": True,
        "inventory_note": CONSOLIDATED_WALLET_NOTE,
        "post_cap_mode": "scale_fleet_size",
    }

    if total >= cap:
        leftover_action = (
            "park_jlusdc" if balance + 1e-12 >= park_chunk else "accrue_ledger"
        )
        result = {
            **shared,
            "mode": "scale_fleet_size",
            "self_built_fleets_after": self_built,
            "total_fleets_after": total,
            "hulls_launched_in_current_fleet": launched,
            "hulls_launched_in_current_fleet_after": launched,
            "next_hull_number": _next_hull_number(launched, hulls_per),
            "hulls_to_launch": 0,
            "fleets_to_build": 0,
            "fleets_completed": 0,
            "next_hull_progress_pct": 0.0,
            "ready_to_launch_hull": False,
            "sweep_action": leftover_action,
            "spend_usd": 0.0,
            "ata_rent_spend_usd": 0.0,
            "balance_after_usd": balance,
            "note": (
                "100 fleets reached: 10% Shipyard Fund switches to scale_fleet_size. "
                + CONSOLIDATED_WALLET_NOTE
            ),
        }
        return result

    if mode_name == "batch_fleet":
        return _evaluate_shipyard_batch(
            shared=shared,
            founder=founder,
            self_built=self_built,
            unit=unit,
            cap=cap,
            balance=balance,
            total=total,
            hulls_per=hulls_per,
            launched=launched,
            park_chunk=park_chunk,
        )

    return _evaluate_shipyard_ship_by_ship(
        shared=shared,
        founder=founder,
        self_built=self_built,
        cap=cap,
        balance=balance,
        hulls_per=hulls_per,
        launched=launched,
        hull_unit=hull_unit,
        ata_buffer=ata_buffer,
        hull_cost=hull_cost,
        park_chunk=park_chunk,
    )


def _evaluate_shipyard_batch(
    shared: dict,
    founder: int,
    self_built: int,
    unit: float,
    cap: int,
    balance: float,
    total: int,
    hulls_per: int,
    launched: int,
    park_chunk: float,
) -> dict:
    """Legacy Wait-for-33 path: build a full fleet only after $110 accrues."""
    room = cap - total
    affordable = int(balance // unit) if unit > 0 else 0
    build = max(0, min(affordable, room))
    spend = _round6(build * unit)
    after_total = total + build
    leftover = _round6(balance - spend)
    ready = build > 0
    result = {
        **shared,
        "mode": "build_fleets",
        "self_built_fleets_after": self_built + build,
        "total_fleets_after": after_total,
        "hulls_launched_in_current_fleet": 0 if build else launched,
        "hulls_launched_in_current_fleet_after": 0,
        "next_hull_number": 1,
        "hulls_to_launch": build * hulls_per,
        "fleets_to_build": build,
        "fleets_completed": build,
        "next_hull_progress_pct": _progress_pct(balance, unit),
        "ready_to_launch_hull": ready,
        "sweep_action": "launch_hull" if ready else _sweep_action(balance, False, park_chunk),
        "spend_usd": spend,
        "ata_rent_spend_usd": 0.0,
        "balance_after_usd": leftover,
        "note": (
            f"Legacy batch_fleet waits for ${unit:.0f} before launching a 33-hull fleet, "
            f"tracking {founder} founder-funded fleets separately. "
            + CONSOLIDATED_WALLET_NOTE
        ),
    }
    if after_total >= cap:
        result["cap_reached_after_build"] = True
        result["next_mode"] = "scale_fleet_size"
        if build == 0:
            result["mode"] = "scale_fleet_size"
    return result


def _evaluate_shipyard_ship_by_ship(
    shared: dict,
    founder: int,
    self_built: int,
    cap: int,
    balance: float,
    hulls_per: int,
    launched: int,
    hull_unit: float,
    ata_buffer: float,
    hull_cost: float,
    park_chunk: float,
) -> dict:
    """Launch $3 hulls one-by-one, paying $0.35 ATA rent per new hull."""
    working_self = self_built
    working_launched = launched
    working_balance = balance
    hulls_to_launch = 0
    fleets_completed = 0
    spend = 0.0
    ata_spend = 0.0

    if working_launched >= hulls_per and (founder + working_self) < cap:
        working_self += 1
        fleets_completed += 1
        working_launched = 0

    while (founder + working_self) < cap and hull_cost > 0 and working_balance + 1e-12 >= hull_cost:
        if working_launched >= hulls_per:
            working_self += 1
            fleets_completed += 1
            working_launched = 0
            if (founder + working_self) >= cap:
                break
        working_balance = _round6(working_balance - hull_cost)
        spend = _round6(spend + hull_cost)
        ata_spend = _round6(ata_spend + ata_buffer)
        working_launched += 1
        hulls_to_launch += 1
        if working_launched >= hulls_per:
            working_self += 1
            fleets_completed += 1
            working_launched = 0

    after_total = founder + working_self
    ready = hulls_to_launch > 0
    result = {
        **shared,
        "mode": "build_fleets",
        "self_built_fleets_after": working_self,
        "total_fleets_after": after_total,
        "hulls_launched_in_current_fleet": launched,
        "hulls_launched_in_current_fleet_after": working_launched,
        "next_hull_number": _next_hull_number(working_launched, hulls_per),
        "hulls_to_launch": hulls_to_launch,
        "fleets_to_build": fleets_completed,
        "fleets_completed": fleets_completed,
        "next_hull_progress_pct": 100.0 if ready else _progress_pct(balance, hull_cost),
        "ready_to_launch_hull": ready,
        "sweep_action": _sweep_action(balance, ready, park_chunk),
        "spend_usd": spend,
        "ata_rent_spend_usd": ata_spend,
        "hull_inventory_usd": _round6(hulls_to_launch * hull_unit),
        "balance_after_usd": working_balance,
        "note": (
            f"ship_by_ship launches ${hull_unit:.2f} hulls one-by-one "
            f"(plus ${ata_buffer:.2f} one-time Solana ATA rent per new hull) "
            f"inside a {hulls_per}-hull fleet. "
            + CONSOLIDATED_WALLET_NOTE
        ),
    }
    if after_total >= cap:
        result["cap_reached_after_build"] = True
        result["next_mode"] = "scale_fleet_size"
    return result


def evaluate_harbor(fleets: Iterable[dict], max_fleets: int = MAX_FLEETS) -> dict:
    rows = list(fleets or [])
    funded = [row for row in rows if row.get("funded", True)]
    at_sea = [row for row in funded if str(row.get("status") or "").lower() in ("at_sea", "sea", "active")]
    docked = [row for row in funded if str(row.get("status") or "").lower() in ("docked", "dock")]
    occupied = len(funded)
    open_berths = max(0, int(max_fleets) - occupied)
    armor = []
    for idx, row in enumerate(funded, start=1):
        berth = int(row.get("berth") or idx)
        if berth >= HARBOR_ARMOR_FIRST_BERTH:
            armor.append(row.get("id"))
    return {
        "capacity": int(max_fleets),
        "funded_fleets": occupied,
        "at_sea": len(at_sea),
        "docked": len(docked),
        "open_berths": open_berths,
        "bear_armor_berths": list(range(HARBOR_ARMOR_FIRST_BERTH, int(max_fleets) + 1)),
        "bear_armor_fleet_ids": armor,
        "note": "Berths #91-#100 sit in Harbor compounding reserve yield as bear-market armor",
    }


def load_config(path: Optional[Path] = None) -> dict:
    cfg_path = _assert_safe_read_path(path or DEFAULT_CONFIG)
    if not cfg_path.exists():
        raise FileNotFoundError(f"config not found: {cfg_path}")
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    _scan_config_for_unsafe_paths(data)
    data.setdefault("execute_swaps", False)
    data.setdefault("dry_run", True)
    data.setdefault("max_fleets", MAX_FLEETS)
    return data


def _scan_config_for_unsafe_paths(obj: Any) -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            key_l = str(key).lower()
            if isinstance(value, str) and (
                key_l.endswith("_file")
                or key_l.endswith("_dir")
                or key_l.endswith("_path")
                or key_l in {"state_dir", "wallet_file", "config"}
            ):
                _assert_safe_read_path(value)
            else:
                _scan_config_for_unsafe_paths(value)
    elif isinstance(obj, list):
        for item in obj:
            _scan_config_for_unsafe_paths(item)


def _assert_dry_run(cfg: dict) -> None:
    if cfg.get("execute_swaps") is True:
        raise RuntimeError(
            "execute_swaps=true is refused; the Harbor coordinator is dry-run only"
        )


def _closed_profit_usd(cfg: dict) -> float:
    total = 0.0
    for fleet in cfg.get("fleets") or []:
        total += float(fleet.get("closed_profit_usd") or 0.0)
    extra = cfg.get("closed_trading_profit_usd")
    if extra is not None:
        total += float(extra)
    return total


def run_once(cfg: dict, now: Optional[datetime] = None) -> dict:
    """Evaluate one Harbor cycle. Never sends a swap."""
    _assert_dry_run(cfg)
    now = now or _utc_now()
    fleets = list(cfg.get("fleets") or [])
    funded_fleets = sum(1 for row in fleets if row.get("funded", True))
    harbor = evaluate_harbor(fleets, cfg.get("max_fleets", MAX_FLEETS))
    bands = compute_compressed_bands(funded_fleets)

    baton_cfg = cfg.get("lead_fleet_baton") or {}
    baton = select_lead_fleet(
        fleets,
        current_lead_id=baton_cfg.get("current_lead_id"),
        last_handoff_at=baton_cfg.get("last_handoff_at"),
        now=now,
        cooldown_minutes=float(baton_cfg.get("cooldown_minutes", BATON_COOLDOWN_MINUTES)),
        min_drawdown_margin_pct=float(
            baton_cfg.get("min_drawdown_margin_pct", BATON_MIN_DRAWDOWN_MARGIN_PCT)
        ),
    )
    lead = baton.get("lead_fleet") or {}
    lead_pnl = float(lead.get("open_pnl_pct") or 0.0)
    launch_cfg = cfg.get("staged_launch_triggers") or {}
    launch = evaluate_staged_launch(
        lead_pnl,
        funded_fleets,
        scouts_launched=bool(launch_cfg.get("scouts_launched", False)),
        main_launched=bool(launch_cfg.get("main_launched", False)),
    )

    treasury = cfg.get("treasury_cycle") or {}
    shannon = evaluate_shannon_cycle(
        strcx_price_usd=float(treasury.get("strcx_price_usd") or 0.0),
        strcx_usd=float(treasury.get("strcx_usd") or 0.0),
        jlusdc_usd=float(treasury.get("jlusdc_usd") or 0.0),
        idle_usdc=float(treasury.get("idle_usdc") or 0.0),
        jlusdc_yield_usd=float(treasury.get("jlusdc_yield_usd") or 0.0),
        min_move_usd=float(treasury.get("min_move_usd") or SHANNON_MIN_MOVE_USD),
    )

    closed = _closed_profit_usd(cfg)
    yield_usd = float(treasury.get("jlusdc_yield_usd") or 0.0)
    # Both reserve yield and closed trading profits flow through the same split.
    winnings = split_net_winnings(closed + max(yield_usd, 0.0))

    shipyard_cfg = cfg.get("shipyard_fund") or {}
    fleet_unit = shipyard_cfg.get("fleet_unit_usd")
    if fleet_unit is None:
        fleet_unit = shipyard_cfg.get("fleet_unit_cost_usd") or FLEET_UNIT_COST_USD
    navy_cap = shipyard_cfg.get("navy_cap_fleets")
    if navy_cap is None:
        navy_cap = cfg.get("max_fleets") or MAX_FLEETS
    shipyard = evaluate_shipyard(
        balance_usd=float(shipyard_cfg.get("balance_usd") or 0.0),
        founder_funded_fleets=int(
            shipyard_cfg.get("founder_funded_fleets", FOUNDER_FUNDED_FLEETS)
        ),
        self_built_fleets=int(shipyard_cfg.get("self_built_fleets") or 0),
        fleet_unit_cost_usd=float(
            shipyard_cfg.get("fleet_unit_cost_usd") or FLEET_UNIT_COST_USD
        ),
        max_fleets=int(cfg.get("max_fleets") or MAX_FLEETS),
        incoming_usd=float(winnings["shipyard_usd"]),
        deployment_mode=str(
            shipyard_cfg.get("deployment_mode") or DEFAULT_DEPLOYMENT_MODE
        ),
        hull_unit_usd=float(shipyard_cfg.get("hull_unit_usd") or HULL_UNIT_USD),
        ata_rent_buffer_usd=float(
            shipyard_cfg.get("ata_rent_buffer_usd")
            if shipyard_cfg.get("ata_rent_buffer_usd") is not None
            else ATA_RENT_BUFFER_USD
        ),
        ata_rent_sol_per_mint=float(
            shipyard_cfg.get("ata_rent_sol_per_mint") or ATA_RENT_SOL_PER_MINT
        ),
        hulls_per_fleet=int(shipyard_cfg.get("hulls_per_fleet") or HULLS_PER_FLEET),
        hulls_launched_in_current_fleet=int(
            shipyard_cfg.get("hulls_launched_in_current_fleet") or 0
        ),
        navy_cap_fleets=int(navy_cap),
        sweep_chunk_usd=float(shipyard_cfg.get("sweep_chunk_usd") or SWEEP_CHUNK_USD),
        jlusdc_park_chunk_usd=float(
            shipyard_cfg.get("jlusdc_park_chunk_usd") or JLUSDC_PARK_CHUNK_USD
        ),
        fleet_unit_usd=float(fleet_unit),
    )

    return {
        "mode": "dry-run",
        "execute_swaps": False,
        "dry_run": True,
        "strategy": "public Solana onion / multi-fleet Harbor",
        "harbor": harbor,
        "bands": bands,
        "lead_fleet_baton": {
            k: v for k, v in baton.items() if k != "lead_fleet"
        },
        "lead_fleet_id": baton.get("lead_fleet_id"),
        "lead_open_pnl_pct": lead_pnl,
        "staged_launch": launch,
        "shannon_cycle": shannon,
        "profit_flow": winnings,
        "closed_trading_profit_usd": _round6(closed),
        "reserve_yield_usd": _round6(yield_usd),
        "shipyard_fund": shipyard,
        "terminology": {
            "wallets": "Solana wallets",
            "long_exit": "sell to close",
            "short_entry": "sell to open",
            "short_exit": "buy to close",
        },
        "not_financial_advice": True,
        "note": "Not financial advice. Dry-run plan only; no swap was sent.",
    }


def _print_once(report: dict) -> None:
    print(json.dumps(report, indent=2, default=str))
    print("Not financial advice.")


class HarborCoordinatorTests(unittest.TestCase):
    def test_safe_path_allows_public_wallet_json(self):
        path = _assert_safe_read_path(Path("./wallets/fleet1.json"))
        self.assertEqual(path.name, "fleet1.json")

    def test_refuses_example_keypair_relative_path(self):
        with self.assertRaises(PermissionError):
            _assert_safe_read_path(Path("./wallets/example_keypair.json"))

    def test_refuses_secret_filename(self):
        with self.assertRaises(PermissionError):
            _assert_safe_read_path(Path("./wallets/fleet_secret.json"))

    def test_refuses_private_filename(self):
        with self.assertRaises(PermissionError):
            _assert_safe_read_path(Path("./state/private_notes.json"))

    def test_refuses_dotenv_filename(self):
        with self.assertRaises(PermissionError):
            _assert_safe_read_path(Path("./.env"))

    def test_bands_2_fleets(self):
        bands = compute_compressed_bands(2)
        self.assertEqual(bands["scout_band_pct"], 5.0)
        self.assertEqual(bands["main_drag_pct"], -10.0)

    def test_bands_10_fleets(self):
        bands = compute_compressed_bands(10)
        self.assertEqual(bands["scout_band_pct"], 5.0)
        self.assertEqual(bands["main_drag_pct"], -10.0)

    def test_bands_20_fleets(self):
        bands = compute_compressed_bands(20)
        self.assertEqual(bands["scout_band_pct"], 2.5)
        self.assertEqual(bands["main_drag_pct"], -5.0)

    def test_bands_50_fleets(self):
        bands = compute_compressed_bands(50)
        self.assertEqual(bands["scout_band_pct"], 1.0)
        self.assertEqual(bands["main_drag_pct"], -2.0)

    def test_bands_100_fleets(self):
        bands = compute_compressed_bands(100)
        self.assertEqual(bands["scout_band_pct"], 1.0)
        self.assertEqual(bands["main_drag_pct"], -2.0)

    def test_band_formula_matches_spec(self):
        for n in (2, 10, 11, 20, 25, 40, 50, 100):
            bands = compute_compressed_bands(n)
            expected_main = -round(max(2.0, min(10.0, 100.0 / max(10, n))), 2)
            expected_scout = round(max(1.0, abs(expected_main) / 2.0), 2)
            self.assertEqual(bands["main_drag_pct"], expected_main)
            self.assertEqual(bands["scout_band_pct"], expected_scout)

    def test_win_momentum_plus_5_launches_scouts_not_main(self):
        plan = evaluate_staged_launch(5.0, funded_fleets=2)
        self.assertTrue(plan["launch_scouts"])
        self.assertEqual(plan["scout_reason"], "win_momentum")
        self.assertEqual(plan["scout_count"], 3)
        self.assertEqual(plan["scout_budget_usd"], 20.0)
        self.assertFalse(plan["launch_main"])
        self.assertFalse(plan["main_signal"])

    def test_drawdown_minus_5_launches_scouts_not_main(self):
        plan = evaluate_staged_launch(-5.0, funded_fleets=2)
        self.assertTrue(plan["launch_scouts"])
        self.assertEqual(plan["scout_reason"], "drawdown")
        self.assertFalse(plan["launch_main"])

    def test_main_launches_only_at_main_drag(self):
        plan = evaluate_staged_launch(-10.0, funded_fleets=2)
        self.assertTrue(plan["launch_scouts"])
        self.assertEqual(plan["scout_reason"], "drawdown")
        self.assertTrue(plan["launch_main"])
        self.assertEqual(plan["main_vessel_count"], 30)
        self.assertEqual(plan["main_budget_usd"], 90.0)

    def test_main_never_launches_on_positive_gains(self):
        for pnl in (5.0, 10.0, 20.0, 99.0):
            plan = evaluate_staged_launch(pnl, funded_fleets=2)
            self.assertTrue(plan["launch_scouts"])
            self.assertFalse(plan["launch_main"])
            self.assertFalse(plan["main_signal"])

    def test_inside_scout_band_launches_nothing(self):
        plan = evaluate_staged_launch(1.0, funded_fleets=2)
        self.assertFalse(plan["launch_scouts"])
        self.assertFalse(plan["launch_main"])
        self.assertIsNone(plan["scout_reason"])

    def test_profit_split_10_shipyard_and_30_30_30(self):
        split = split_net_winnings(100.0)
        self.assertEqual(split["shipyard_usd"], 10.0)
        self.assertEqual(split["remaining_usd"], 90.0)
        self.assertEqual(split["self_strategy_usd"], 30.0)
        self.assertEqual(split["lead_rescue_usd"], 30.0)
        self.assertEqual(split["reserves_usd"], 30.0)
        self.assertAlmostEqual(
            split["shipyard_usd"]
            + split["self_strategy_usd"]
            + split["lead_rescue_usd"]
            + split["reserves_usd"],
            100.0,
        )

    def test_reserve_third_splits_50_50_strcx_jlusdc(self):
        split = split_net_winnings(100.0)
        self.assertEqual(split["reserves_strcx_usd"], 15.0)
        self.assertEqual(split["reserves_jlusdc_usd"], 15.0)

    def test_yield_and_closed_profits_share_the_same_flow(self):
        closed = 40.0
        yield_usd = 10.0
        split = split_net_winnings(closed + yield_usd)
        self.assertEqual(split["net_usd"], 50.0)
        self.assertEqual(split["shipyard_usd"], 5.0)
        self.assertEqual(split["self_strategy_usd"], 15.0)
        self.assertEqual(split["lead_rescue_usd"], 15.0)
        self.assertEqual(split["reserves_usd"], 15.0)

    def test_shipyard_tracks_founder_vs_self_built(self):
        yard = evaluate_shipyard(
            balance_usd=110.0,
            founder_funded_fleets=2,
            self_built_fleets=0,
            incoming_usd=0.0,
            deployment_mode="batch_fleet",
        )
        self.assertEqual(yard["founder_funded_fleets"], 2)
        self.assertEqual(yard["self_built_fleets"], 0)
        self.assertEqual(yard["fleets_to_build"], 1)
        self.assertEqual(yard["self_built_fleets_after"], 1)
        self.assertEqual(yard["total_fleets"], 2)
        self.assertEqual(yard["mode"], "build_fleets")
        self.assertEqual(yard["deployment_mode"], "batch_fleet")

    def test_100_fleet_cap_switches_to_scale_fleet_size(self):
        yard = evaluate_shipyard(
            balance_usd=500.0,
            founder_funded_fleets=2,
            self_built_fleets=98,
        )
        self.assertEqual(yard["total_fleets"], 100)
        self.assertEqual(yard["mode"], "scale_fleet_size")
        self.assertEqual(yard["fleets_to_build"], 0)
        self.assertEqual(yard["post_cap_mode"], "scale_fleet_size")
        self.assertEqual(yard["hulls_to_launch"], 0)

    def test_default_deployment_mode_is_ship_by_ship(self):
        yard = evaluate_shipyard(balance_usd=3.35, founder_funded_fleets=2)
        self.assertEqual(yard["deployment_mode"], "ship_by_ship")
        self.assertTrue(yard["ready_to_launch_hull"])
        self.assertEqual(yard["sweep_action"], "launch_hull")
        self.assertEqual(yard["hulls_to_launch"], 1)
        self.assertEqual(yard["next_hull_number"], 2)
        self.assertEqual(yard["hulls_launched_in_current_fleet_after"], 1)
        self.assertAlmostEqual(yard["spend_usd"], 3.35)
        self.assertAlmostEqual(yard["ata_rent_spend_usd"], 0.35)
        self.assertTrue(yard["consolidated_solana_wallet_per_fleet"])
        self.assertTrue(yard["pre_purchased_spot_inventory"])

    def test_ship_by_ship_requires_ata_rent_buffer(self):
        yard = evaluate_shipyard(balance_usd=3.00, founder_funded_fleets=2)
        self.assertFalse(yard["ready_to_launch_hull"])
        self.assertEqual(yard["hulls_to_launch"], 0)
        self.assertEqual(yard["sweep_action"], "park_jlusdc")
        self.assertLess(yard["next_hull_progress_pct"], 100.0)
        self.assertAlmostEqual(yard["hull_launch_cost_usd"], 3.35)

    def test_park_jlusdc_at_1_50(self):
        yard = evaluate_shipyard(balance_usd=1.50, founder_funded_fleets=2)
        self.assertEqual(yard["sweep_action"], "park_jlusdc")
        self.assertFalse(yard["ready_to_launch_hull"])
        below = evaluate_shipyard(balance_usd=1.49, founder_funded_fleets=2)
        self.assertEqual(below["sweep_action"], "accrue_ledger")

    def test_33_hull_rollover_opens_a_new_fleet(self):
        yard = evaluate_shipyard(
            balance_usd=3.35,
            founder_funded_fleets=2,
            self_built_fleets=0,
            hulls_launched_in_current_fleet=32,
        )
        self.assertEqual(yard["hulls_to_launch"], 1)
        self.assertEqual(yard["fleets_completed"], 1)
        self.assertEqual(yard["self_built_fleets_after"], 1)
        self.assertEqual(yard["total_fleets_after"], 3)
        self.assertEqual(yard["hulls_launched_in_current_fleet_after"], 0)
        self.assertEqual(yard["next_hull_number"], 1)

    def test_legacy_batch_fleet_waits_for_110(self):
        waiting = evaluate_shipyard(
            balance_usd=109.99,
            founder_funded_fleets=2,
            deployment_mode="batch_fleet",
        )
        self.assertEqual(waiting["fleets_to_build"], 0)
        self.assertEqual(waiting["hulls_to_launch"], 0)
        self.assertEqual(waiting["sweep_action"], "park_jlusdc")
        ready = evaluate_shipyard(
            balance_usd=110.0,
            founder_funded_fleets=2,
            deployment_mode="batch_fleet",
        )
        self.assertEqual(ready["fleets_to_build"], 1)
        self.assertEqual(ready["hulls_to_launch"], 33)
        self.assertEqual(ready["sweep_action"], "launch_hull")

    def test_shannon_below_95_buys_strcx(self):
        plan = evaluate_shannon_cycle(
            strcx_price_usd=94.0,
            strcx_usd=40.0,
            jlusdc_usd=60.0,
            idle_usdc=0.0,
            jlusdc_yield_usd=2.0,
        )
        self.assertEqual(plan["zone"], "average_down")
        self.assertTrue(plan["actions"])
        self.assertEqual(plan["actions"][0]["action"], "buy_strcx")
        self.assertGreaterEqual(plan["actions"][0]["usd"], 1.50)
        self.assertEqual(plan["strcx_mint"], STRCX_MINT)
        self.assertEqual(plan["jlusdc_mint"], JLUSDC_MINT)
        self.assertFalse(plan["execute_swaps"])

    def test_shannon_hold_band_parks_idle_usdc(self):
        plan = evaluate_shannon_cycle(
            strcx_price_usd=97.0,
            strcx_usd=50.0,
            jlusdc_usd=48.0,
            idle_usdc=2.0,
            jlusdc_yield_usd=0.4,
        )
        self.assertEqual(plan["zone"], "hold")
        self.assertEqual(plan["actions"][0]["action"], "park_jlusdc")
        self.assertEqual(plan["actions"][0]["usd"], 2.0)

    def test_shannon_above_99_sells_only_excess_strcx(self):
        plan = evaluate_shannon_cycle(
            strcx_price_usd=99.5,
            strcx_usd=70.0,
            jlusdc_usd=30.0,
            idle_usdc=0.0,
        )
        self.assertEqual(plan["zone"], "trim_excess_strcx")
        action = plan["actions"][0]
        self.assertEqual(action["action"], "sell_excess_strcx_to_jlusdc")
        self.assertEqual(action["usd"], 20.0)
        self.assertEqual(action["keep_base_50pct_usd"], 50.0)

    def test_shannon_hold_edges_are_inclusive(self):
        low = evaluate_shannon_cycle(95.0, 50.0, 50.0, idle_usdc=0.0)
        high = evaluate_shannon_cycle(99.0, 50.0, 50.0, idle_usdc=0.0)
        self.assertEqual(low["zone"], "hold")
        self.assertEqual(high["zone"], "hold")

    def test_baton_selects_deepest_drawdown(self):
        fleets = [
            {"id": "fleet-1", "open_pnl_pct": -1.0, "active": True, "funded": True},
            {"id": "fleet-2", "open_pnl_pct": -4.5, "active": True, "funded": True},
        ]
        baton = select_lead_fleet(fleets, current_lead_id=None)
        self.assertEqual(baton["lead_fleet_id"], "fleet-2")
        self.assertIn("profit_rescue", baton["receives"])
        self.assertIn("reserve_tailwind", baton["receives"])

    def test_baton_cooldown_blocks_handoff(self):
        now = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
        fleets = [
            {"id": "fleet-1", "open_pnl_pct": -2.0, "active": True, "funded": True},
            {"id": "fleet-2", "open_pnl_pct": -5.0, "active": True, "funded": True},
        ]
        baton = select_lead_fleet(
            fleets,
            current_lead_id="fleet-1",
            last_handoff_at=now - timedelta(minutes=5),
            now=now,
            cooldown_minutes=15,
            min_drawdown_margin_pct=0.25,
        )
        self.assertEqual(baton["lead_fleet_id"], "fleet-1")
        self.assertFalse(baton["handoff"])
        self.assertEqual(baton["reason"], "cooldown_guardrail")

    def test_baton_margin_guardrail(self):
        now = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
        fleets = [
            {"id": "fleet-1", "open_pnl_pct": -3.00, "active": True, "funded": True},
            {"id": "fleet-2", "open_pnl_pct": -3.10, "active": True, "funded": True},
        ]
        baton = select_lead_fleet(
            fleets,
            current_lead_id="fleet-1",
            last_handoff_at=now - timedelta(minutes=30),
            now=now,
            cooldown_minutes=15,
            min_drawdown_margin_pct=0.25,
        )
        self.assertEqual(baton["lead_fleet_id"], "fleet-1")
        self.assertFalse(baton["handoff"])
        self.assertEqual(baton["reason"], "margin_guardrail")

    def test_baton_handoff_when_cooldown_and_margin_clear(self):
        now = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
        fleets = [
            {"id": "fleet-1", "open_pnl_pct": -2.0, "active": True, "funded": True},
            {"id": "fleet-2", "open_pnl_pct": -5.0, "active": True, "funded": True},
        ]
        baton = select_lead_fleet(
            fleets,
            current_lead_id="fleet-1",
            last_handoff_at=now - timedelta(minutes=16),
            now=now,
        )
        self.assertEqual(baton["lead_fleet_id"], "fleet-2")
        self.assertTrue(baton["handoff"])
        self.assertEqual(baton["reason"], "deeper_drawdown")

    def test_execute_swaps_default_false_and_true_is_refused(self):
        cfg = load_config(DEFAULT_CONFIG)
        self.assertIs(cfg.get("execute_swaps"), False)
        report = run_once(cfg)
        self.assertFalse(report["execute_swaps"])
        self.assertTrue(report["dry_run"])
        bad = dict(cfg)
        bad["execute_swaps"] = True
        with self.assertRaises(RuntimeError):
            run_once(bad)

    def test_example_config_public_and_relative(self):
        raw = DEFAULT_CONFIG.read_text(encoding="utf-8")
        lowered = raw.lower()
        self.assertIsNone(re.search(r"(^|[^a-z])[a-z]:[\\/]", lowered))
        cfg = json.loads(raw)
        self.assertEqual(cfg["max_fleets"], 100)
        self.assertIs(cfg["execute_swaps"], False)
        self.assertEqual(cfg["shipyard_fund"]["off_the_top_pct"], 0.10)
        self.assertEqual(cfg["shipyard_fund"]["deployment_mode"], "ship_by_ship")
        self.assertEqual(cfg["shipyard_fund"]["hull_unit_usd"], 3.0)
        self.assertEqual(cfg["shipyard_fund"]["ata_rent_buffer_usd"], 0.35)
        self.assertEqual(cfg["shipyard_fund"]["ata_rent_sol_per_mint"], 0.00204)
        self.assertEqual(cfg["shipyard_fund"]["hulls_per_fleet"], 33)
        self.assertEqual(cfg["shipyard_fund"]["hulls_launched_in_current_fleet"], 0)
        self.assertEqual(cfg["shipyard_fund"]["fleet_unit_cost_usd"], 110)
        self.assertEqual(cfg["shipyard_fund"]["fleet_unit_usd"], 110.0)
        self.assertEqual(cfg["shipyard_fund"]["navy_cap_fleets"], 100)
        self.assertEqual(cfg["shipyard_fund"]["sweep_chunk_usd"], 3.0)
        self.assertEqual(cfg["shipyard_fund"]["jlusdc_park_chunk_usd"], 1.5)
        self.assertEqual(cfg["shipyard_fund"]["founder_funded_fleets"], 2)
        self.assertEqual(cfg["shipyard_fund"]["self_built_fleets"], 0)
        self.assertEqual(cfg["shipyard_fund"]["post_cap_mode"], "scale_fleet_size")
        self.assertIn("1 consolidated Solana wallet", cfg["shipyard_fund"]["note"])
        self.assertIn("100% pre-purchased spot inventory", cfg["shipyard_fund"]["note"])
        self.assertEqual(cfg["treasury_cycle"]["strcx_mint"], STRCX_MINT)
        self.assertEqual(cfg["treasury_cycle"]["jlusdc_mint"], JLUSDC_MINT)
        self.assertEqual(cfg["lead_fleet_baton"]["cooldown_minutes"], 15)
        self.assertEqual(cfg["lead_fleet_baton"]["min_drawdown_margin_pct"], 0.25)
        for fleet in cfg["fleets"]:
            _assert_safe_read_path(fleet["wallet_file"])
            self.assertFalse(str(fleet["wallet_file"]).startswith("/"))

    def test_harbor_capacity_and_bear_armor(self):
        fleets = [
            {"id": "fleet-1", "status": "at_sea", "funded": True},
            {"id": "fleet-2", "status": "docked", "funded": True},
        ]
        harbor = evaluate_harbor(fleets)
        self.assertEqual(harbor["capacity"], 100)
        self.assertEqual(harbor["at_sea"], 1)
        self.assertEqual(harbor["docked"], 1)
        self.assertEqual(harbor["open_berths"], 98)
        self.assertEqual(harbor["bear_armor_berths"][0], 91)
        self.assertEqual(harbor["bear_armor_berths"][-1], 100)

    def test_once_uses_lead_pnl_for_staged_launch(self):
        cfg = load_config(DEFAULT_CONFIG)
        cfg = json.loads(json.dumps(cfg))
        cfg["fleets"][0]["open_pnl_pct"] = 5.0
        cfg["fleets"][1]["open_pnl_pct"] = 6.0
        cfg["lead_fleet_baton"]["current_lead_id"] = None
        report = run_once(cfg)
        self.assertEqual(report["lead_fleet_id"], "fleet-1")
        self.assertTrue(report["staged_launch"]["launch_scouts"])
        self.assertEqual(report["staged_launch"]["scout_reason"], "win_momentum")
        self.assertFalse(report["staged_launch"]["launch_main"])
        self.assertTrue(report["not_financial_advice"])
        self.assertEqual(report["shipyard_fund"]["deployment_mode"], "ship_by_ship")
        self.assertEqual(report["shipyard_fund"]["hulls_per_fleet"], 33)


def run_self_test() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(HarborCoordinatorTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    total = result.testsRun
    failed = len(result.failures) + len(result.errors)
    print(f"{total - failed}/{total} passed")
    return 0 if result.wasSuccessful() else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "100-Fleet Harbor coordinator and 50/50 Shannon's Demon treasury engine. "
            "Dry-run default. Not financial advice."
        )
    )
    parser.add_argument("--once", action="store_true", help="evaluate one Harbor cycle (dry-run)")
    parser.add_argument("--self-test", action="store_true", help="run the built-in unit tests")
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG),
        help="path to coordinator config JSON (relative paths only)",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        return run_self_test()
    if args.once:
        cfg = load_config(Path(args.config))
        report = run_once(cfg)
        _print_once(report)
        return 0
    build_parser().print_help()
    print("\nNot financial advice.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
