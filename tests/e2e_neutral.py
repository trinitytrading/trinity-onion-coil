#!/usr/bin/env python3
"""Neutral reserve: unit + gates + end-to-end with a MOCKED chain.
Runs offline from a fresh clone:  python tests/e2e_neutral.py   (from the repo root or anywhere).
It copies onion_runner.py, neutral.py, neutral_yield.py and neutral_panel.html from the repo root into a fresh temp
folder and runs there, so state/, logs/, packets/, keys/ and config.json are written ONLY in that temp folder (never in
your repo or your live runner folder). Set ONION_TEST_DIR to choose the folder; KEEP_TEST_DIR=1 keeps it afterwards.
No network, no keys, no transactions. Prints PASS/FAIL rows and a summary table."""
import json, os, sys, tempfile, threading, time, urllib.request, urllib.error, shutil, io, contextlib
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent          # repo root (this file lives in tests/)
if not (ROOT / "onion_runner.py").exists():            # old layout: the modules sit next to this file
    ROOT = Path(__file__).resolve().parent
HERE = Path(os.environ.get("ONION_TEST_DIR") or tempfile.mkdtemp(prefix="onion-e2e-neutral-")).resolve()
HERE.mkdir(parents=True, exist_ok=True)
assert HERE != ROOT, "refusing to run inside the repo root; use a temp folder"
for _n in ("onion_runner.py", "neutral.py", "neutral_yield.py", "neutral_panel.html"):
    shutil.copy2(ROOT / _n, HERE / _n)
sys.path.insert(0, str(HERE))
print(f"test folder: {HERE}")
import onion_runner as R
import neutral as N

import inspect
ORIG_TRANSFER, ORIG_RPC = R.usdc_transfer, R.rpc
ROWS = []
def check(group, label, cond, extra=""):
    ROWS.append((group, label, bool(cond)))
    print(("PASS " if cond else "FAIL ") + f"[{group}] {label}" + (f"  [{extra}]" if extra and not cond else ""))

L1, L2, RES = "So11111111111111111111111111111111111111112", "Stake11111111111111111111111111111111111111", "Vote111111111111111111111111111111111111111"
MINT = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
CFG = {"live": False, "timezone": "UTC", "rpc_url": "http://invalid.local", "token": {"symbol": "JUP", "mint": MINT, "decimals": 6},
       "ladder": {"sizes_usdc": [0.12, 0.18], "gap_mult": 1.25, "starter_trigger_pct": 1.0}, "fees": {"slippage_bps": 10, "max_priority_lamports": 5000, "min_sol_per_wallet": 0.01},
       "longs": [{"name": "L1", "address": L1, "key_file": "keys/L1.json", "take_pct": 1.0, "base_gap_pct": 3.0, "enabled": True},
                 {"name": "L2", "address": L2, "key_file": "keys/L2.json", "take_pct": 1.5, "base_gap_pct": 4.0, "enabled": True}],
       "reserve": {"address": "", "forward_batch_usd": 0.25, "alert_usd": 1.0}, "short": {"enabled": False, "wallet": "L1"}}

# ---- fake chain: one transaction per signature, deltas for the owner wallet
CHAIN = {}
def fake_tx(sig, owner, token, usdc, fee=5000):
    def b(mint, amt):
        return ({"owner": owner, "mint": mint, "uiTokenAmount": {"uiAmountString": "0"}}, {"owner": owner, "mint": mint, "uiTokenAmount": {"uiAmountString": repr(max(amt, 0))}}) if amt >= 0 else \
               ({"owner": owner, "mint": mint, "uiTokenAmount": {"uiAmountString": repr(-amt)}}, {"owner": owner, "mint": mint, "uiTokenAmount": {"uiAmountString": "0"}})
    pt, qt = b(MINT, token), b(R.USDC, usdc)
    CHAIN[sig] = {"blockTime": 1760000000, "meta": {"err": None, "fee": fee, "preTokenBalances": [pt[0], qt[0]], "postTokenBalances": [pt[1], qt[1]]}}
