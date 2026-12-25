"""Deterministic strategy simulator, backtest, walk-forward, and compounding projection.

Every number produced here is Simulated / Example Data — Not financial advice.
Simulated rows never carry a real on-chain signature (tx_signature is always null).
"""
from __future__ import annotations

import math
from copy import deepcopy

from fleet.allocator import path_spec
from fleet.ladder import MULTIPLIERS, SPAN_PCT, TAKE_GROSS_PCT, layer_sizes, unit_from_budget

LABEL = "Simulated / Example Data — Not financial advice."
REGIMES = ("bull", "bear", "sideways", "crash_heal")
WINDOWS = (90, 180, 365)
FEE_USD = 0.002
START_PX = 0.25
MIN_TAKE_PCT = 0.75
MIN_STEP_PCT = 1.5
MIN_SPAN_PCT = 8.0
COOLDOWN_DAYS = 1
TRINITY_DEFAULT = {
    "take_gross_pct": 1.25,
    "span_pct": 15.0,
    "multipliers": [0.5, 1.0, 2.0, 4.0, 8.0],
    "max_nested": 9,
    "fee_bps": 25.0,
    "strcx_pct": 0.0,
    "capital_usd": None,
    "mode": "trinity_default",
}


class StrategyError(ValueError):
    pass


def safety_floors(fee_bps: float = 25.0, span_pct: float = 15.0, n_layers: int = 5) -> dict:
    fee_pct = float(fee_bps) / 100.0
    take_floor = max(MIN_TAKE_PCT, 3.0 * fee_pct)
    steps = max(int(n_layers) - 1, 1)
    step = float(span_pct) / steps
    return {
        "min_step_pct": MIN_STEP_PCT,
        "min_span_pct": MIN_SPAN_PCT,
        "min_take_pct": MIN_TAKE_PCT,
        "take_floor_pct": round(take_floor, 6),
        "step_pct": round(step, 6),
        "cooldown_days": COOLDOWN_DAYS,
        "price_separation_pct": MIN_STEP_PCT,
        "note": (
            f"Anti-add-loop floors: step >= {MIN_STEP_PCT}%, span >= {MIN_SPAN_PCT}%, "
            f"take >= max({MIN_TAKE_PCT}%, 3× fee), cooldown {COOLDOWN_DAYS} day."
        ),
    }


def trinity_default() -> dict:
    return dict(TRINITY_DEFAULT, multipliers=list(TRINITY_DEFAULT["multipliers"]))


def validate_strategy(raw=None) -> dict:
    src = trinity_default()
    if raw:
        src.update({k: raw[k] for k in raw if k in src or k == "multipliers"})
    take = float(src.get("take_gross_pct", 1.25))
    span = float(src.get("span_pct", 15.0))
    nested = int(src.get("max_nested", 9))
    fee = float(src.get("fee_bps", 25.0))
    strcx = float(src.get("strcx_pct") or 0.0)
    mult = src.get("multipliers") or list(MULTIPLIERS)
    if isinstance(mult, str):
        mult = [float(x.strip()) for x in mult.split(",") if x.strip()]
    mult = [float(x) for x in mult]
    cap = src.get("capital_usd")
    cap = None if cap in (None, "", 0, 0.0) else float(cap)
    if not (0.1 <= take <= 20):
        raise StrategyError("gross take-profit % must be between 0.1 and 20")
    if not (1.0 <= span <= 50):
        raise StrategyError("drawdown span % must be between 1 and 50")
    floors = safety_floors(fee, span, len(mult))
    if span + 1e-12 < MIN_SPAN_PCT:
        raise StrategyError(f"drawdown span {span}% is below the {MIN_SPAN_PCT}% anti-add-loop floor")
    if floors["step_pct"] + 1e-12 < MIN_STEP_PCT:
        raise StrategyError(
            f"add-level step {floors['step_pct']:.3f}% is below the {MIN_STEP_PCT}% minimum spacing floor"
        )
    if take + 1e-12 < floors["take_floor_pct"]:
        raise StrategyError(
            f"gross take-profit {take}% is below the fee+slippage floor {floors['take_floor_pct']}%"
        )
    if not mult or any(m <= 0 for m in mult) or len(mult) > 12:
        raise StrategyError("geometric multipliers must be 1..12 positive numbers")
    if not (2 <= nested <= 9):
        raise StrategyError("max nested layers must be 2..9")
    if not (0 <= fee <= 200):
        raise StrategyError("fee/slippage bps must be 0..200")
    if not (0 <= strcx <= 50):
        raise StrategyError("STRCx reserve % must be 0..50")
    if cap is not None and cap <= 0:
        raise StrategyError("fleet capital must be positive")
    mode = "custom" if raw and any(
        raw.get(k) not in (None, "", TRINITY_DEFAULT.get(k)) for k in ("take_gross_pct", "span_pct", "max_nested", "fee_bps", "strcx_pct")
    ) or (mult != list(TRINITY_DEFAULT["multipliers"])) else "trinity_default"
    if raw and raw.get("mode") == "custom":
        mode = "custom"
    return {
        "take_gross_pct": take,
        "span_pct": span,
        "multipliers": mult,
        "max_nested": nested,
        "fee_bps": fee,
        "strcx_pct": strcx,
        "capital_usd": cap,
        "mode": mode,
        "floors": safety_floors(fee, span, len(mult)),
    }


