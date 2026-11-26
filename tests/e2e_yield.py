#!/usr/bin/env python3
"""Neutral YIELD reserve (Kamino USDC): unit + gates + end-to-end with a MOCKED chain and a mocked Kamino layer.
Runs offline from a fresh clone:  python tests/e2e_yield.py   (from the repo root or anywhere).
It copies onion_runner.py, neutral.py, neutral_yield.py and neutral_panel.html from the repo root into a fresh temp
folder and runs there, so state/, logs/, packets/, keys/ and config.json are written ONLY in that temp folder (never in
your repo or your live runner folder). Set ONION_TEST_DIR to choose the folder; KEEP_TEST_DIR=1 keeps it afterwards.
No network, no keys, no transactions."""
import contextlib, io, json, os, shutil, struct, sys, tempfile, threading, time, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent          # repo root (this file lives in tests/)
if not (ROOT / "onion_runner.py").exists():            # old layout: the modules sit next to this file
    ROOT = Path(__file__).resolve().parent
HERE = Path(os.environ.get("ONION_TEST_DIR") or tempfile.mkdtemp(prefix="onion-e2e-yield-")).resolve()
HERE.mkdir(parents=True, exist_ok=True)
assert HERE != ROOT, "refusing to run inside the repo root; use a temp folder"
for _n in ("onion_runner.py", "neutral.py", "neutral_yield.py", "neutral_panel.html"):
    shutil.copy2(ROOT / _n, HERE / _n)
sys.path.insert(0, str(HERE))
print(f"test folder: {HERE}")
import onion_runner as R
import neutral as N
import neutral_yield as Y

ROWS = []
def check(group, label, cond, extra=""):
    ROWS.append((group, label, bool(cond)))
    print(("PASS " if cond else "FAIL ") + f"[{group}] {label}" + (f"  [{extra}]" if extra and not cond else ""))

L1, L2 = "So11111111111111111111111111111111111111112", "Stake11111111111111111111111111111111111111"
MINT = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
CMINT = "B8V6WVjPxW1UGwVDfxH2d2r8SyT4cqn7dQRK6XneVa7D"
CFG = {"live": False, "timezone": "UTC", "rpc_url": "http://invalid.local", "token": {"symbol": "JUP", "mint": MINT, "decimals": 6},
       "ladder": {"sizes_usdc": [0.12, 0.18], "gap_mult": 1.25, "starter_trigger_pct": 1.0}, "fees": {"slippage_bps": 10, "max_priority_lamports": 5000, "min_sol_per_wallet": 0.01},
       "longs": [{"name": "L1", "address": L1, "key_file": "keys/L1.json", "take_pct": 1.0, "base_gap_pct": 3.0, "enabled": True},
                 {"name": "L2", "address": L2, "key_file": "keys/L2.json", "take_pct": 1.5, "base_gap_pct": 4.0, "enabled": True}],
       "reserve": {"address": "", "forward_batch_usd": 0.25, "alert_usd": 1.0}, "short": {"enabled": False, "wallet": "L1"}}
R.sol_usd = lambda: 150.0
CHAIN = {}
def fake_tx(sig, owner, token, usdc, fee=5000):
    def b(mint, amt):
        return ({"owner": owner, "mint": mint, "uiTokenAmount": {"uiAmountString": "0"}}, {"owner": owner, "mint": mint, "uiTokenAmount": {"uiAmountString": repr(max(amt, 0))}}) if amt >= 0 else \
               ({"owner": owner, "mint": mint, "uiTokenAmount": {"uiAmountString": repr(-amt)}}, {"owner": owner, "mint": mint, "uiTokenAmount": {"uiAmountString": "0"}})
    pt, qt = b(MINT, token), b(R.USDC, usdc)
    CHAIN[sig] = {"blockTime": 1760000000, "meta": {"err": None, "fee": fee, "preTokenBalances": [pt[0], qt[0]], "postTokenBalances": [pt[1], qt[1]]}}
R.chain_tx = lambda sig: CHAIN.get(sig)