R.chain_tx = lambda sig: CHAIN.get(sig)
R.sol_usd = lambda: 150.0

def reset():
    for d in ("state", "logs", "packets"):
        shutil.rmtree(HERE / d, ignore_errors=True)
    (HERE / "state").mkdir()
    CHAIN.clear()
    R.save_json(R.CONFIG, json.loads(json.dumps(CFG)))

def enable(live=False, auto=False, address=RES, extra=None):
    cfg = json.loads(json.dumps(CFG)); cfg["live"] = live
    cfg["neutral"] = {**N.DEFAULTS, "enabled": True, "address": address, "auto_store": auto, **(extra or {})}
    R.save_json(R.CONFIG, cfg); return cfg

def add_cycle(wallet, n, buy_tok=4.0, spent=1.0, sell_usdc=2.5, tag="a", verify=True, ledger_net=None):
    """A closed long onion in the book + its ledger row; chain mock matches unless verify=False."""
    owner = L1 if wallet == "L1" else L2
    buy, sell = f"BUY{tag}{n}" + "x" * 60, f"SELL{tag}{n}" + "x" * 60
    if verify:
        fake_tx(buy, owner, buy_tok, -spent); fake_tx(sell, owner, -buy_tok, sell_usdc)
    p = R.STATE / f"book-{wallet}.json"
    book = R.load_json(p, {"onions": []})
    book["onions"].append({"id": n, "status": "taken", "deposited": spent, "layers": [{"n": 1, "spent": spent, "status": "closed", "token": buy_tok, "sig": buy}],
                           "take": {"sold": buy_tok, "usdc": sell_usdc, "sig": sell}})
    R.save_json(p, book)
    net = ledger_net if ledger_net is not None else round(sell_usdc - spent - 2 * 5000 * 150 / 1e9, 6)
    R.append_jsonl(R.STATE / R.LEDGER, {"ts": "t", "kind": "long_sell_to_close", "wallet": wallet, "onion": n, "net_profit_usdc": net, "sig": sell})
    return sell, net

CALLS = []
def mock_chain(usdc=None, reserve_exists=True, transfer=None):
    usdc = usdc or {"L1": 5.0, "L2": 5.0}
    R.read_balances = lambda addrs: {k: {"sol": 0.05, "usdc": usdc.get(k, 0.5 if k == "reserve" else 5.0), "token": 0.0} for k in addrs}
    orig_rpc = R.rpc
    R.rpc = lambda m, p, retries=3: {"value": {"data": "x"} if reserve_exists else None} if m == "getAccountInfo" else orig_rpc(m, p, retries)
    def default_transfer(w, amt, dry):  # same keyword the real usdc_transfer takes
        CALLS.append((w, amt, dry))
        if dry:
            return None
        return "STORESIG" + w + str(len(CALLS)) + "z" * 60
    R.usdc_transfer = transfer or default_transfer
    CALLS.clear()

def cfg_now(): return R.load_json(R.CONFIG)
def run_store(confirm="STORE", auto=False):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = N.do_store(cfg_now(), confirm, auto)
    return rc, buf.getvalue()
def ledger_rows(kind=None):
    return [e for e in R.read_ledger() if kind is None or e.get("kind") == kind]

# =============================== UNIT: split math
g = "unit"
t = N.thirds(1.00)
check(g, "+$1.00 splits 0.333333 / 0.333333 / 0.333334 and sums to exactly 1.00", t == {"long": 0.333333, "short": 0.333333, "neutral": 0.333334} and abs(sum(t.values()) - 1.0) < 1e-12, t)
check(g, "thirds sum exactly for 1000 awkward amounts", all(abs(sum(N.thirds(x / 7919).values()) - round(x / 7919, 6)) < 2e-6 for x in range(1, 1001)))
check(g, "zero and negative profit split to nothing", N.thirds(0) == N.thirds(-3) == {"long": 0.0, "short": 0.0, "neutral": 0.0})
led = [{"kind": "long_sell_to_close", "sig": "a", "net_profit_usdc": 0.6, "wallet": "L1"}, {"kind": "short_buy_to_close", "sig": "b", "net_profit_usdc": 0.4, "wallet": "L1"},
       {"kind": "long_sell_to_close", "sig": "c", "net_profit_usdc": -0.01, "wallet": "L1"}, {"kind": "long_sell_to_close", "wallet": "L1", "net_profit_usdc": 9}]