def clamp_strategy(raw=None) -> dict:
    """Raise any value that sits under a safety floor, then validate."""
    src = trinity_default()
    if raw:
        src.update({k: raw[k] for k in raw if k in src or k == "multipliers"})
    fee = float(src.get("fee_bps", 25.0))
    mult = src.get("multipliers") or list(MULTIPLIERS)
    if isinstance(mult, str):
        mult = [float(x.strip()) for x in mult.split(",") if x.strip()]
    n = max(len(mult), 1)
    span_floor = max(MIN_SPAN_PCT, MIN_STEP_PCT * max(n - 1, 1))
    take_floor = max(MIN_TAKE_PCT, 3.0 * fee / 100.0)
    src["span_pct"] = max(float(src.get("span_pct", 15.0)), span_floor)
    src["take_gross_pct"] = max(float(src.get("take_gross_pct", 1.25)), take_floor)
    src["multipliers"] = mult
    src["fee_bps"] = fee
    return validate_strategy(src)


def recent_atr_pct(series: list) -> float:
    """Average absolute daily move as a percent of price."""
    if len(series) < 2:
        return 1.0
    acc = 0.0
    n = 0
    prev = float(series[0]["price"])
    for row in series[1:]:
        px = float(row["price"])
        if prev > 0:
            acc += abs(px - prev) / prev * 100.0
            n += 1
        prev = px
    return acc / max(n, 1)


def save_strategy_config(base, strategy: dict) -> dict:
    """Save validated strategy to local config.json and config.fleet.json. Dry-run stays ON."""
    import json
    from pathlib import Path
    base = Path(base)
    strat = validate_strategy(strategy)
    for name in ("config.json", "config.fleet.json"):
        path = base / name
        cfg = {}
        if path.exists():
            cfg = json.loads(path.read_text(encoding="utf-8"))
        elif name == "config.fleet.json" and (base / "config.fleet.example.json").exists():
            cfg = json.loads((base / "config.fleet.example.json").read_text(encoding="utf-8"))
        elif name == "config.json" and (base / "config.example.json").exists():
            cfg = json.loads((base / "config.example.json").read_text(encoding="utf-8"))
        cfg["live"] = False
        cfg["dry_run"] = True
        cfg["strategy"] = {
            "take_gross_pct": strat["take_gross_pct"],
            "span_pct": strat["span_pct"],
            "multipliers": strat["multipliers"],
            "max_nested": strat["max_nested"],
            "fee_bps": strat["fee_bps"],
            "strcx_pct": strat["strcx_pct"],
            "capital_usd": strat["capital_usd"],
        }
        path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "live": False, "dry_run": True, "strategy": strat,
            "note": "Saved validated strategy to local config.json. Dry-run stays ON."}