def reset():
    for d in ("state", "logs", "packets", "keys"):
        shutil.rmtree(HERE / d, ignore_errors=True)
    (HERE / "state").mkdir()
    CHAIN.clear()
    R.save_json(R.CONFIG, json.loads(json.dumps(CFG)))

def enable(live=False, auto=False):
    cfg = json.loads(json.dumps(CFG)); cfg["live"] = live
    cfg["neutral"] = {**N.DEFAULTS, "enabled": True, "mode": "yield", "auto_store": auto}
    R.save_json(R.CONFIG, cfg); return cfg

def add_cycle(wallet, n, buy_tok=4.0, spent=1.0, sell_usdc=2.5, tag="a"):
    owner = L1 if wallet == "L1" else L2
    buy, sell = f"BUY{tag}{n}" + "x" * 60, f"SELL{tag}{n}" + "x" * 60
    fake_tx(buy, owner, buy_tok, -spent); fake_tx(sell, owner, -buy_tok, sell_usdc)
    p = R.STATE / f"book-{wallet}.json"
    book = R.load_json(p, {"onions": []})
    book["onions"].append({"id": n, "status": "taken", "deposited": spent, "layers": [{"n": 1, "spent": spent, "status": "closed", "token": buy_tok, "sig": buy}],
                           "take": {"sold": buy_tok, "usdc": sell_usdc, "sig": sell}})
    R.save_json(p, book)
    net = round(sell_usdc - spent - 2 * 5000 * 150 / 1e9, 6)
    R.append_jsonl(R.STATE / R.LEDGER, {"ts": "t", "kind": "long_sell_to_close", "wallet": wallet, "onion": n, "net_profit_usdc": net, "sig": sell})
    return sell, net

# ---- mocked Kamino layer: positions per wallet (kUSDC raw at rate 1.2), deposit/withdraw recorders
POS, DEP, WD, TRANSFER = {}, [], [], []
RATE = 1.2
def mock(usdc=None, sol=0.05, dep=None, wd=None, apy=0.0416):
    usdc = usdc or {"L1": 5.0, "L2": 5.0}
    R.read_balances = lambda addrs: {k: {"sol": sol, "usdc": usdc.get(k, 5.0), "token": 0.0} for k in addrs}
    R.rpc = lambda m, p, retries=3: (_ for _ in ()).throw(RuntimeError("no network in this test: " + m))
    Y.supply_apy = lambda *a, **k: apy
    Y.positions = lambda addrs, r=None: {l: {"receipt_account": "R" + l, "exists": POS.get(l, 0) > 0 or l in POS, "ctoken": POS.get(l, 0) / 1e6,
                                            "usdc_value": round(POS.get(l, 0) * RATE / 1e6, 6)} for l in addrs}
    def default_dep(name, usd, dry):
        DEP.append((name, usd, dry))
        info = {"units": 85000, "usdc_change": -usd, "ctoken_change": round(usd / RATE, 6), "c_mint": CMINT}
        if dry:
            return None, info
        POS[name] = POS.get(name, 0) + int(usd / RATE * 1e6)
        return "DEPSIG" + name + str(len(DEP)) + "z" * 60, info
    def default_wd(name, usd, dry):
        WD.append((name, usd, dry))
        c = POS.get(name, 0) if str(usd) == "all" else int(float(usd) / RATE * 1e6)
        info = {"units": 70000, "ctoken": c / 1e6, "expected_usdc": round(c * RATE / 1e6, 6), "c_mint": CMINT}
        if dry:
            return None, info
        POS[name] = POS.get(name, 0) - c
        return "WDSIG" + name + str(len(WD)) + "z" * 60, info
    Y.deposit = dep or default_dep
    Y.withdraw = wd or default_wd
    def no_transfer(*a, **k):
        TRANSFER.append(a); raise RuntimeError("usdc_transfer must not be used in yield mode")
    R.usdc_transfer = no_transfer
    DEP.clear(); WD.clear(); TRANSFER.clear()

def cfg_now(): return R.load_json(R.CONFIG)
def cap(fn, *a):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(*a)
    return rc, buf.getvalue()
def ledger_rows(kind=None):
    return [e for e in R.read_ledger() if kind is None or e.get("kind") == kind]
