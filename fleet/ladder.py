"""Geometric averaging-down ladder: 0.5x → 1x → 2x → 4x → 8x inside a 15% span."""
from __future__ import annotations

MULTIPLIERS = (0.5, 1.0, 2.0, 4.0, 8.0)
SPAN_PCT = 15.0
TAKE_GROSS_PCT = 1.25
TAKE_NET_PCT = 1.0
N_LAYERS = len(MULTIPLIERS)


def unit_from_budget(budget_usd: float) -> float:
    """1x unit so the full ladder (0.5+1+2+4+8 = 15.5x) fits in budget_usd."""
    total_x = sum(MULTIPLIERS)
    if budget_usd <= 0:
        raise ValueError("budget_usd must be positive")
    return float(budget_usd) / total_x


def layer_sizes(unit_usd: float) -> list:
    if unit_usd <= 0:
        raise ValueError("unit_usd must be positive")
    return [round(unit_usd * m, 6) for m in MULTIPLIERS]


def layer_gaps(span_pct: float = SPAN_PCT, n_layers: int = N_LAYERS) -> list:
    """Equal gaps so layer 1 → layer n spans span_pct. Returns n_layers-1 gaps as fractions."""
    if n_layers < 2:
        return []
    step = (float(span_pct) / 100.0) / (n_layers - 1)
    return [step] * (n_layers - 1)


def long_add_prices(entry_px: float, span_pct: float = SPAN_PCT) -> list:
    """Long adds walk DOWN from entry across the 15% span."""
    gaps = layer_gaps(span_pct)
    prices = [float(entry_px)]
    px = float(entry_px)
    for g in gaps:
        px = px * (1.0 - g)
        prices.append(px)
    return prices


def short_add_prices(entry_px: float, span_pct: float = SPAN_PCT) -> list:
    """Short adds (sell to open) walk UP from entry across the 15% span."""
    gaps = layer_gaps(span_pct)
    prices = [float(entry_px)]
    px = float(entry_px)
    for g in gaps:
        px = px * (1.0 + g)
        prices.append(px)
    return prices


def long_take_price(avg_px: float, gross_pct: float = TAKE_GROSS_PCT) -> float:
    """sell to close line: +1.25% gross (~+1.0% net after typical fees)."""
    return float(avg_px) * (1.0 + float(gross_pct) / 100.0)


def short_close_price(avg_px: float, gross_pct: float = TAKE_GROSS_PCT) -> float:
    """buy to close line: -1.25% gross (~+1.0% net after typical fees)."""
    return float(avg_px) * (1.0 - float(gross_pct) / 100.0)


def ladder_plan(budget_usd: float, entry_px: float, span_pct: float = SPAN_PCT) -> dict:
    unit = unit_from_budget(budget_usd)
    sizes = layer_sizes(unit)
    return {
        "multipliers": list(MULTIPLIERS),
        "unit_usd": round(unit, 6),
        "sizes_usd": sizes,
        "budget_usd": round(sum(sizes), 6),
        "span_pct": float(span_pct),
        "gaps": layer_gaps(span_pct),
        "long_add_prices": [round(p, 8) for p in long_add_prices(entry_px, span_pct)],
        "short_add_prices": [round(p, 8) for p in short_add_prices(entry_px, span_pct)],
        "take_gross_pct": TAKE_GROSS_PCT,
        "take_net_pct": TAKE_NET_PCT,
        "long_take_example": round(long_take_price(entry_px), 8),
        "short_close_example": round(short_close_price(entry_px), 8),
    }