def _rng(seed: int):
    x = seed & 0xFFFFFFFF

    def nxt():
        nonlocal x
        x = (1664525 * x + 1013904223) & 0xFFFFFFFF
        return x / 0xFFFFFFFF

    return nxt


def generate_series(regime: str = "sideways", days: int = 90, vol: float = 1.0, seed: int = 7) -> list:
    regime = (regime or "sideways").lower().replace("-", "_").replace(" ", "_")
    if regime in ("crash", "crash_and_recover", "crash_self_heal"):
        regime = "crash_heal"
    if regime not in REGIMES:
        raise ValueError("regime must be bull, bear, sideways, or crash_heal")
    days = int(days)
    vol = float(vol)
    rnd = _rng(int(seed) + days * 13 + int(vol * 10))
    px = START_PX
    out = []
    for d in range(days):
        shock = (rnd() - 0.5) * 0.012 * vol
        if regime == "bull":
            drift = 0.0018
        elif regime == "bear":
            drift = -0.0016
        elif regime == "sideways":
            drift = 0.004 * math.sin(d / 6.0) * vol * 0.15
        else:
            # Crash-and-recover: drop through day 18, then heal.
            if d < 18:
                drift = -0.012 * vol
            elif d < 40:
                drift = 0.010 * vol
            else:
                drift = 0.0012
        px = max(0.02, px * (1.0 + drift + shock))
        out.append({"day": d, "price": round(px, 6)})
    return out


def _capital(path: str, custom_usd=None) -> tuple:
    if custom_usd not in (None, "", 0, 0.0):
        cap = float(custom_usd)
        ships = 3 if cap < 60 else 30
        return "custom", cap, ships
    spec = path_spec(path or "vanguard")
    return spec["id"], spec["baseline_usd"], spec["ships"]


def _empty_book():
    return {
        "long_layers": [],
        "short_layers": [],
        "nested": 1,
        "parked": False,
        "last_long_add_day": None,
        "last_short_add_day": None,
    }