def readback(d_usdc, d_c):
    Y.read_back = lambda sig: {"meta": {"err": None,
        "preTokenBalances": [{"owner": L1, "mint": R.USDC, "uiTokenAmount": {"uiAmountString": "5"}}, {"owner": L1, "mint": CMINT, "uiTokenAmount": {"uiAmountString": "1"}}],
        "postTokenBalances": [{"owner": L1, "mint": R.USDC, "uiTokenAmount": {"uiAmountString": repr(5 + d_usdc)}}, {"owner": L1, "mint": CMINT, "uiTokenAmount": {"uiAmountString": repr(1 + d_c)}}]}}

# =============================== UNIT: pure Kamino pieces with synthetic bytes
g = "unit"
from solders.pubkey import Pubkey
def fake_reserve(market=Y.MARKET, mint=R.USDC, dec=6, avail=600_000_000, borrowed=600_000_000, csupply=1_000_000_000):
    d = bytearray(8624)
    d[32:64] = bytes(Pubkey.from_string(market)); d[128:160] = bytes(Pubkey.from_string(mint)); d[160:192] = bytes(Pubkey.from_string(L2))
    struct.pack_into("<Q", d, 224, avail); d[232:248] = (borrowed * 2 ** 60).to_bytes(16, "little"); struct.pack_into("<Q", d, 272, dec)
    d[408:440] = bytes(Pubkey.from_string(R.TOKEN_PROGRAM)); d[2560:2592] = bytes(Pubkey.from_string(CMINT)); struct.pack_into("<Q", d, 2592, csupply)
    d[5112:5144] = bytes(Pubkey.from_string(MINT))
    return bytes(d)
r = Y.parse_reserve(fake_reserve())
check(g, "parse_reserve reads mint, supply vault, kUSDC mint, scope oracle; empty oracles read as the system id", r["liq_mint"] == R.USDC and r["c_mint"] == CMINT and r["liq_supply"] == L2 and r["scope"] == MINT and r["pyth"] == Y.SYSTEM)
check(g, "kUSDC rate: total liquidity / receipt supply (1.2)", Y.ctoken_to_usdc_raw(1_000_000, r) == 1_200_000 and Y.usdc_to_ctoken_raw(12_000, r) == 10_000)
for bad, kw in (("market", {"market": L1}), ("mint", {"mint": MINT}), ("decimals", {"dec": 9})):
    try:
        Y.parse_reserve(fake_reserve(**kw)); a = ""
    except RuntimeError as e: a = str(e)
    check(g, f"layout check refuses a wrong {bad} (nothing is sent)", "layout check failed" in a and bad in a, a)
try:
    Y.parse_reserve(b"\0" * 100); a = ""
except RuntimeError as e: a = str(e)
check(g, "short reserve account refused", "not recognised" in a)
R.configure(json.loads(json.dumps(CFG)))
ixs = Y.deposit_ixs(L1, 10_000, r)
progs = [str(i.program_id) for i in ixs]
check(g, "deposit tx = compute limit, create receipt account (idempotent), refresh reserve, deposit reserve liquidity", progs == [R.CB_PROGRAM, R.ATA_PROGRAM, Y.KLEND, Y.KLEND] and bytes(ixs[1].data) == b"\x01"
      and bytes(ixs[2].data) == Y.DISC["refresh"] and bytes(ixs[3].data) == Y.DISC["deposit"] + struct.pack("<Q", 10_000))
check(g, "compute budget sets a limit only: compute price 0, so the priority fee is 0 (cap 5,000 lamports)", all(bytes(i.data)[:1] != b"\x03" for i in ixs if str(i.program_id) == R.CB_PROGRAM))
acc = [str(m.pubkey) for m in ixs[3].accounts]
check(g, "deposit accounts: owner signs, reserve, market, market authority PDA, USDC mint, supply vault, kUSDC mint, user USDC, user kUSDC, programs, sysvar",
      acc[0] == L1 and ixs[3].accounts[0].is_signer and acc[1] == Y.RESERVE and acc[2] == Y.MARKET and acc[3] == Y.lma() and acc[4] == R.USDC and acc[5] == L2 and acc[6] == CMINT
      and acc[7] == R.ata(L1, R.USDC) and acc[8] == R.ata(L1, CMINT) and acc[11] == Y.SYSVAR_IX)