p = N.preview(led, wallet_usdc={"L1": 5})
check(g, "preview: only positive closes with a signature count; +$1.00 -> neutral move 0.333334", p["unstored_basis"] == 1.0 and p["move_total"] == 0.333334 and p["can_store"], p)
led.append(N.store_event("L1", p["wallets"]["L1"], ["tx1"], "t"))
check(g, "idempotent: after a store the same closes are consumed, second preview stores nothing", N.unstored_closes(led) == [] and not N.preview(led, wallet_usdc={"L1": 5})["can_store"])
st = N.neutral_state(led)
check(g, "derived state: stored 0.333334, long/short bookkeeping 0.333333 each, 1 store", st["stored_usdc"] == 0.333334 and st["long_cash_earmark"] == 0.333333 and st["short_fund_earmark"] == 0.333333 and st["stores"] == 1, st)
p = N.preview([{"kind": "long_sell_to_close", "sig": "d", "net_profit_usdc": 0.30, "wallet": "L1"}], wallet_usdc={"L1": 9})
check(g, "below the $0.25 minimum: nothing moves, close stays unstored", not p["can_store"] and "under the $0.25 minimum" in p["why_not"] and len(p["wallets"]["L1"]["closes"]) == 1)
p = N.preview([{"kind": "long_sell_to_close", "sig": "a", "net_profit_usdc": 0.9, "wallet": "L1"}, {"kind": "long_sell_to_close", "sig": "b", "net_profit_usdc": 0.9, "wallet": "L1"}], verified={"a"})
check(g, "unverified closes are skipped and listed", p["unstored_basis"] == 0.9 and len(p["skipped_unverified"]) == 1)
led2 = [{"kind": "long_sell_to_close", "sig": "a", "net_profit_usdc": 3.0, "wallet": "L1"}]
p = N.preview(led2, wallet_usdc={"L1": 0.4})
check(g, "wallet short of USDC moves what it has, carries the rest", p["move_total"] == 0.4 and p["wallets"]["L1"]["carry_after"] == 0.6)
led2.append(N.store_event("L1", p["wallets"]["L1"], ["t"], "x"))
p2 = N.preview(led2, wallet_usdc={"L1": 5})
check(g, "carry is retried on the next store with no new closes", p2["can_store"] and abs(p2["move_total"] - 0.6) < 1e-9 and p2["unstored_basis"] == 0)
p = N.preview([{"kind": "long_sell_to_close", "sig": "a", "net_profit_usdc": 3.0, "wallet": "L1"}], wallet_usdc={"L1": 0.1})
check(g, "wallet holding less than the minimum: waits, does not move dust", not p["can_store"] and p["wallets"]["L1"]["move"] == 0 and "holds only" in (p["why_not"] or ""))
p = N.preview([{"kind": "long_sell_to_close", "sig": "a", "net_profit_usdc": 0.9, "wallet": "L1"}, {"kind": "long_sell_to_close", "sig": "b", "net_profit_usdc": 0.3, "wallet": "L2"}], wallet_usdc={"L1": 5, "L2": 5})
check(g, "two wallets are handled independently (L1 goes, L2 waits)", p["wallets"]["L1"]["go"] and not p["wallets"]["L2"]["go"] and p["move_total"] == 0.3)
gg = N.gauge(1.0, {"stored_usdc": 1.0}, 0, 20)
check(g, "gauge: matches ledger within a cent; flags an outside deposit or withdrawal", gg["tracks_ledger"] and not N.gauge(1.5, {"stored_usdc": 1.0})["tracks_ledger"] and gg["pct_of_funds"] == 5.0)
check(g, "gauge: parked_elsewhere_usd reconciles a by-hand lending deposit", N.gauge(0.4, {"stored_usdc": 1.0}, 0.6)["tracks_ledger"])
src = Path(N.__file__).read_text()
check(g, "neutral.py never touches key material or swaps (no key_file/load_keypair/secret/keygen/Keypair/swap)", not any(w in src.replace("never reads, writes or prints a key", "") for w in ("key_file", "load_keypair", "secretKey", "keygen", "Keypair", "prepare_swap", "quote(")))
check(g, "neutral.py only sends through the existing usdc_transfer (one call site)", src.count("R.usdc_transfer(") == 1)