def run_simulation(
    regime: str = "sideways",
    days: int = 90,
    vol: float = 1.0,
    path: str = "vanguard",
    custom_usd=None,
    seed: int = 7,
    step_limit: int | None = None,
    strategy=None,
) -> dict:
    strat = validate_strategy(strategy)
    if strat.get("capital_usd"):
        custom_usd = strat["capital_usd"]
    path_id, capital, ships = _capital(path, custom_usd)
    series = generate_series(regime, days, vol, seed)
    if step_limit is not None:
        series = series[: max(1, int(step_limit))]
    reserve = capital * (strat["strcx_pct"] / 100.0)
    tradable = max(capital - reserve, 1.0)
    per_ship = tradable / max(ships, 1)
    long_budget = per_ship * 0.45
    short_budget = per_ship * 0.45
    mult = tuple(strat["multipliers"])
    unit_l = max(long_budget, 0.5) / sum(mult)
    unit_s = max(short_budget, 0.5) / sum(mult)
    sizes_l = [round(unit_l * m, 6) for m in mult]
    sizes_s = [round(unit_s * m, 6) for m in mult]
    fee_bps = strat["fee_bps"]
    max_nested = strat["max_nested"]
    span = strat["span_pct"] / 100.0
    add_gap = max(span / max(len(mult) - 1, 1), MIN_STEP_PCT / 100.0)

    books = [_empty_book() for _ in range(ships)]
    cash = capital
    equity = []
    fills = []
    nested_spawned = 0
    fees = 0.0
    realized = 0.0
    peak = capital
    max_dd = 0.0
    take = strat["take_gross_pct"] / 100.0

    def fee_on(usd):
        return abs(float(usd)) * fee_bps / 10000.0

    def mark(px):
        val = cash
        for b in books:
            for ly in b["long_layers"]:
                val += ly["tokens"] * px
            for ly in b["short_layers"]:
                val += ly["usd"] - ly["tokens"] * px
        return val

    for row in series:
        px = row["price"]
        day = row["day"]
        for i, b in enumerate(books):
            # Crash regime: park outer long after a deep dip and spawn inner coils.
            if regime == "crash_heal" and b["long_layers"] and not b["parked"]:
                avg = sum(x["usd"] for x in b["long_layers"]) / max(sum(x["tokens"] for x in b["long_layers"]), 1e-12)
                if px < avg * (1.0 - span * 0.55) and b["nested"] < max_nested:
                    b["parked"] = True
                    b["nested"] += 1
                    nested_spawned += 1
                    # Inner coil starts a fresh small long with remaining cash slice.
                    usd = sizes_l[0]
                    if cash >= usd:
                        tokens = usd / px
                        b["long_layers"].append({"usd": usd, "tokens": tokens, "px": px, "inner": b["nested"]})
                        fee = fee_on(usd)
                        cash -= usd + fee
                        fees += fee
                        b["last_long_add_day"] = day
                        fills.append(_fill(day, i, "sell to open" if False else "buy", "nested inner long starter", usd, px))

            # Long starter / add
            if not b["long_layers"]:
                usd = sizes_l[0]
                fee = fee_on(usd)
                if cash >= usd + fee:
                    tokens = usd / px
                    b["long_layers"].append({"usd": usd, "tokens": tokens, "px": px, "inner": 1})
                    cash -= usd + fee
                    fees += fee
                    b["last_long_add_day"] = day
                    fills.append(_fill(day, i, "buy", "long starter", usd, px))
            else:
                held = sum(x["tokens"] for x in b["long_layers"])
                spent = sum(x["usd"] for x in b["long_layers"])
                avg = spent / held
                if px >= avg * (1.0 + take):
                    proceeds = held * px
                    fee = fee_on(proceeds)
                    pnl = proceeds - spent - fee
                    cash += proceeds - fee
                    fees += fee
                    realized += pnl
                    fills.append(_fill(day, i, "sell to close", "long take", proceeds, px, pnl))
                    b["long_layers"] = []
                    b["parked"] = False
                    b["last_long_add_day"] = None
                elif (
                    len(b["long_layers"]) < len(mult)
                    and px <= b["long_layers"][-1]["px"] * (1.0 - add_gap)
                    and (b["last_long_add_day"] is None or day - b["last_long_add_day"] >= COOLDOWN_DAYS)
                ):
                    usd = sizes_l[min(len(b["long_layers"]), len(sizes_l) - 1)]
                    fee = fee_on(usd)
                    if cash >= usd + fee:
                        tokens = usd / px
                        b["long_layers"].append({"usd": usd, "tokens": tokens, "px": px, "inner": b["nested"]})
                        cash -= usd + fee
                        fees += fee
                        b["last_long_add_day"] = day
                        fills.append(_fill(day, i, "buy", "long add", usd, px))

            # Short starter / add / close. Needs spot inventory conceptually; simulation tracks token short.
            if not b["short_layers"]:
                usd = sizes_s[0]
                tokens = usd / px
                b["short_layers"].append({"usd": usd, "tokens": tokens, "px": px})
                fee = fee_on(usd)
                cash += usd - fee
                fees += fee
                b["last_short_add_day"] = day
                fills.append(_fill(day, i, "sell to open", "short_v2 starter", usd, px))
            else:
                sold = sum(x["tokens"] for x in b["short_layers"])
                got = sum(x["usd"] for x in b["short_layers"])
                avg = got / sold
                if px <= avg * (1.0 - take):
                    cost = sold * px
                    fee = fee_on(cost)
                    pnl = got - cost - fee
                    cash -= cost + fee
                    fees += fee
                    realized += pnl
                    fills.append(_fill(day, i, "buy to close", "short_v2 take", cost, px, pnl))
                    b["short_layers"] = []
                    b["last_short_add_day"] = None
                elif (
                    len(b["short_layers"]) < len(mult)
                    and px >= b["short_layers"][-1]["px"] * (1.0 + add_gap)
                    and (b["last_short_add_day"] is None or day - b["last_short_add_day"] >= COOLDOWN_DAYS)
                ):
                    usd = sizes_s[min(len(b["short_layers"]), len(sizes_s) - 1)]
                    tokens = usd / px
                    b["short_layers"].append({"usd": usd, "tokens": tokens, "px": px})
                    fee = fee_on(usd)
                    cash += usd - fee
                    fees += fee
                    b["last_short_add_day"] = day
                    fills.append(_fill(day, i, "sell to open", "short_v2 add", usd, px))

        eq = mark(px)
        peak = max(peak, eq)
        dd = (peak - eq) / peak if peak else 0.0
        max_dd = max(max_dd, dd)
        equity.append({"day": day, "price": px, "equity": round(eq, 6)})

    closes = [f for f in fills if f["side"] in ("sell to close", "buy to close")]
    end_eq = equity[-1]["equity"] if equity else capital
    proj = projection(capital, realized, max(len(series), 1), end_eq)
    return {
        "label": LABEL,
        "simulated": True,
        "not_financial_advice": True,
        "regime": regime if regime != "crash_heal" else "crash_heal",
        "days": len(series),
        "vol": vol,
        "path": path_id,
        "capital_usd": capital,
        "ships": ships,
        "series": series,
        "equity": equity,
        "fills": fills[-80:],
        "fill_count": len(fills),
        "closes": len(closes),
        "sell_to_close": sum(1 for f in closes if f["side"] == "sell to close"),
        "buy_to_close": sum(1 for f in closes if f["side"] == "buy to close"),
        "realized_pl": round(realized, 6),
        "fees": round(fees, 6),
        "max_drawdown": round(max_dd, 6),
        "nested_spawned": nested_spawned,
        "end_equity": round(end_eq, 6),
        "projection": proj,
        "tx_signature": None,
        "strategy": strat,
        "net_pl": round(realized, 6),
    }