check(g, "refresh: missing oracles are passed as the klend program id", [str(m.pubkey) for m in ixs[2].accounts][2:5] == [Y.KLEND] * 3)
rx = Y.redeem_ixs(L1, 5_000, r, close_after=True)
check(g, "withdraw tx = limit, refresh, redeem; full withdraw closes the empty receipt account back to the same wallet",
      bytes(rx[2].data) == Y.DISC["redeem"] + struct.pack("<Q", 5_000) and bytes(rx[3].data) == b"\x09" and [str(m.pubkey) for m in rx[3].accounts] == [R.ata(L1, CMINT), L1, L1])
only_self = all(str(m.pubkey) in (L1, R.ata(L1, R.USDC), R.ata(L1, CMINT), Y.RESERVE, L2, CMINT) for x in (ixs[3], rx[2]) for m in x.accounts if m.is_writable)
check(g, "every writable account is the wallet itself, its own token accounts, or Kamino's reserve/vault/mint (no third-party destination)", only_self)
tx = {"meta": {"err": None, "preTokenBalances": [{"owner": L1, "mint": R.USDC, "uiTokenAmount": {"uiAmountString": "1"}}],
               "postTokenBalances": [{"owner": L1, "mint": R.USDC, "uiTokenAmount": {"uiAmountString": "0.99"}}, {"owner": L1, "mint": CMINT, "uiTokenAmount": {"uiAmountString": "0.008251"}}]}}
check(g, "deposit read-back: exactly -amount USDC and +kUSDC for the same wallet", Y.verify_deposit(tx, L1, CMINT, 0.01)[0] and not Y.verify_deposit(tx, L1, CMINT, 0.02)[0]
      and not Y.verify_deposit({"meta": {"err": {"x": 1}}}, L1, CMINT, 0.01)[0] and not Y.verify_deposit(None, L1, CMINT, 0.01)[0])
src = Path(N.__file__).read_text()
check(g, "neutral.py still never touches key material (signing stays in onion_runner.py)", not any(w in src.replace("never reads, writes or prints a key", "") for w in ("key_file", "load_keypair", "secretKey", "keygen", "Keypair", "prepare_swap", "quote(")))
check(g, "neutral.py moves money from ONE function (send_to_reserve) plus the withdraw call", src.count("Y.deposit(") == 1 and src.count("R.usdc_transfer(") == 1 and src.count("Y.withdraw(") == 1)
ysrc = Path(Y.__file__).read_text()
check(g, "neutral_yield.py: no borrow, no obligation, no swap instruction names; signs only via R.load_keypair", not any(w in ysrc for w in ("borrow_obligation", "init_obligation", "prepare_swap", "secretKey", "keygen")) and ysrc.count("R.load_keypair(") == 1)

# =============================== GATES + SETUP
g = "gates"
reset()
check(g, "no mode and no address in config -> yield mode by default", N.ncfg({"neutral": {"enabled": True}})["mode"] == "yield")
check(g, "an old config with an address and no mode keeps the address mode", N.ncfg({"neutral": {"enabled": True, "address": L2}})["mode"] == "address")
with contextlib.redirect_stdout(io.StringIO()): N.setup(None, False)
c = R.load_json(R.CONFIG)
check(g, "--setup (no address): Neutral ON, mode yield, auto OFF, live untouched, no key material", c["neutral"]["enabled"] and c["neutral"]["mode"] == "yield" and not c["neutral"]["auto_store"] and c["live"] is False and "secret" not in json.dumps(c).lower())
check(g, "yield mode needs no reserve address: no static problems", N.static_gates(c, N.ncfg(c)) == [])
RES = "Vote111111111111111111111111111111111111111"
c["reserve"]["address"] = RES; R.save_json(R.CONFIG, c)
try:
    N.setup(None, False); a = ""