check(g, "calls the real usdc_transfer with the keyword it takes (src_name, usd, dry)", list(inspect.signature(ORIG_TRANSFER).parameters) == ["src_name", "usd", "dry"])
reset(); enable(); R.configure(R.load_json(R.CONFIG)); R.C["reserve"] = {"address": RES}
R.rpc = lambda m, p, retries=3: {"value": {"data": "x"}}
check(g, "real usdc_transfer, dry-run, no key file: checks the reserve account, signs nothing, returns None", ORIG_TRANSFER("L1", 0.3, True) is None)
R.rpc = lambda m, p, retries=3: {"value": None}
try:
    ORIG_TRANSFER("L1", 0.3, True); a = ""
except RuntimeError as e: a = str(e)
check(g, "real usdc_transfer refuses when the reserve USDC account is missing (never creates one)", "reserve USDC account missing" in a)
R.rpc = ORIG_RPC

# =============================== GATES
g = "gates"
reset(); cfg = json.loads(json.dumps(CFG)); R.configure(cfg)
check(g, "Neutral off -> blocked with the setup command", any("Neutral is off" in x for x in N.static_gates(cfg, N.ncfg(cfg))))
cfg = enable(address="not-an-address"); check(g, "invalid reserve address blocked", any("valid reserve address" in x for x in N.static_gates(cfg, N.ncfg(cfg))))
cfg = enable(address=L1); check(g, "reserve = a trading wallet is blocked", any("one of your trading wallets" in x for x in N.static_gates(cfg, N.ncfg(cfg))))
cfg = enable(); cfg["reserve"]["address"] = RES; check(g, "Part 1 reserve.address still set -> blocked (no double forward)", any("reserve.address" in x for x in N.static_gates(cfg, N.ncfg(cfg))))
cfg = enable(); R.save_json(R.HALT, {"x": 1}); check(g, "HALT.json blocks", any("HALT" in x for x in N.static_gates(cfg, N.ncfg(cfg)))); R.HALT.unlink()
R.save_json(R.PAUSE, {"x": 1}); check(g, "PAUSE.json blocks", any("PAUSE" in x for x in N.static_gates(cfg, N.ncfg(cfg)))); R.PAUSE.unlink()
check(g, "a clean enabled config has no static problems", N.static_gates(cfg, N.ncfg(cfg)) == [])
# setup()
reset()
try:
    N.setup(L1, False); a = False
except SystemExit as e: a = "trading wallets" in str(e)
check(g, "--setup refuses a trading wallet address", a)
try:
    N.setup("nope", False); a = False
except SystemExit as e: a = "not a valid" in str(e)
check(g, "--setup refuses a malformed address", a)
c = R.load_json(R.CONFIG); c["reserve"]["address"] = RES; R.save_json(R.CONFIG, c)
try:
    N.setup(RES.replace("Vote", "Votf"), False); a = False
except SystemExit as e: a = "--replace-reserve" in str(e)
check(g, "--setup refuses to silently replace the Part 1 reserve.address", a)
with contextlib.redirect_stdout(io.StringIO()): N.setup(RES, True)
c = R.load_json(R.CONFIG)
check(g, "--setup --replace-reserve: Neutral ON, address saved, reserve.address cleared, auto OFF, live untouched", c["neutral"]["enabled"] and c["neutral"]["address"] == RES and c["reserve"]["address"] == "" and not c["neutral"]["auto_store"] and c["live"] is False)
check(g, "config.json gained an address only (no key material)", "secret" not in json.dumps(c).lower() and not (HERE / "keys").exists())
N.set_auto(True); check(g, "set_auto on/off round trip", R.load_json(R.CONFIG)["neutral"]["auto_store"] is True and (N.set_auto(False) is False) and R.load_json(R.CONFIG)["neutral"]["auto_store"] is False)

