"""Fleet state schema on disk. Never stores private keys or seed phrases."""
from __future__ import annotations

import json
import os
from pathlib import Path

from fleet.funding import phase1_vanguard
from fleet.mints import JUP
from fleet.nested import empty_ship_book
from fleet.strcx import empty_reserve

SCHEMA_VERSION = 2


def fleet_paths(base: Path) -> dict:
    base = Path(base)
    state = base / "state"
    return {
        "base": base,
        "state": state,
        "fleet": state / "fleet.json",
        "tape": state / "fleet-tape.jsonl",
        "config": base / "config.fleet.json",
        "halt": state / "HALT.json",
        "pause": state / "PAUSE.json",
    }


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def append_jsonl(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, separators=(",", ":")) + "\n")


def default_fleet_state(price: float = 0.25) -> dict:
    plan = phase1_vanguard(price=price)
    ships = {}
    for s in plan["ships"]:
        ships[s["name"]] = {
            "name": s["name"],
            "symbol": "JUP",
            "mint": JUP,
            "decimals": 6,
            "address": "",
            "enabled": True,
            "funding": {
                "long_usdc": s["long"]["fund_usdc"],
                "short_spot_usd": s["short_v2"]["fund_spot_usd"],
                "sol_gas": s["gas"]["sol"],
                "split": "50/50",
            },
            "book": empty_ship_book(s["name"], "JUP", JUP, 6),
        }
    return {
        "schema": SCHEMA_VERSION,
        "phase": 1,
        "mode": "dry-run",
        "live": False,
        "ships": ships,
        "reserves": {
            "usdc_liquid": {"usd": 0.0, "mint_decimals": 6},
            "strcx": empty_reserve(),
        },
        "tape": [],
        "path": "vanguard",
        "fleet_id": 1,
        "fleets": [{"id": 1, "path": "vanguard", "baseline_usd": 20.0, "ship_count": 3}],
        "deployed": False,
        "baseline_usd": 20.0,
        "onboarding": {
            "stage": "fund",
            "path": "vanguard",
            "target_usd": 20.0,
            "deposited_usd": 0.0,
        },
        "balances": {},
        "keys_backed_up": False,
        "rpc_url": "",
    }


def load_fleet(base: Path) -> dict:
    p = fleet_paths(base)
    data = load_json(p["fleet"])
    if not data:
        data = default_fleet_state()
        save_json(p["fleet"], data)
    return data


def save_fleet(base: Path, data: dict) -> None:
    save_json(fleet_paths(base)["fleet"], data)


def record_tape(base: Path, row: dict) -> None:
    """Closed-trade tape. Dry-run rows never carry a real signature."""
    clean = dict(row)
    if clean.get("mode") == "dry-run" or not clean.get("sig"):
        clean["sig"] = None
        clean["solscan"] = "dry-run — no tx"
        clean["mode"] = "dry-run"
    append_jsonl(fleet_paths(base)["tape"], clean)
    fleet = load_fleet(base)
    fleet.setdefault("tape", []).append(clean)
    fleet["tape"] = fleet["tape"][-200:]
    save_fleet(base, fleet)