except SystemExit as e: a = str(e)
check(g, "--setup refuses to silently replace Part 1's reserve.address", "--replace-reserve" in a)
with contextlib.redirect_stdout(io.StringIO()): N.setup(RES, True)
c = R.load_json(R.CONFIG)
check(g, "--setup --address X still gives the optional address mode", c["neutral"]["mode"] == "address" and c["neutral"]["address"] == RES and c["reserve"]["address"] == "")
with contextlib.redirect_stdout(io.StringIO()): N.setup(None, False)
check(g, "--setup again switches back to yield", R.load_json(R.CONFIG)["neutral"]["mode"] == "yield")

# =============================== E2E store (yield)
g = "e2e"
POS.clear(); reset(); cfg = enable(); mock()
s1, n1 = add_cycle("L1", 1)
v = N.build_view(cfg)
exp = N.thirds(n1)["neutral"]
check(g, "preview: verified close counted, neutral third ready, yield block present with APY", v["preview"]["can_store"] and abs(v["preview"]["move_total"] - exp) < 1e-9 and v["yield"]["supply_apy"] == 0.0416 and not v["problems"], v["problems"])
rc, out = cap(N.do_store, cfg_now(), None, False)
check(g, "store without typing STORE: refused, nothing called", rc == 2 and DEP == [] and "Type STORE" in out)
rc, out = cap(N.do_store, cfg_now(), "STORE", False)
check(g, "live OFF: deposit only SIMULATED (dry), no ledger row", rc == 0 and DEP == [("L1", exp, True)] and "SIMULATED" in out and "Kamino" in out and not ledger_rows("store_profits"), out)
enable(live=True); DEP.clear()
rc, out = cap(N.do_store, cfg_now(), "STORE", False)
rows = ledger_rows("store_profits")
check(g, "live ON: ONE Kamino deposit of the neutral third, one ledger row (to kamino_usdc) with the tx", rc == 0 and DEP == [("L1", exp, False)] and len(rows) == 1 and rows[0]["to"] == "kamino_usdc" and rows[0]["tx"][0].startswith("DEPSIG"), out)
check(g, "usdc_transfer is never used in yield mode", TRANSFER == [])
rc, out = cap(N.do_store, cfg_now(), "STORE", False)
check(g, "second click does nothing", rc == 0 and len(DEP) == 1 and len(ledger_rows("store_profits")) == 1)
v = N.build_view(cfg_now())
check(g, "yield gauge: deposited = stored, value now from the receipt, tracks records", abs(v["yield"]["deposited"] - exp) < 1e-9 and v["yield"]["value_now"] > 0 and v["yield"]["tracks_ledger"], v["yield"])
check(g, "run.lock released", not R.LOCK.exists())
# errors
POS.clear(); reset(); cfg = enable(live=True); add_cycle("L1", 1, tag="e")
mock(dep=lambda n, u, d: (_ for _ in ()).throw(RuntimeError("simulate failed: {\"InstructionError\":[3,{\"Custom\":6000}]}")))
rc, out = cap(N.do_store, cfg_now(), "STORE", False)
check(g, "simulate error: stops, prints the exact text, no ledger row", rc == 1 and "Custom\":6000" in out and not ledger_rows("store_profits"))
mock(dep=lambda n, u, d: (_ for _ in ()).throw(R.Halt("send error (sig XYZ987, check the chain before any retry): boom")))
rc, out = cap(N.do_store, cfg_now(), "STORE", False)
check(g, "send error (Halt): HALT.json with the signature, no row, no retry", rc == 3 and "XYZ987" in R.HALT.read_text() and not ledger_rows("store_profits"))
R.HALT.unlink()
POS.clear(); mock(sol=0.011)
rc, out = cap(N.do_store, cfg_now(), "STORE", False)
check(g, "first deposit with too little SOL for the receipt rent: blocked, nothing sent", rc == 2 and DEP == [] and "receipt account" in out, out[-300:])
# auto
POS.clear(); reset(); cfg = enable(live=True, auto=True); add_cycle("L1", 1, tag="a"); mock()
with contextlib.redirect_stdout(io.StringIO()): rc = N.auto_run()
check(g, "auto ON + live ON: deposits once", rc == 0 and len(DEP) == 1 and len(ledger_rows("store_profits")) == 1)
with contextlib.redirect_stdout(io.StringIO()): N.auto_run()
check(g, "auto again: no double deposit", len(DEP) == 1)