# =============================== E2E (mocked chain)
g = "e2e"
reset(); cfg = enable(live=False); mock_chain()
s1, n1 = add_cycle("L1", 1)       # about +1.4985
v = N.build_view(cfg)
check(g, "verified close counted: preview basis = ledger net, thirds correct", abs(v["preview"]["unstored_basis"] - n1) < 1e-9 and v["preview"]["can_store"] and not v["problems"], v["problems"])
exp_move = N.thirds(n1)["neutral"]
check(g, "preview neutral move = neutral third of the close", abs(v["preview"]["move_total"] - exp_move) < 1e-9)
check(g, "gauge read from the (mock) reserve balance and tracks ledger = NO before any store", v["gauge"]["onchain"] == 0.5 and not v["gauge"]["tracks_ledger"])
rc, out = run_store(confirm=None)
check(g, "store without typing STORE is refused, nothing called", rc == 2 and "Type STORE" in out and CALLS == [])
rc, out = run_store()
check(g, "dry-run store (live OFF): simulates, writes NO ledger row", rc == 0 and "SIMULATED" in out and CALLS == [("L1", exp_move, True)] and not ledger_rows("store_profits"), out)
enable(live=True); CALLS.clear()
rc, out = run_store()
rows = ledger_rows("store_profits")
check(g, "live store: ONE transfer of the neutral third, one ledger row with the tx", rc == 0 and len(CALLS) == 1 and CALLS[0] == ("L1", exp_move, False) and len(rows) == 1 and rows[0]["tx"][0].startswith("STORESIG"), out)
check(g, "ledger row consumed the close signature and kept long/short thirds as bookkeeping", rows[0]["sigs"] == [s1] and rows[0]["thirds"]["long"] == N.thirds(n1)["long"])
rc, out = run_store()
check(g, "second click does nothing (no transfer, no new row)", rc == 0 and len(CALLS) == 1 and len(ledger_rows("store_profits")) == 1 and "no verified closed profit waiting" in out, out[-200:])
check(g, "run.lock is released after a store", not R.LOCK.exists())
# unverified / mismatch / failed-on-chain
reset(); cfg = enable(live=True); mock_chain()
add_cycle("L1", 1, tag="u", verify=False)
v = N.build_view(cfg)
check(g, "close the chain cannot confirm is NOT counted (listed as skipped)", v["preview"]["unstored_basis"] == 0 and len(v["preview"]["skipped_unverified"]) == 1)
reset(); cfg = enable(live=True); mock_chain()
add_cycle("L1", 1, tag="m", ledger_net=0.90)      # ledger says 0.90, chain says about 1.4985
v = N.build_view(cfg)
check(g, "ledger P/L more than $0.01 off the chain is NOT counted", v["preview"]["unstored_basis"] == 0 and len(v["preview"]["skipped_unverified"]) == 1)
reset(); cfg = enable(live=True); mock_chain(); s, n = add_cycle("L1", 1, tag="f"); CHAIN[s]["meta"]["err"] = {"InstructionError": [0, "x"]}
check(g, "a close that failed on-chain is NOT counted", N.build_view(cfg)["preview"]["unstored_basis"] == 0)
reset(); cfg = enable(live=True, extra={"require_verified": False}); mock_chain(); add_cycle("L1", 1, tag="t", verify=False)
check(g, "require_verified=false trusts the ledger (opt-out is explicit)", N.build_view(cfg)["preview"]["can_store"])
# gates in the live path
reset(); cfg = enable(live=True); mock_chain(); add_cycle("L1", 1, tag="h")
R.save_json(R.HALT, {"error": "x"}); rc, out = run_store(); R.HALT.unlink()
check(g, "HALT present: store blocked, no transfer", rc == 2 and CALLS == [] and "BLOCKED" in out)
R.save_json(R.PAUSE, {"at": "x"}); rc, out = run_store(); R.PAUSE.unlink()
check(g, "PAUSE present: store blocked, no transfer", rc == 2 and CALLS == [])
mock_chain(reserve_exists=False); rc, out = run_store()
check(g, "reserve has no USDC account: blocked with the exact reason, no transfer", rc == 2 and "no USDC token account" in out and CALLS == [])
mock_chain(); R.LOCK.write_text("x"); rc, out = run_store(); R.LOCK.unlink()
check(g, "runner cycle in progress (run.lock fresh): refused", rc == 2 and CALLS == [] and "in progress" in out)
mock_chain(usdc={"L1": 0.0, "L2": 5.0}); rc, out = run_store()
check(g, "wallet holds no USDC: nothing moves", rc == 0 and CALLS == [] and not ledger_rows("store_profits"))
R.read_balances = lambda addrs: {k: {"sol": 0.001, "usdc": 5.0, "token": 0.0} for k in addrs}; CALLS.clear()
rc, out = run_store()
check(g, "wallet under the 0.01 SOL floor: blocked", rc == 2 and CALLS == [] and "floor" in out)
# errors
mock_chain(transfer=lambda w, a, dry: (_ for _ in ()).throw(RuntimeError("simulate failed: {\"InstructionError\":[0,\"Custom\"]}")))
rc, out = run_store()
check(g, "simulate/send error: stops at the first error, prints its exact text, writes NO row", rc == 1 and "simulate failed" in out and not ledger_rows("store_profits"))
mock_chain(transfer=lambda w, a, dry: (_ for _ in ()).throw(R.Halt("send error (sig ABC123, check the chain before any retry): boom")))
rc, out = run_store()
check(g, "send error (Halt): writes HALT.json with the signature, no row, no retry", rc == 3 and R.HALT.exists() and "ABC123" in R.HALT.read_text() and not ledger_rows("store_profits"))
R.HALT.unlink()
# two wallets, second fails
reset(); cfg = enable(live=True); sa, na = add_cycle("L1", 1, tag="p"); sb, nb = add_cycle("L2", 1, tag="q")
def flaky(w, a, dry):
    CALLS.append((w, a, dry))
    if w == "L2": raise RuntimeError("rpc blew up")
    return "SIG-" + w + "z" * 60
