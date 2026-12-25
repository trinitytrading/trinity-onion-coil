"""Safe SPL unit conversion and cost/slippage guards.

A 6-decimal mint sized as if it had 9 decimals (or the reverse) drifts by 1,000×.
All conversions take the mint's own decimals. USDC notionals stay 6 decimals.
"""
from __future__ import annotations

import math
from typing import Optional

from fleet.mints import MintError, USDC, known_decimals

USDC_DECIMALS = 6


def ui_to_raw(amount_ui: float, decimals: int) -> int:
    if decimals is None:
        raise MintError("decimals are required; refusing to guess")
    d = int(decimals)
    if d < 0 or d > 18:
        raise MintError(f"decimals {d} is outside 0..18")
    if amount_ui < 0:
        raise MintError("amount must be >= 0")
    return int(math.floor(float(amount_ui) * (10 ** d) + 1e-12))


def raw_to_ui(amount_raw: int, decimals: int) -> float:
    if decimals is None:
        raise MintError("decimals are required; refusing to guess")
    d = int(decimals)
    if d < 0 or d > 18:
        raise MintError(f"decimals {d} is outside 0..18")
    return int(amount_raw) / float(10 ** d)


def usdc_ui_to_raw(amount_usd: float) -> int:
    return ui_to_raw(amount_usd, USDC_DECIMALS)


def sell_raw_amount(token_ui: float, mint: str, decimals: int) -> int:
    """Token amount for a sell (sell to close / sell to open). Uses THIS mint's decimals."""
    known = known_decimals(mint)
    if known is not None and int(decimals) != known:
        raise MintError(f"sell size refused: {mint} decimals {decimals} != verified {known}")
    return ui_to_raw(token_ui, decimals)


def drift_ratio(amount_ui: float, true_decimals: int, wrong_decimals: int) -> float:
    """How many times larger/smaller a wrong-decimal raw size is versus the true raw size."""
    good = ui_to_raw(amount_ui, true_decimals)
    bad = ui_to_raw(amount_ui, wrong_decimals)
    if good == 0:
        return 0.0 if bad == 0 else float("inf")
    return bad / good


def assert_no_thousand_x_drift(amount_ui: float = 1.0) -> None:
    """Prove 6-decimal vs 9-decimal sizing never silently looks equal."""
    raw6 = ui_to_raw(amount_ui, 6)
    raw9 = ui_to_raw(amount_ui, 9)
    if raw6 == raw9:
        raise AssertionError("6-decimal and 9-decimal raw sizes must not be equal")
    ratio = raw9 / raw6
    if abs(ratio - 1000.0) > 1e-9:
        raise AssertionError(f"9 vs 6 decimal raw ratio is {ratio}, expected 1000")
    # Using 9 on a 6-decimal token would try to sell 1000× too many raw units.
    if sell_raw_amount(amount_ui, "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", 6) != raw6:
        raise AssertionError("JUP sell raw size must use 6 decimals")
    try:
        sell_raw_amount(amount_ui, "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", 9)
    except MintError:
        pass
    else:
        raise AssertionError("JUP sell with 9 decimals must be refused")


def implied_slippage_bps(quote_px: float, mark_px: float, side: str) -> float:
    if mark_px <= 0 or quote_px <= 0:
        raise MintError("prices must be positive")
    if side == "buy":
        return max(0.0, (quote_px / mark_px - 1.0) * 10_000)
    if side == "sell":
        return max(0.0, (1.0 - quote_px / mark_px) * 10_000)
    raise MintError("side must be buy or sell")


def cost_slippage_guard(
    quote_px: float,
    mark_px: float,
    side: str,
    max_slippage_bps: float = 50.0,
    fee_bps: float = 10.0,
    max_cost_bps: Optional[float] = None,
) -> dict:
    """Refuse a quote whose slippage or all-in cost exceeds the configured caps."""
    slip = implied_slippage_bps(quote_px, mark_px, side)
    cost = slip + float(fee_bps)
    cap_cost = float(max_cost_bps if max_cost_bps is not None else max_slippage_bps + fee_bps)
    ok = slip <= float(max_slippage_bps) + 1e-9 and cost <= cap_cost + 1e-9
    return {
        "ok": ok,
        "side": side,
        "quote_px": quote_px,
        "mark_px": mark_px,
        "slippage_bps": round(slip, 6),
        "fee_bps": float(fee_bps),
        "cost_bps": round(cost, 6),
        "max_slippage_bps": float(max_slippage_bps),
        "max_cost_bps": cap_cost,
        "reason": None if ok else (
            f"cost/slippage guard: {side} quote {quote_px:.8f} vs mark {mark_px:.8f} "
            f"slip {slip:.2f} bps cost {cost:.2f} bps exceeds "
            f"slip {max_slippage_bps} / cost {cap_cost}"
        ),
    }


def require_guard(result: dict) -> dict:
    if not result.get("ok"):
        raise MintError(result.get("reason") or "cost/slippage guard refused the quote")
    return result