# =============================== TEST STORE (yield)
g = "test-store"
POS.clear(); reset(); cfg = enable(live=False); mock()
for a in (0, 0.5, -1, 0.0001):
    rc, out = cap(N.do_test_store, cfg_now(), a, "STORE")
    if rc != 2 or DEP: break
check(g, "amounts outside 0.001-0.10 refused, nothing called", rc == 2 and DEP == [])
rc, out = cap(N.do_test_store, cfg_now(), 0.01, "store")
check(g, "no typed STORE: nothing sent", rc == 2 and DEP == [] and "Not confirmed" in out)
rc, out = cap(N.do_test_store, cfg_now(), 0.01, "STORE")
check(g, "live OFF: simulates the deposit WITHOUT a key file, logs nothing", rc == 0 and DEP == [("L1", 0.01, True)] and "SIMULATED" in out and "simulation OK" in out and not (R.STATE / N.TEST_LOG).exists(), out)
enable(live=True); DEP.clear()
rc, out = cap(N.do_test_store, cfg_now(), 0.01, "STORE")
check(g, "live ON but no key file: blocked before anything is signed", rc == 2 and DEP == [] and "no trading wallet with a key file" in out)
(HERE / "keys").mkdir(exist_ok=True); (HERE / "keys" / "L1.json").write_text("[0]")
readback(-0.01, 0.008333)
rc, out = cap(N.do_test_store, cfg_now(), 0.01, "STORE")
rows = [json.loads(x) for x in (R.STATE / N.TEST_LOG).read_text().splitlines()]
check(g, "live ON: one deposit, VERIFIED read-back, TEST row with counted_as_profit false, venue Kamino", rc == 0 and DEP == [("L1", 0.01, False)] and "VERIFIED" in out and rows[0]["kind"] == "reserve_test"
      and rows[0]["counted_as_profit"] is False and rows[0]["verified"] and rows[0]["to"] == "kamino_usdc", out)
check(g, "profit ledger untouched by a test", not (R.STATE / R.LEDGER).exists() or not ledger_rows("store_profits"))
check(g, "verified test counts in the yield 'deposited' figure, never as stored profit", N.test_sent_total() == 0.01 and N.build_view(cfg_now())["yield"]["deposited"] == 0.01 and N.neutral_state(R.read_ledger())["stored_usdc"] == 0)
readback(-0.02, 0.01)
rc, out = cap(N.do_test_store, cfg_now(), 0.01, "STORE")
check(g, "read-back mismatch: rc 1, WARNING, Do NOT send it again, logged unverified", rc == 1 and "Do NOT send it again" in out and N.test_sent_total() == 0.01)
mock(dep=lambda n, u, d: (_ for _ in ()).throw(R.Halt("send error x")))
rc, out = cap(N.do_test_store, cfg_now(), 0.01, "STORE")
check(g, "send error: HALT written, rc 3", rc == 3 and R.HALT.exists()); R.HALT.unlink()

# =============================== WITHDRAW
g = "withdraw"
POS.clear(); reset(); cfg = enable(live=False); mock()
rc, out = cap(N.do_withdraw, cfg_now(), "all", None, "WITHDRAW")
check(g, "nothing deposited: nothing to withdraw, rc 2", rc == 2 and WD == [] and "nothing to withdraw" in out)
POS.update({"L1": 1_000_000})
rc, out = cap(N.do_withdraw, cfg_now(), "all", None, "withdraw")
check(g, "needs the typed word WITHDRAW", rc == 2 and WD == [] and "Type WITHDRAW" in out)
rc, out = cap(N.do_withdraw, cfg_now(), "all", None, "WITHDRAW")
check(g, "live OFF: withdraw only simulated, nothing logged", rc == 0 and WD == [("L1", "all", True)] and "SIMULATED" in out and not (R.STATE / N.WD_LOG).exists(), out)
rc, out = cap(N.do_withdraw, cfg_now(), "-1", None, "WITHDRAW")
check(g, "bad amount refused", rc == 2 and len(WD) == 1)
enable(live=True); WD.clear()
Y.read_back = lambda sig: {"meta": {"err": None, "preTokenBalances": [{"owner": L1, "mint": CMINT, "uiTokenAmount": {"uiAmountString": "1"}}, {"owner": L1, "mint": R.USDC, "uiTokenAmount": {"uiAmountString": "5"}}],
                                    "postTokenBalances": [{"owner": L1, "mint": CMINT, "uiTokenAmount": {"uiAmountString": "0.5"}}, {"owner": L1, "mint": R.USDC, "uiTokenAmount": {"uiAmountString": "5.6"}}]}}