mock_chain(transfer=flaky)
rc, out = run_store()
rows = ledger_rows("store_profits")
check(g, "two wallets: L1 stored, L2 failed -> exactly one row (L1), L2's close still unstored", rc == 1 and len(rows) == 1 and rows[0]["wallet"] == "L1" and [r["sig"] for r in N.unstored_closes(R.read_ledger())] == [sb])
mock_chain(); rc, out = run_store()
check(g, "retry stores only the wallet that failed (L1 is never paid twice)", rc == 0 and [c[0] for c in CALLS] == ["L2"] and len(ledger_rows("store_profits")) == 2)
# auto
reset(); cfg = enable(live=True, auto=False); add_cycle("L1", 1, tag="r"); mock_chain()
check(g, "auto_run with the switch OFF does nothing", N.auto_run() == 0 and CALLS == [])
enable(live=False, auto=True); mock_chain()
with contextlib.redirect_stdout(io.StringIO()): rc = N.auto_run()
check(g, "auto ON but live OFF: nothing simulated or sent", rc == 0 and CALLS == [] and not ledger_rows("store_profits"))
enable(live=True, auto=True); mock_chain()
with contextlib.redirect_stdout(io.StringIO()): rc = N.auto_run()
check(g, "auto ON + live ON: stores once, no typing needed", rc == 0 and len(CALLS) == 1 and len(ledger_rows("store_profits")) == 1)
with contextlib.redirect_stdout(io.StringIO()): N.auto_run()
check(g, "auto run again: no double payment", len(CALLS) == 1 and len(ledger_rows("store_profits")) == 1)
# short close + both kinds feed one split
reset(); cfg = enable(live=True); mock_chain()
R.append_jsonl(R.STATE / R.LEDGER, {"kind": "short_buy_to_close", "wallet": "L1", "net_profit_usdc": 0.60, "sig": "SHORTSIG" + "y" * 60})
fake_tx("SHORTSIG" + "y" * 60, L1, 0, 0)
CFG_SHORT = None
v = N.build_view(cfg)
check(g, "short close with no cycle in the books is NOT counted until the chain confirms its cycle", v["preview"]["unstored_basis"] == 0)

