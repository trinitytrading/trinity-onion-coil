#!/usr/bin/env python3
"""Solana Sailors Fleet Kit unit tests. Offline. No keys, no live sends.

  python tests/test_fleet_kit.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fleet.allocator import (
    allocate_capital, apply_allocation_to_fleet, armada_unlock, funding_prompt,
    horizontal_recommendation,
)
from fleet.engine import park_and_spawn, simulate_ship_cycle
from fleet.funding import phase1_vanguard, phase2_armada_scaffold, ship_funding
from fleet.ladder import MULTIPLIERS, SPAN_PCT, ladder_plan, long_add_prices, short_add_prices
from fleet.mints import (
    JUP, STRCX, USDC, WSOL, MintError, fetch_mint_decimals, mint_account_bytes,
    parse_mint_decimals_from_account_data, resolve_decimals, rpc_fixture,
)
from fleet.nested import MAX_NEST, empty_ship_book, inspect_book, pause_coil, spawn_nested, apply_inner_profit, mark_parked
from fleet.planner import plan_phase1, plan_strcx
from fleet.sizing import (
    assert_no_thousand_x_drift, cost_slippage_guard, drift_ratio, raw_to_ui,
    sell_raw_amount, ui_to_raw,
)
from fleet.state import default_fleet_state, load_fleet, save_fleet
from fleet.strcx import accounting, credit, empty_reserve, simulate_allocate, verify_strcx
import onion_runner as R

ROWS = []


def check(group, label, cond, extra=""):
    ROWS.append((group, label, bool(cond)))
    print(("PASS " if cond else "FAIL ") + f"[{group}] {label}" + (f"  [{extra}]" if extra and not cond else ""))


# ----- decimals -----
g = "decimals"
check(g, "JUP registry is 6", resolve_decimals(JUP)["decimals"] == 6)
check(g, "USDC registry is 6", resolve_decimals(USDC)["decimals"] == 6)
check(g, "SOL/WSOL registry is 9", resolve_decimals(WSOL)["decimals"] == 9)
check(g, "STRCx registry is 8", resolve_decimals(STRCX)["decimals"] == 8)
try:
    resolve_decimals(JUP, 9)
    check(g, "JUP config 9 is refused", False)
except MintError:
    check(g, "JUP config 9 is refused", True)
try:
    resolve_decimals("FakeMint111111111111111111111111111111111", None, require_verified=True)
    check(g, "unverified mint is never invented", False)
except MintError:
    check(g, "unverified mint is never invented", True)
raw = mint_account_bytes(6)
check(g, "mint account offset 44 reads 6", parse_mint_decimals_from_account_data(raw) == 6)
check(g, "mint account offset 44 reads 8", parse_mint_decimals_from_account_data(mint_account_bytes(8)) == 8)
rpc = rpc_fixture({JUP: 6, USDC: 6, WSOL: 9, STRCX: 8})
check(g, "getTokenSupply fixture JUP=6", fetch_mint_decimals(JUP, rpc) == 6)
check(g, "getTokenSupply fixture STRCx=8", fetch_mint_decimals(STRCX, rpc) == 8)
check(g, "chain resolve STRCx", resolve_decimals(STRCX, 8, rpc=rpc)["source"] == "chain")
try:
    resolve_decimals(JUP, 6, rpc=rpc_fixture({JUP: 9}))
    check(g, "chain mismatch vs registry refused", False)
except MintError:
    check(g, "chain mismatch vs registry refused", True)
check(g, "runner resolve JUP 6", R.resolve_token_decimals(R.JUP_MINT, 6) == 6)
try:
    R.resolve_token_decimals(R.JUP_MINT, 9)
    check(g, "runner refuses JUP 9", False)
except SystemExit:
    check(g, "runner refuses JUP 9", True)

# ----- sizing / 1000x -----
g = "sizing"
check(g, "1.0 token at 6 decimals = 1_000_000 raw", ui_to_raw(1.0, 6) == 1_000_000)
check(g, "1.0 token at 9 decimals = 1_000_000_000 raw", ui_to_raw(1.0, 9) == 1_000_000_000)
check(g, "1.0 STRCx at 8 decimals = 100_000_000 raw", ui_to_raw(1.0, 8) == 100_000_000)
check(g, "9 vs 6 drift ratio is 1000", abs(drift_ratio(1.0, 6, 9) - 1000.0) < 1e-12)
check(g, "6 vs 9 drift ratio is 0.001", abs(drift_ratio(1.0, 9, 6) - 0.001) < 1e-12)
try:
    assert_no_thousand_x_drift(1.0)
    check(g, "assert_no_thousand_x_drift passes", True)
except Exception as e:
    check(g, "assert_no_thousand_x_drift passes", False, str(e))
try:
    sell_raw_amount(1.0, JUP, 9)
    check(g, "JUP sell with 9 decimals refused", False)
except MintError:
    check(g, "JUP sell with 9 decimals refused", True)
check(g, "JUP sell with 6 decimals", sell_raw_amount(1.25, JUP, 6) == 1_250_000)
check(g, "raw_to_ui round trip 6", abs(raw_to_ui(1_250_000, 6) - 1.25) < 1e-12)
ok = cost_slippage_guard(0.2501, 0.25, "buy", max_slippage_bps=50)
bad = cost_slippage_guard(0.26, 0.25, "buy", max_slippage_bps=50)
check(g, "tight quote passes cost/slippage guard", ok["ok"], ok)
check(g, "wide quote fails cost/slippage guard", not bad["ok"], bad)

# ----- ladder / funding / two-sided -----
g = "funding"
plan = ladder_plan(3.0, 0.25)
check(g, "ladder multipliers 0.5..8", plan["multipliers"] == list(MULTIPLIERS))
check(g, "ladder span 15%", abs(plan["span_pct"] - SPAN_PCT) < 1e-12)
check(g, "ladder fits $3 budget", abs(sum(plan["sizes_usd"]) - 3.0) < 1e-6)
lp, sp = long_add_prices(1.0), short_add_prices(1.0)
check(g, "long adds walk down ~15%", lp[-1] < lp[0] and abs((lp[0] - lp[-1]) / lp[0] - 0.15) < 0.02)
check(g, "short adds walk up ~15%", sp[-1] > sp[0])
fund = ship_funding()
check(g, "50/50 long USDC ~$3", fund["long"]["fund_usdc"] == 3.0)
check(g, "50/50 short spot ~$3", fund["short_v2"]["fund_spot_usd"] == 3.0)
check(g, "checklist says USDC cannot sell to open", any("cannot sell to open" in x or "sell to open" in x for x in fund["checklist"]))
check(g, "short opens with sell to open", fund["short_v2"]["opens_with"] == "sell to open")
check(g, "short closes with buy to close", fund["short_v2"]["closes_with"] == "buy to close")
check(g, "long takes with sell to close", fund["long"]["takes_with"] == "sell to close")
p1 = phase1_vanguard()
check(g, "Phase 1 is 3 ships", p1["ship_count"] == 3)
check(g, "Phase 1 trading total ~$18", abs(p1["trading_usd_total"] - 18.0) < 1e-9)
p2 = phase2_armada_scaffold()
check(g, "Phase 2 scaffold is 30 ships", p2["ship_count"] == 30 and len(p2["ships"]) == 30)
bad2 = phase2_armada_scaffold([{"symbol": "NOPE", "mint": "FakeMint111111111111111111111111111111111", "decimals": 9}])
check(g, "Phase 2 refuses unverified mint", len(bad2["ships"]) == 0 and len(bad2["refused_symbols"]) == 1)
check(g, "Phase 1 planner dry-run", plan_phase1()["mode"] == "dry-run")

# ----- STRCx -----
g = "strcx"
v = verify_strcx(8)
check(g, "STRCx verified 8 decimals unlevered mint", v["decimals"] == 8)
res = empty_reserve()
check(g, "empty STRCx reserve unlevered", res["unlevered"] is True and res["decimals"] == 8)
credit(res, 1.5, 100.0)
check(g, "STRCx credit uses 8 decimals", res["raw"] == 150_000_000)
sim = simulate_allocate(6.0, 0.0, 1.0, 100.0)
check(g, "STRCx dry-run allocate", sim["mode"] == "dry-run" and sim["unlevered"] is True)
acc = accounting(5.0, {"raw": sim["strcx_raw"]}, 100.0)
check(g, "STRCx accounting totals", acc["tier2_total_usd"] > 5.0)
check(g, "plan_strcx dry-run", plan_strcx()["decimals"] == 8)
try:
    empty_reserve({"unlevered": False})
    check(g, "levered STRCx refused", False)
except MintError:
    check(g, "levered STRCx refused", True)

# ----- nested -----
g = "nested"
book = empty_ship_book("S1", "JUP", JUP, 6)
book["long"]["coils"][0]["status"] = "open"
book["long"]["coils"][0]["layers"] = [{"n": 1}]
mark_parked(book, "long", 1)
inner = spawn_nested(book, "long")
check(g, "spawn inner #2", inner["id"] == 2 and inner["parent"] == 1)
mark_parked(book, "long", 2)
inner3 = spawn_nested(book, "long")
check(g, "spawn inner #3", inner3["id"] == 3)
# fill to #9
while len(book["long"]["coils"]) < MAX_NEST:
    mark_parked(book, "long", book["long"]["coils"][-1]["id"])
    spawn_nested(book, "long")
check(g, "nested reaches #9", book["long"]["coils"][-1]["id"] == 9)
try:
    mark_parked(book, "long", 9)
    spawn_nested(book, "long")
    check(g, "cannot spawn past #9", False)
except Exception:
    check(g, "cannot spawn past #9", True)
pause_coil(book, "long", 2)
check(g, "pause inner #2", inspect_book(book)["long"][1]["paused"] is True)
heal = apply_inner_profit(book, "long", 3, 0.04)
check(g, "inner profit heals parent", heal["profit_usd"] == 0.04 and heal["parent_healed_usd"] >= 0.04)

# ----- engine dry-run in temp dir -----
g = "engine"
td = Path(tempfile.mkdtemp(prefix="fleet-kit-"))
save_fleet(td, default_fleet_state())
sim = simulate_ship_cycle(td, "S1", 0.25)
check(g, "dry-run opens long and short_v2", sim["sent"] is False and any(a["kind"] == "short_sell_to_open" for a in sim["actions"]))
spawned = park_and_spawn(td, "S1", "long")
check(g, "park and spawn nested", spawned["spawned"]["id"] == 2)
fleet = load_fleet(td)
check(g, "state schema v2", fleet.get("schema") == 2 and "S1" in fleet["ships"])

# ----- live refuse -----
g = "live"
import subprocess
r = subprocess.run([sys.executable, str(ROOT / "fleet_runner.py"), "--live"], cwd=str(ROOT), capture_output=True, text=True)
check(g, "--live without unlock exits 2", r.returncode == 2 and "LIVE refused" in (r.stdout + r.stderr))
r2 = subprocess.run([sys.executable, str(ROOT / "fleet_runner.py"), "--math-test"], cwd=str(ROOT), capture_output=True, text=True)
check(g, "fleet math-test", r2.returncode == 0 and "math-test OK" in r2.stdout, r2.stdout + r2.stderr)
r3 = subprocess.run([sys.executable, str(ROOT / "onion_runner.py"), "--math-test"], cwd=str(ROOT), capture_output=True, text=True)
check(g, "onion math-test still passes", r3.returncode == 0 and "math-test OK" in r3.stdout, r3.stdout + r3.stderr)

# ----- command center -----
g = "command"
from command_center.server import make_server
httpd, port, token = make_server(port=0, demo=True, base=td)
th = threading.Thread(target=httpd.serve_forever, daemon=True)
th.start()
time.sleep(0.3)

def http(method, path, tok=None, body=None, host=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if tok:
        req.add_header("X-Fleet-Token", tok)
    if host:
        req.add_header("Host", host)
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        r = op.open(req, timeout=8)
        return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)

import urllib.error
code, html, hdrs = http("GET", "/")
html_s = html.decode("utf-8", "replace")
check(g, "command center serves HTML", code == 200 and "Trinity Fleet Command" in html_s)
check(g, "no inline style attributes", 'style="' not in html_s and "style='" not in html_s)
check(g, "CSP present", "Content-Security-Policy" in hdrs or "content-security-policy" in {k.lower() for k in hdrs})
csp = hdrs.get("Content-Security-Policy") or hdrs.get("content-security-policy") or ""
check(g, "CSP has no unsafe-inline", "unsafe-inline" not in csp, csp)
check(g, "Captains Manual link", "Captains_Manual.pdf" in html_s)
check(g, "tabbed coils markup", "coil-tabs" in html_s and "Spawn Nested Onion" in html_s)
check(g, "trade tape markup", "trade-tape" in html_s)
code, _, _ = http("GET", "/api/state")
check(g, "API without token 403", code == 403)
code, body, _ = http("GET", "/api/state", token)
st = json.loads(body.decode())
check(g, "API state dry-run", code == 200 and st.get("mode") == "dry-run")
check(g, "demo tape says dry-run no tx", any("dry-run" in str(r.get("solscan")) for r in st.get("tape") or []))
code, pdf, ph = http("GET", "/Captains_Manual.pdf")
check(g, "manual PDF served", code == 200 and pdf[:5] == b"%PDF-")
check(g, "Deploy Fleet button", "Deploy Fleet" in html_s and "btn-deploy" in html_s)
check(g, "funding table markup", "funding-table" in html_s and "Fund" in html_s)
check(g, "launch path radios", "path-vanguard" in html_s and "path-armada" in html_s)
check(g, "armada banner markup", "armada-banner" in html_s)
code, body, _ = http("GET", "/api/state", token)
st = json.loads(body.decode())
ob = st.get("onboarding") or {}
check(g, "onboarding shows funding prompt", "Fund" in str((ob.get("funding") or {}).get("prompt") or ""), ob)
check(g, "vanguard target $20", (ob.get("target_usd") == 20) or ((ob.get("funding") or {}).get("target_usd") == 20), ob)
code, body, _ = http("POST", "/api/action", token, {"action": "simulate-fund", "path": "vanguard"})
check(g, "simulate funding", code == 200)
code, body, _ = http("POST", "/api/action", token, {"action": "deploy", "path": "vanguard"})
dep = json.loads(body.decode())
check(g, "deploy fleet dry-run", code == 200 and dep.get("deployed") is True, dep)
httpd.shutdown()

# ----- allocator / scaling -----
g = "allocator"
v = allocate_capital("vanguard", 20.0)
check(g, "vanguard $20 funds 3 ships", v["funded"] and v["ship_count"] == 3)
check(g, "vanguard 50/50 $3+$3", abs(v["long_usdc_per_ship"] - 3.0) < 1e-9 and abs(v["short_spot_per_ship"] - 3.0) < 1e-9)
check(g, "vanguard STRCx buffer $2", abs(v["strcx_usd"] - 2.0) < 1e-9)
v_lo = allocate_capital("vanguard", 10.0)
check(g, "underfunded vanguard not ready", v_lo["funded"] is False and v_lo["shortfall_usd"] == 10.0)
v2 = allocate_capital("vanguard", 40.0)
check(g, ">$20 scales proportionally x2", v2["scaled_proportionally"] and abs(v2["scale"] - 2.0) < 1e-9)
check(g, "scaled ship stays 50/50", abs(v2["long_usdc_per_ship"] - v2["short_spot_per_ship"]) < 1e-9)
check(g, "scaled long ladder doubles", abs(v2["ships"][0]["ladder_long"]["sizes_usd"][1] - 2 * v["ships"][0]["ladder_long"]["sizes_usd"][1]) < 1e-5)
a = allocate_capital("armada", 90.0)
check(g, "armada $90 is 30 ships", a["funded"] and a["ship_count"] == 30)
check(g, "armada 50/50", abs(a["long_usdc_per_ship"] - a["short_spot_per_ship"]) < 1e-9)
a2 = allocate_capital("armada", 180.0)
check(g, ">$90 armada scales x2", a2["scaled_proportionally"] and abs(a2["per_ship_trading_usd"] - 2 * a["per_ship_trading_usd"]) < 1e-9)
u0 = armada_unlock(0.10, 20.0, "vanguard")
u1 = armada_unlock(0.20, 20.0, "vanguard")
check(g, "+1% unlocks armada banner", u0["armada_recommended"] is False and u1["armada_recommended"] is True and u1["banner"])
h = horizontal_recommendation(20.0, "vanguard", 1)
check(g, "extra $20 recommends Fleet #2", h["recommend_spawn"] and h["next_fleet_id"] == 2)
prompt = funding_prompt(v, [{"name": "S1", "address": "DemoAddr", "target_usd": 6.67}], {"S1": {"usd": 0}})
check(g, "funding prompt asks to fund", "Fund" in prompt["prompt"] and prompt["deploy_ready"] is False, prompt)
fleet = default_fleet_state()
apply_allocation_to_fleet(fleet, v)
check(g, "deploy writes 3 allocated ships", fleet["deployed"] and len(fleet["ships"]) == 3)
r = subprocess.run([sys.executable, str(ROOT / "fleet_runner.py"), "--onboard", "--deposited", "0"], cwd=str(ROOT), capture_output=True, text=True)
check(g, "CLI onboard summary", r.returncode == 0 and "Fund" in r.stdout, r.stdout + r.stderr)
r = subprocess.run([sys.executable, str(ROOT / "fleet_runner.py"), "--deploy", "--deposited", "5"], cwd=str(ROOT), capture_output=True, text=True)
check(g, "CLI deploy refuses underfunded", r.returncode == 2 and "not funded" in r.stdout, r.stdout + r.stderr)

print("\n| group | passed | total |\n|---|---|---|")
for gr in dict.fromkeys(x[0] for x in ROWS):
    rs = [x for x in ROWS if x[0] == gr]
    print(f"| {gr} | {sum(1 for x in rs if x[2])} | {len(rs)} |")
bad = [x for x in ROWS if not x[2]]
print(f"TOTAL {len(ROWS) - len(bad)}/{len(ROWS)} passed")
sys.exit(1 if bad else 0)