def _fill(day, ship_i, side, what, usd, px, pnl=None):
    return {
        "day": day,
        "ship": ship_i + 1,
        "side": side,
        "what": what,
        "usd": round(usd, 6),
        "price": px,
        "pnl": None if pnl is None else round(pnl, 6),
        "tx_signature": None,
        "solscan": "simulated — no tx",
        "label": LABEL,
    }


def projection(capital: float, realized: float, days: int, end_equity: float) -> dict:
    capital = float(capital)
    days = max(int(days), 1)
    # Use realized pace if positive, else mark-to-market pace. Transparent, not a promise.
    pace = realized / days
    if pace <= 0:
        pace = max((end_equity - capital) / days, 0.0)
    def eta(mult):
        target = capital * mult
        need = max(target - capital, 0.0)
        if pace <= 1e-12:
            return None
        return int(math.ceil(need / pace))
    return {
        "label": LABEL,
        "capital_usd": capital,
        "daily_pace_usd": round(pace, 6),
        "eta_days_2x": eta(2.0),
        "eta_days_4x": eta(4.0),
        "note": "Compounding ETA is a straight-line example from this simulated window, not a forecast.",
    }


def run_backtest(regime="sideways", days=90, vol=1.0, path="vanguard", custom_usd=None, seed=7, strategy=None) -> dict:
    out = run_simulation(regime, days, vol, path, custom_usd, seed, strategy=strategy)
    out["kind"] = "backtest"
    out["window_days"] = days
    return out


def walk_forward(path="vanguard", custom_usd=None, vol=1.0, seed=7, strategy=None) -> dict:
    windows = []
    for days in WINDOWS:
        for regime in ("bull", "bear", "sideways"):
            windows.append(run_backtest(regime, days, vol, path, custom_usd, seed + days, strategy=strategy))
    return {
        "label": LABEL,
        "kind": "walk_forward",
        "simulated": True,
        "windows": [
            {
                "regime": w["regime"],
                "days": w["days"],
                "closes": w["closes"],
                "sell_to_close": w["sell_to_close"],
                "buy_to_close": w["buy_to_close"],
                "realized_pl": w["realized_pl"],
                "fees": w["fees"],
                "max_drawdown": w["max_drawdown"],
                "nested_spawned": w["nested_spawned"],
                "end_equity": w["end_equity"],
                "projection": w["projection"],
                "tx_signature": None,
                "label": LABEL,
            }
            for w in windows
        ],
        "tx_signature": None,
    }