# =============================== PANEL over HTTP (demo + real)
g = "panel"
def http(method, path, port, token=None, body=None, host=None, origin=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token: req.add_header("X-TCP-Token", token)
    if host: req.add_header("Host", host)
    if origin: req.add_header("Origin", origin)
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        r = op.open(req, timeout=10); return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
shutil.rmtree(HERE / "neutral_demo", ignore_errors=True)
PORTD = 8896
th = threading.Thread(target=N.serve, args=(PORTD, True, True), daemon=True); th.start(); time.sleep(1.2)
code, html = http("GET", "/", PORTD)
tok = html.split('name="tcp-token" content="')[1].split('"')[0] if code == 200 else ""
check(g, "page served with a per-start token", code == 200 and len(tok) > 20 and "NEUTRAL RESERVE" in html and "__TCP_TOKEN__" not in html)
import re as _re
hosts = set(_re.findall(r"https?://([^/\s\"'<>)$]+)", html))
check(g, "page loads nothing external: no <link>, no script src, no @import; the only URL is the Solscan link template", hosts <= {"solscan.io"} and "<link" not in html and "<script src" not in html and "@import" not in html, hosts)
check(g, "API without token -> 403", http("GET", "/api/neutral", PORTD)[0] == 403)
check(g, "bad Host header -> 403", http("GET", "/", PORTD, host="evil.example")[0] == 403)
check(g, "bad Origin -> 403", http("POST", "/api/refresh", PORTD, tok, {}, origin="http://evil.example")[0] == 403)
check(g, "path with keys/ -> 403", http("GET", "/keys/x", PORTD)[0] == 403)
code, j = http("GET", "/api/neutral", PORTD, tok); S = json.loads(j)
check(g, "demo state: 2 closes, $1.00 unstored, can store", code == 200 and S["demo"] and S["view"]["preview"]["unstored_basis"] == 1.0 and S["view"]["preview"]["can_store"])
check(g, "store without STORE -> 400", http("POST", "/api/store", PORTD, tok, {})[0] == 400 and http("POST", "/api/store", PORTD, tok, {"confirm": "store"})[0] == 400)
code, j = http("POST", "/api/store", PORTD, tok, {"confirm": "STORE"}); S = json.loads(http("GET", "/api/neutral", PORTD, tok)[1])
check(g, "demo store: ledger row (DEMO-not-on-chain), stored 0.333334, nothing left to store", code == 200 and S["state"]["stored_usdc"] == 0.333334 and not S["view"]["preview"]["can_store"] and S["history"][0]["tx"] == ["DEMO-not-on-chain"])
check(g, "demo: auto-store switch disabled", http("POST", "/api/auto", PORTD, tok, {"value": True, "confirm": "AUTO"})[0] == 400)
check(g, "demo: GET unknown path -> 404, favicon -> 204", http("GET", "/nope", PORTD, tok)[0] == 404 and http("GET", "/favicon.ico", PORTD)[0] == 204)
shutil.rmtree(HERE / "neutral_demo", ignore_errors=True)

print("\n| group | passed | total |\n|---|---|---|")
for gr in dict.fromkeys(x[0] for x in ROWS):
    rs = [x for x in ROWS if x[0] == gr]; print(f"| {gr} | {sum(1 for x in rs if x[2])} | {len(rs)} |")
bad = [x for x in ROWS if not x[2]]
print(f"TOTAL {len(ROWS) - len(bad)}/{len(ROWS)} passed")
if not os.environ.get("ONION_TEST_DIR") and not os.environ.get("KEEP_TEST_DIR"):
    shutil.rmtree(HERE, ignore_errors=True)
sys.exit(1 if bad else 0)