rc, out = cap(N.do_withdraw, cfg_now(), "0.6", "L1", "WITHDRAW")
wrows = [json.loads(x) for x in (R.STATE / N.WD_LOG).read_text().splitlines()]
check(g, "live ON: one redeem back to the same wallet, verified, logged outside the profit ledger", rc == 0 and WD == [("L1", "0.6", False)] and wrows[0]["verified"] and wrows[0]["usdc_back"] == 0.6 and wrows[0]["counted_as_profit"] is False
      and not ledger_rows(), out)
check(g, "withdrawals reduce the 'deposited' figure", N.withdrawn_total() == 0.6)
POS.update({"L1": 1_000_000, "L2": 1_000_000})
rc, out = cap(N.do_withdraw, cfg_now(), "0.5", None, "WITHDRAW")
check(g, "an amount with two wallets holding positions needs --wallet", rc == 2 and "--wallet" in out)
c = cfg_now(); c["neutral"]["mode"] = "address"; c["neutral"]["address"] = "Vote111111111111111111111111111111111111111"
rc, out = cap(N.do_withdraw, c, "all", None, "WITHDRAW")
check(g, "address mode: withdraw refused (that reserve is your other wallet)", rc == 2 and "address mode" in out)
R.save_json(R.HALT, {"x": 1}); rc, out = cap(N.do_withdraw, cfg_now(), "all", None, "WITHDRAW"); R.HALT.unlink()
check(g, "HALT blocks withdraw", rc == 2 and "BLOCKED" in out)

# =============================== PANEL demo shows yield
g = "panel"
def http(method, path, port, token=None, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token: req.add_header("X-TCP-Token", token)
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    r = op.open(req, timeout=10); return r.status, r.read().decode()
shutil.rmtree(HERE / "neutral_demo", ignore_errors=True)
PORTD = 8898
threading.Thread(target=N.serve, args=(PORTD, True, True), daemon=True).start(); time.sleep(1.2)
code, html = http("GET", "/", PORTD)
tok = html.split('name="tcp-token" content="')[1].split('"')[0]
S = json.loads(http("GET", "/api/neutral", PORTD, tok)[1])
check(g, "demo panel is in yield mode, no reserve address shown", S["mode"] == "yield" and S["address"] is None and "KAMINO USDC YIELD" in html)
http("POST", "/api/store", PORTD, tok, {"confirm": "STORE"})
S = json.loads(http("GET", "/api/neutral", PORTD, tok)[1])
y = S["view"]["yield"]
check(g, "demo store: yield block shows deposited, value now, earned and APY", y["deposited"] == 0.333334 and y["value_now"] > y["deposited"] and y["supply_apy"] == 0.0416 and S["history"][0]["to"] == "kamino_usdc", y)
shutil.rmtree(HERE / "neutral_demo", ignore_errors=True)
for d in ("state", "logs", "packets", "keys"):
    shutil.rmtree(HERE / d, ignore_errors=True)

print("\n| group | passed | total |\n|---|---|---|")
for gr in dict.fromkeys(x[0] for x in ROWS):
    rs = [x for x in ROWS if x[0] == gr]; print(f"| {gr} | {sum(1 for x in rs if x[2])} | {len(rs)} |")
bad = [x for x in ROWS if not x[2]]
print(f"TOTAL {len(ROWS) - len(bad)}/{len(ROWS)} passed")
if not os.environ.get("ONION_TEST_DIR") and not os.environ.get("KEEP_TEST_DIR"):
    shutil.rmtree(HERE, ignore_errors=True)
sys.exit(1 if bad else 0)