def compare_strategies(regime="sideways", days=90, vol=1.0, path="vanguard", custom_usd=None, strategy=None, seed=7) -> dict:
    default = run_backtest(regime, days, vol, path, custom_usd, seed, strategy=trinity_default())
    custom = run_backtest(regime, days, vol, path, custom_usd, seed, strategy=strategy or trinity_default())
    def row(rep):
        return {
            "closes": rep["closes"],
            "net_pl": rep["realized_pl"],
            "fees": rep["fees"],
            "max_drawdown": rep["max_drawdown"],
            "nested_spawned": rep["nested_spawned"],
            "eta_days_2x": (rep.get("projection") or {}).get("eta_days_2x"),
            "strategy": rep.get("strategy"),
            "label": LABEL,
            "tx_signature": None,
        }
    return {
        "label": LABEL,
        "kind": "compare",
        "regime": regime,
        "days": days,
        "trinity_default": row(default),
        "custom": row(custom),
        "tx_signature": None,
    }


def optimize_recent_days(
    regime="sideways",
    days=90,
    vol=1.0,
    path="vanguard",
    custom_usd=None,
    strategy=None,
    seed=7,
) -> dict:
    """Scan recent ATR and propose span/take. Preview only; never auto-applies."""
    days = int(days or 90)
    series = generate_series(regime, days, vol, seed)
    recent_n = min(len(series), max(14, min(days, 30)))
    window = series[-recent_n:]
    atr = recent_atr_pct(window)
    hi = max(r["price"] for r in window)
    lo = min(r["price"] for r in window)
    range_pct = (hi - lo) / max(window[0]["price"], 1e-12) * 100.0
    try:
        base = validate_strategy(strategy) if strategy else validate_strategy()
    except StrategyError:
        base = clamp_strategy(strategy or {})
    n = len(base["multipliers"])
    fee = base["fee_bps"]
    span_floor = max(MIN_SPAN_PCT, MIN_STEP_PCT * max(n - 1, 1))
    take_floor = max(MIN_TAKE_PCT, 3.0 * fee / 100.0)
    proposed_span = max(span_floor, min(40.0, max(range_pct * 0.55, 10.0 + atr * 6.0)))
    proposed_take = max(take_floor, min(4.0, max(atr * 1.4, 0.85 + atr * 0.35)))
    candidate = clamp_strategy({
        "take_gross_pct": round(proposed_take, 3),
        "span_pct": round(proposed_span, 2),
        "multipliers": base["multipliers"],
        "max_nested": base["max_nested"],
        "fee_bps": fee,
        "strcx_pct": base["strcx_pct"],
        "capital_usd": base.get("capital_usd"),
        "mode": "custom",
    })
    preview = compare_strategies(regime, days, vol, path, custom_usd, candidate, seed)
    return {
        "label": LABEL,
        "kind": "optimize_recent",
        "simulated": True,
        "applied": False,
        "regime": regime,
        "days": days,
        "window_days": recent_n,
        "atr_pct": round(atr, 4),
        "range_pct": round(range_pct, 4),
        "floors": candidate["floors"],
        "candidate": candidate,
        "trinity_default": preview["trinity_default"],
        "optimized": preview["custom"],
        "note": (
            "Preview only. Apply Optimized Candidate loads the values; "
            "Save to Local Fleet Config writes them. Dry-run stays ON. "
            + LABEL
        ),
        "tx_signature": None,
    }


def live_step(state: dict | None, regime="sideways", vol=1.0, path="vanguard", custom_usd=None, seed=7, strategy=None) -> dict:
    """Advance a step simulator by one day. State is a small dict the UI can round-trip."""
    state = deepcopy(state) if state else {"day": 0, "regime": regime, "vol": vol, "path": path, "custom_usd": custom_usd, "seed": seed}
    day = int(state.get("day") or 0) + 1
    snap = run_simulation(
        state.get("regime") or regime,
        day,
        float(state.get("vol") or vol),
        state.get("path") or path,
        state.get("custom_usd", custom_usd),
        int(state.get("seed") or seed),
        strategy=state.get("strategy") or strategy,
    )
    snap["kind"] = "live_step"
    snap["step"] = day
    state["day"] = day
    snap["state"] = state
    return snap
