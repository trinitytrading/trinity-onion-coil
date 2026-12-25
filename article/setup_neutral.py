#!/usr/bin/env python3
"""
Trinity Neutral Reserve installer (plain-text installer). Read it before you run it.

What it does: unpacks the files listed at the bottom (as readable text, no encoding tricks) into the
folder this file is in. Before writing anything it checks a checksum of every file, so a bad copy/paste
is caught instead of installed. It never overwrites an existing file (use --force to replace), never
writes outside its own folder, never touches your keys, and runs nothing and downloads nothing.
"""
import hashlib, sys
from pathlib import Path

NEXT = """Neutral files are in place. Next, in the same folder:  python neutral.py --math-test   then   python neutral.py --setup   (Kamino USDC yield, the default; Mac/Linux: python3 / .venv/bin/python)"""


def main():
    here = Path(__file__).resolve().parent
    files, cur = {}, None
    for line in FILES.split("\n"):
        if line.startswith("@@@ "):
            _, name, digest = line.split()
            cur = files[name] = {"sha": digest, "lines": []}
        elif cur is not None:
            cur["lines"].append(line.rstrip())
    bad = []
    for name, f in files.items():
        body = [x for x in f["lines"] if x.strip()]
        if hashlib.sha256(("\n".join(body) + "\n").encode("utf-8")).hexdigest()[:16] != f["sha"]:
            bad.append(name)
        if name.startswith("/") or ".." in name or not all(c.isalnum() or c in "._-/" for c in name):
            sys.exit("refusing unsafe file name: " + name)
    if bad:
        sys.exit("NOTHING WAS WRITTEN. These files did not match their checksum: " + ", ".join(bad) +
                 "\nThe copy/paste lost or changed something. Copy the whole code block again and re-save this file.")
    for name, f in files.items():
        path = here / name
        if path.exists() and "--force" not in sys.argv:
            print(f"skipped  {name} (already exists; delete it or use --force to replace)")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "\n".join(f["lines"]).strip("\n") + "\n"
        with open(path, "w", encoding="utf-8", newline="\r\n" if name.endswith(".cmd") else "\n") as out:
            out.write(text)
        if name.endswith(".sh"):
            path.chmod(0o755)
        print(f"OK       {name} ({len(text):,} bytes, checksum verified)")
    print(NEXT)


FILES = r'''
@@@ neutral.py b74df1c9146c8f00
#!/usr/bin/env python3
"""
Trinity Neutral Reserve (Part 3 add-on for onion_runner.py). Local only. No AI agent.

What it does: splits realized, on-chain-verified profit in thirds and puts ONE third (USDC) to work as a
yield reserve: your own trading wallet deposits it into Kamino Lend's USDC reserve (main market) and keeps the
receipt token, so the reserve earns the USDC supply APY and stays in YOUR wallet. Withdraw any time.
The other two thirds stay in your trading wallets as bookkeeping. (Optional old mode: send to an address.)

    profit P  ->  P/3 other side (short fund or long)  |  P/3 self (reinvest)  |  P/3 Neutral reserve (earns yield)

  python neutral.py --math-test        # split math self-test, no network
  python neutral.py --setup            # Neutral ON, reserve = Kamino USDC yield in your own wallet (default)
  python neutral.py --setup --address YOUR_RESERVE_ADDRESS   # optional: send the third to an address instead
  python neutral.py --preview          # re-verify closes on-chain, show what Store profits would do + yield status
  python neutral.py --yield-status     # quick read: deposited, value now, earned, supply APY (no ledger work)
  python neutral.py --store            # Store profits (type STORE); simulate-only unless live is on
  python neutral.py --test-store 0.01  # TEST the reserve path with a tiny USDC amount (type STORE); logged as a TEST, never as profit
  python neutral.py --withdraw 0.05    # take USDC back out of the yield reserve (or: --withdraw all) (type WITHDRAW)
  python neutral.py --set-auto on|off  # auto-store switch (default OFF)
  python neutral.py --panel            # Neutral panel on http://127.0.0.1:8766 (--demo = sample data)
  python neutral.py --schedule         # run --auto every 5 minutes (Task Scheduler / cron / loop)

Safety: this file never reads, writes or prints a key (signing happens in onion_runner.py, pubkey match first).
Yield mode moves USDC only between your own wallet and Kamino's USDC reserve (deposit / withdraw), never your
JUP, never a borrow, never a swap, no obligation. Address mode sends USDC only, from your own trading wallet
to your own reserve address. Only closes the runner logged AND the chain confirms are counted. Simulates
first (a dry run needs no key), stops at the first error and prints its exact text. No priority fee.
It never retries a spend that already landed. Standard library plus onion_runner.py and neutral_yield.py.
"""
import argparse, json, os, re, secrets, shutil, subprocess, sys, threading, time, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import onion_runner as R
import neutral_yield as Y

CLOSES = ("long_sell_to_close", "short_buy_to_close")
DEFAULTS = {"enabled": False, "address": "", "auto_store": False, "min_move_usd": 0.25, "alert_usd": 1.0,
            "require_verified": True, "parked_elsewhere_usd": 0.0}
PORT, TOKEN, DEMO, DATA = 8766, secrets.token_urlsafe(24), False, HERE
JOB, JOB_LOCK, CFG_LOCK = {"state": "idle"}, threading.Lock(), threading.Lock()
B58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


# ------------------------------------------------------------------ pure math (no network, no files)
def r6(x):
    return round(float(x) + 0.0, 6)

def thirds(profit):
    """Public onion rule: every realized profit splits in thirds. Neutral takes the rounding remainder, so the parts sum exactly."""
    p = r6(profit)
    if p <= 0:
        return {"long": 0.0, "short": 0.0, "neutral": 0.0}
    a = r6(p / 3)
    return {"long": a, "short": a, "neutral": r6(p - 2 * a)}

def unstored_closes(entries):
    """Closed profits from the ledger that no store_profits row has consumed yet (a close counts once, by signature)."""
    done = set()
    for e in entries:
        if e.get("kind") == "store_profits":
            done.update(e.get("sigs") or [])
    out = []
    for e in entries:
        if e.get("kind") in CLOSES and e.get("sig") and e["sig"] not in done:
            net = float(e.get("net_profit_usdc") or 0)
            if net > 0:
                out.append({"sig": e["sig"], "wallet": e.get("wallet", "?"), "kind": e["kind"], "net": r6(net)})
    return out

def neutral_state(entries):
    """Everything derived from the append-only ledger. Nothing here is edited by hand."""
    s = {"stored_usdc": 0.0, "carry_by_wallet": {}, "long_cash_earmark": 0.0, "short_fund_earmark": 0.0, "stores": 0, "last_store": None}
    for e in entries:
        if e.get("kind") == "store_profits":
            s["stored_usdc"] = r6(s["stored_usdc"] + float(e["neutral_moved"]))
            s["carry_by_wallet"][e["wallet"]] = r6(e.get("carry") or 0)
            s["long_cash_earmark"] = r6(s["long_cash_earmark"] + float(e["thirds"]["long"]))
            s["short_fund_earmark"] = r6(s["short_fund_earmark"] + float(e["thirds"]["short"]))
            s["stores"] += 1
            s["last_store"] = {"ts": e.get("ts"), "wallet": e["wallet"], "usdc": e["neutral_moved"], "tx": e.get("tx")}
    s["carry_by_wallet"] = {w: v for w, v in s["carry_by_wallet"].items() if v > 1e-9}
    return s

def preview(entries, verified=None, min_move=0.25, wallet_usdc=None):
    """What a Store profits click would do. verified = set of close signatures the chain confirmed (None = trust the ledger).
    wallet_usdc = {wallet: USDC it holds}. Each wallet is handled alone; one below the minimum keeps accruing."""
    rows = unstored_closes(entries)
    skipped = []
    if verified is not None:
        skipped = [r for r in rows if r["sig"] not in verified]
        rows = [r for r in rows if r["sig"] in verified]
    carry_in = neutral_state(entries)["carry_by_wallet"]
    ws, tot = {}, {"long": 0.0, "short": 0.0, "neutral": 0.0}
    for w in sorted({r["wallet"] for r in rows} | set(carry_in)):
        mine = [r for r in rows if r["wallet"] == w]
        t = {"long": 0.0, "short": 0.0, "neutral": 0.0}
        for r in mine:
            x = thirds(r["net"])
            for k in t:
                t[k] = r6(t[k] + x[k])
        for k in tot:
            tot[k] = r6(tot[k] + t[k])
        due = r6(carry_in.get(w, 0.0) + t["neutral"])
        have = None if wallet_usdc is None else float(wallet_usdc.get(w, 0.0))
        move = r6(due if have is None else min(due, have))
        go = move >= min_move
        why = None
        if not go:
            why = (f"{w} holds only ${have:.4f} USDC, needs at least ${min_move}" if have is not None and have < min(due, min_move)
                   else f"neutral third ${due:.4f} is under the ${min_move} minimum; it keeps accruing")
        ws[w] = {"closes": mine, "basis": r6(sum(r["net"] for r in mine)), "thirds": t, "carry_in": r6(carry_in.get(w, 0.0)), "due": due,
                 "move": move if go else 0.0, "carry_after": r6(due - move) if go else r6(carry_in.get(w, 0.0)), "go": go, "reason": why}
    total = r6(sum(v["move"] for v in ws.values()))
    return {"wallets": ws, "unstored_basis": r6(sum(r["net"] for r in rows)), "thirds": tot, "skipped_unverified": skipped, "move_total": total,
            "can_store": total > 0, "why_not": None if total > 0 else (next((v["reason"] for v in ws.values() if v["reason"]), None) or "no verified closed profit waiting")}

def store_event(w, d, tx, ts, to="address"):
    """The ledger row for one wallet's store. Written the moment its transfer lands; consumes that wallet's closes."""
    return {"ts": ts, "kind": "store_profits", "wallet": w, "basis_usdc": d["basis"], "thirds": d["thirds"], "neutral_moved": d["move"],
            "carry": d["carry_after"], "sigs": [r["sig"] for r in d["closes"]], "tx": tx, "to": to}

def yield_summary(pos, stored, tests, withdrawn, apy):
    """Yield reserve: what went in (profit stores + verified tests - withdrawals) vs what the receipt tokens are worth now."""
    value = r6(sum(p["usdc_value"] for p in pos.values()))
    principal = r6(stored + tests - withdrawn)
    earned = r6(value - principal)
    return {"venue": Y.VENUE, "deposited": principal, "value_now": value, "earned": earned, "supply_apy": apy,
            "tracks_ledger": -0.01 <= earned <= max(0.01, 0.10 * principal), "wallets": pos}

def gauge(reserve_usdc, state, parked=0.0, total_funds=None):
    """Reserve gauge: on-chain reserve USDC vs what the ledger says was stored (minus anything you parked in a lending vault by hand)."""
    exp = r6(state["stored_usdc"] - float(parked or 0))
    gap = r6(float(reserve_usdc) - exp)
    return {"onchain": r6(reserve_usdc), "ledger_expected": exp, "gap": gap, "tracks_ledger": abs(gap) <= 0.01,
            "pct_of_funds": r6(100 * float(reserve_usdc) / total_funds) if total_funds else None}

def math_test():
    t = thirds(1.00)
    assert t == {"long": 0.333333, "short": 0.333333, "neutral": 0.333334} and abs(sum(t.values()) - 1) < 1e-9, t
    assert thirds(0)["neutral"] == 0 and thirds(-0.5)["neutral"] == 0
    led = [{"kind": "long_sell_to_close", "sig": "a", "net_profit_usdc": 0.6, "wallet": "L1"}, {"kind": "short_buy_to_close", "sig": "b", "net_profit_usdc": 0.4, "wallet": "L1"}]
    p = preview(led, wallet_usdc={"L1": 5})
    assert p["move_total"] == 0.333334 and p["can_store"] and p["unstored_basis"] == 1.0, p
    led.append(store_event("L1", p["wallets"]["L1"], ["tx1"], "t"))
    assert unstored_closes(led) == [] and not preview(led)["can_store"], "a second click must do nothing"
    assert preview([{"kind": "long_sell_to_close", "sig": "c", "net_profit_usdc": 0.3, "wallet": "L1"}])["can_store"] is False
    p = preview([{"kind": "long_sell_to_close", "sig": "d", "net_profit_usdc": 3.0, "wallet": "L1"}], wallet_usdc={"L1": 0.4})
    assert p["move_total"] == 0.4 and p["wallets"]["L1"]["carry_after"] == 0.6, p
    tx = {"meta": {"err": None, "preTokenBalances": [{"owner": "S", "mint": "M", "uiTokenAmount": {"uiAmountString": "1.0"}}, {"owner": "D", "mint": "M", "uiTokenAmount": {"uiAmountString": "2.0"}}],
                   "postTokenBalances": [{"owner": "S", "mint": "M", "uiTokenAmount": {"uiAmountString": "0.99"}}, {"owner": "D", "mint": "M", "uiTokenAmount": {"uiAmountString": "2.01"}}]}}
    assert verify_test_tx(tx, "S", "D", "M", 0.01) == (True, 0.01, -0.01) and not verify_test_tx(tx, "S", "D", "M", 0.02)[0], "test-store read-back"
    assert not verify_test_tx({"meta": {"err": {"x": 1}}}, "S", "D", "M", 0.01)[0] and not verify_test_tx(None, "S", "D", "M", 0.01)[0]
    assert unstored_closes([{"kind": TEST_KIND, "amount_usdc": 0.01, "sig": "t"}]) == [] and neutral_state([{"kind": TEST_KIND, "amount_usdc": 0.01}])["stored_usdc"] == 0.0, "a test is never profit"
    rs = {"available": 600_000_000, "borrowed_sf": 600_000_000 * 2 ** 60, "fees_sf": 0, "c_supply": 1_000_000_000}
    assert Y.ctoken_to_usdc_raw(1_000_000, rs) == 1_200_000 and Y.usdc_to_ctoken_raw(1_200_000, rs) == 1_000_000 and Y.usdc_to_ctoken_raw(1, rs, up=True) == 1, "kUSDC rate"
    ys = yield_summary({"L1": {"usdc_value": 1.02}}, 1.0, 0.01, 0.0, 0.04)
    assert ys["deposited"] == 1.01 and ys["earned"] == 0.01 and ys["tracks_ledger"], ys
    assert not yield_summary({"L1": {"usdc_value": 0.5}}, 1.0, 0, 0, None)["tracks_ledger"], "a withdrawal outside this tool is flagged"
    print("math-test OK: thirds sum exactly, one click per close, minimum accrues, short wallet carries the rest, test sends are never profit, kUSDC math")


# ------------------------------------------------------------------ config + chain
def ncfg(cfg):
    raw = cfg.get("neutral") or {}
    mode = raw.get("mode") or ("address" if raw.get("address") else "yield")   # old configs with an address keep working
    return {**DEFAULTS, **raw, "mode": mode if mode in ("yield", "address") else "yield"}

def is_yield(n):
    return n["mode"] == "yield"

def valid_addr(a):
    if not B58.match(a or ""):
        return False
    try:
        from solders.pubkey import Pubkey
        Pubkey.from_string(a)
    except ImportError:
        pass
    except Exception:
        return False
    return True

def static_gates(cfg, n):
    """Problems that block a store regardless of the chain."""
    p = []
    if not n["enabled"]:
        p.append("Neutral is off: run  python neutral.py --setup")
    if not is_yield(n) and not valid_addr(n["address"]):
        p.append("no valid reserve address in config.json (neutral.address)")
    if not is_yield(n) and n["address"] and any(n["address"] == w.get("address") for w in cfg.get("longs", [])):
        p.append("the reserve address is one of your trading wallets; it must be a separate address you own")
    if (cfg.get("reserve") or {}).get("address"):
        p.append("reserve.address in config.json is not empty: the Part 1 auto-forward would also move profit. Empty it, or re-run --setup --replace-reserve")
    if R.HALT.exists():
        p.append("state/HALT.json exists: read it, fix the cause, then clear it (panel: Clear HALT)")
    if R.PAUSE.exists():
        p.append("state/PAUSE.json exists (Pause all is on)")
    return p

def verified_close_sigs():
    """Closes whose every logged transaction the chain confirms, with a ledger P/L within $0.01 of the chain."""
    cache = R.load_json(R.STATE / "verify-cache.json", {})
    sol_px = R.sol_usd()
    cycles = [R.verify_cycle(c, cache, sol_px) for c in R.cycles_from_state()]
    R.STATE.mkdir(exist_ok=True)
    R.save_json(R.STATE / "verify-cache.json", cache)
    by = {c["close_sig"]: c for c in cycles if c["verified"]}
    ok = set()
    for e in R.read_ledger():
        c = by.get(e.get("sig"))
        if e.get("kind") in CLOSES and c and e.get("net_profit_usdc") is not None and abs(float(e["net_profit_usdc"]) - c["net_usdc"]) <= 0.01:
            ok.add(e["sig"])
    return ok

def build_view(cfg):
    """Everything the CLI and panel show. Reads the chain (balances, confirmations); never writes a ledger row."""
    R.configure(cfg)
    n = ncfg(cfg)
    R.C["reserve"] = {"address": n["address"]}
    entries = R.read_ledger()
    st = neutral_state(entries)
    yl = is_yield(n)
    v = {"ts": R.stamp(), "enabled": n["enabled"], "auto_store": n["auto_store"], "live": bool(cfg.get("live")), "min_move_usd": n["min_move_usd"],
         "alert_usd": n["alert_usd"], "mode": n["mode"], "address": "" if yl else n["address"], "venue": Y.VENUE if yl else "address",
         "ledger_rows": len(entries), "state": st, "problems": static_gates(cfg, n), "notes": []}
    if R.C.get("no_addr"):
        v["problems"].append("no trading wallet address in config.json yet (run Part 1 first)")
    if v["problems"] and not (n["enabled"] and (yl or valid_addr(n["address"]))):
        v["preview"] = preview(entries, verified=set(), min_move=n["min_move_usd"])
        return v
    names = [w["name"] for w in R.C["longs"]]
    addrs = {w["name"]: w["address"] for w in R.C["longs"]}
    if not yl:
        addrs["reserve"] = n["address"]
    bal = R.read_balances(addrs)
    if not yl and not R.rpc("getAccountInfo", [R.ata(n["address"], R.USDC), {"encoding": "base64"}])["value"]:
        v["problems"].append("the reserve address has no USDC token account yet: send it a little USDC once from your wallet app (this package never creates it)")
    verified = verified_close_sigs() if n["require_verified"] else None
    v["preview"] = preview(entries, verified, n["min_move_usd"], {k: bal[k]["usdc"] for k in names})
    v["balances"] = bal
    tf = sum(b["usdc"] for b in bal.values())
    tsent = test_sent_total()
    if yl:
        pos = Y.positions({k: addrs[k] for k in names})
        v["yield"] = yield_summary(pos, st["stored_usdc"], tsent, withdrawn_total(), Y.supply_apy())
        g = v["yield"]
        v["gauge"] = {"onchain": g["value_now"], "ledger_expected": g["deposited"], "gap": g["earned"], "tracks_ledger": g["tracks_ledger"],
                      "pct_of_funds": r6(100 * g["value_now"] / (tf + g["value_now"])) if (tf + g["value_now"]) else None}
        for w, d in v["preview"]["wallets"].items():
            if d["go"] and w in bal and not pos.get(w, {}).get("exists") and bal[w]["sol"] < R.C["min_sol"] + Y.ATA_RENT + 0.00002:
                v["problems"].append(f"{w} SOL {bal[w]['sol']} is too low: the first deposit opens a receipt account ({Y.ATA_RENT} SOL rent, refunded on full withdraw) and must keep the {R.C['min_sol']} floor")
    else:
        v["gauge"] = gauge(bal["reserve"]["usdc"], st, float(n["parked_elsewhere_usd"] or 0) - tsent, tf or None)
    if tsent:
        v["notes"].append(f"${tsent:.6f} USDC of TEST sends are in the reserve (logged in state/{TEST_LOG}, not profit)")
    for w, d in v["preview"]["wallets"].items():
        if d["go"] and w in bal and bal[w]["sol"] < R.C["min_sol"] + 0.00002:
            v["problems"].append(f"{w} SOL {bal[w]['sol']} is below the {R.C['min_sol']} floor")
    return v

def say_yield(y):
    apy = "n/a" if y.get("supply_apy") is None else f"{100 * y['supply_apy']:.2f}%"
    print(f"  Yield reserve ({y['venue']}): deposited ${y['deposited']:.6f}  value now ${y['value_now']:.6f}  earned ${y['earned']:.6f}  supply APY {apy}")
    for w, p in y["wallets"].items():
        if p["exists"]:
            print(f"    {w}: {p['ctoken']:.6f} kUSDC receipt = ${p['usdc_value']:.6f} USDC  (account {p['receipt_account']})")
    if not y["tracks_ledger"]:
        print("    note: the position does not match this tool's records (a deposit or withdrawal happened outside it)")

def save_view(v):
    R.STATE.mkdir(exist_ok=True)
    R.save_json(R.STATE / "neutral-preview.json", v)

def say_preview(v):
    pv = v["preview"]
    print(f"Neutral reserve  {v['ts']}   Neutral is {'ON' if v['enabled'] else 'OFF'}   reserve: {'Kamino USDC yield (your wallet)' if v.get('mode', 'yield') == 'yield' else 'address'}   live {'ON' if v['live'] else 'OFF (simulate only)'}")
    for p in v["problems"]:
        print("  BLOCKED: " + p)
    t = pv["thirds"]
    print(f"  Unstored verified profit ${pv['unstored_basis']:.6f}  ->  long reinvest ${t['long']:.6f} | short fund ${t['short']:.6f} | neutral ${t['neutral']:.6f}")
    for w, d in pv["wallets"].items():
        print(f"  {w}: {'WILL MOVE' if d['go'] else 'waits    '} ${d['move']:.6f} USDC to the reserve" + (" (Kamino deposit, stays in your wallet)" if v.get("mode") == "yield" else "") + (f"  ({d['reason']})" if d["reason"] else ""))
    for s in pv["skipped_unverified"]:
        print(f"  not counted yet (chain has not confirmed it): {s['wallet']} +${s['net']:.6f} {s['sig'][:12]}..")
    if v.get("yield"):
        say_yield(v["yield"])
    elif v.get("gauge"):
        g = v["gauge"]
        print(f"  Reserve on-chain ${g['onchain']:.6f}  ledger expects ${g['ledger_expected']:.6f}  tracks ledger: {'yes' if g['tracks_ledger'] else 'NO (a deposit or withdrawal happened outside this tool)'}")
    for x in v.get("notes") or []:
        print("  note: " + x)
    print("  " + ("Ready: python neutral.py --store" if pv["can_store"] and not v["problems"] else (pv["why_not"] or "Nothing to store.")))

def send_to_reserve(n, w, usd, dry):
    """The ONLY place a store or a test moves money in. Yield: deposit into Kamino from the same wallet. Address: USDC transfer.
    Returns (signature or None, simulation info)."""
    if is_yield(n):
        return Y.deposit(w, usd, dry)
    return R.usdc_transfer(w, usd, dry=dry), {}

def do_store(cfg, confirm, auto):
    n = ncfg(cfg)
    live = bool(cfg.get("live"))
    v = build_view(cfg)
    save_view(v)
    say_preview(v)
    if v["problems"]:
        return 2
    pv = v["preview"]
    if not pv["can_store"]:
        return 0
    if auto and not live:
        print("auto-store: live is OFF, so nothing is simulated or sent")
        return 0
    if not auto and confirm != "STORE":
        print("Type STORE to confirm:  python neutral.py --store --confirm STORE   (or use the panel button)")
        return 2
    R.STATE.mkdir(exist_ok=True)
    if R.LOCK.exists() and time.time() - R.LOCK.stat().st_mtime < 600:
        print("a runner cycle is in progress (state/run.lock); try again in a minute")
        return 2
    R.LOCK.write_text("neutral " + R.stamp())
    try:
        for w, d in pv["wallets"].items():
            if not d["go"]:
                continue
            try:
                sig = send_to_reserve(n, w, d["move"], not live)[0]
            except R.Halt as e:
                R.save_json(R.HALT, {"at": R.stamp(), "error": str(e)})
                print("HALT: " + str(e))
                return 3
            except Exception as e:
                print(f"ERROR on {w}: {str(e)[:600]}")
                return 1
            dest = "Kamino USDC yield (your wallet)" if is_yield(n) else "reserve"
            if sig:
                R.append_jsonl(R.STATE / R.LEDGER, store_event(w, d, [sig], R.stamp(), "kamino_usdc" if is_yield(n) else "address"))
                print(f"STORED {w}: ${d['move']:.6f} USDC -> {dest}  https://solscan.io/tx/{sig}")
            else:
                print(f"SIMULATED {w}: ${d['move']:.6f} USDC -> {dest} (" + ("live is OFF" if not live else "no key file") + ", nothing sent, nothing written)")
    finally:
        try:
            R.LOCK.unlink()
        except FileNotFoundError:
            pass
    if live:
        save_view(build_view(cfg))
    return 0


# ------------------------------------------------------------------ reserve TEST (never profit), withdraw, status
TEST_LOG, TEST_KIND, TEST_MIN, TEST_MAX = "reserve_tests.jsonl", "reserve_test", 0.001, 0.10
WD_LOG, WD_KIND = "reserve_withdrawals.jsonl", "reserve_withdraw"

def jsonl_rows(name):
    p = DATA / "state" / name
    if not p.exists():
        return []
    out = []
    for x in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(x))
        except ValueError:
            pass
    return out

def test_rows():
    return jsonl_rows(TEST_LOG)

def test_sent_total():
    """USDC put in the reserve by --test-store (chain-verified rows only). Kept OUT of the profit ledger."""
    return r6(sum(float(r.get("amount_usdc") or 0) for r in test_rows() if r.get("kind") == TEST_KIND and r.get("verified")))

def withdrawn_total():
    """USDC taken back out of the yield reserve with --withdraw (chain-verified rows only)."""
    return r6(sum(float(r.get("usdc_back") or 0) for r in jsonl_rows(WD_LOG) if r.get("kind") == WD_KIND and r.get("verified")))

def usdc_delta(tx, owner, mint):
    """Change in `owner`'s `mint` balance in a getTransaction(jsonParsed) result. None if the tx is missing, unreadable or failed."""
    m = (tx or {}).get("meta")
    if not m or m.get("err"):
        return None
    def bal(lst):
        return sum(float(b["uiTokenAmount"]["uiAmountString"]) for b in (lst or []) if b.get("owner") == owner and b.get("mint") == mint)
    return r6(bal(m.get("postTokenBalances")) - bal(m.get("preTokenBalances")))

def verify_test_tx(tx, src, dst, mint, amount):
    """Address mode: the chain must show exactly `amount` leaving src and arriving at dst."""
    to_dst, from_src = usdc_delta(tx, dst, mint), usdc_delta(tx, src, mint)
    ok = to_dst is not None and from_src is not None and abs(to_dst - amount) < 1e-6 and abs(from_src + amount) < 1e-6
    return ok, to_dst, from_src

def ask_word(confirm, word):
    typed = confirm
    if typed is None and sys.stdin.isatty():
        try:
            typed = input(f"Type {word} to confirm: ")
        except EOFError:
            typed = ""
    return (typed or "").strip() == word

def take_lock(tag):
    R.STATE.mkdir(exist_ok=True)
    if R.LOCK.exists() and time.time() - R.LOCK.stat().st_mtime < 600:
        print("a runner cycle is in progress (state/run.lock); try again in a minute")
        return False
    R.LOCK.write_text(tag + " " + R.stamp())
    return True

def drop_lock():
    try:
        R.LOCK.unlink()
    except FileNotFoundError:
        pass

def say_sim(info):
    if info.get("units") is not None:
        print(f"  simulation OK: {info['units']} compute units, no priority fee" + (f", USDC {info['usdc_change']:+.6f}, kUSDC {info['ctoken_change']:+.6f}" if "usdc_change" in info else ""))

def do_test_store(cfg, amount, confirm):
    """Put a tiny, exact USDC amount through the reserve path from your first trading wallet, to prove it works.
    Yield mode: deposit into Kamino (receipt stays in that wallet). Address mode: send to your reserve address.
    Needs live ON and the typed word STORE. Previews first, simulates first, sends once, re-reads the transaction from the chain.
    Logged in state/reserve_tests.jsonl as a TEST. It is never written to the profit ledger, so it is never counted as profit."""
    try:
        amt = r6(amount)
    except (TypeError, ValueError):
        print("--test-store needs an amount in USDC, for example 0.01")
        return 2
    if not (TEST_MIN <= amt <= TEST_MAX):
        print(f"--test-store amount must be between {TEST_MIN} and {TEST_MAX} USDC (this is a tiny test, not a transfer tool)")
        return 2
    n = ncfg(cfg)
    yl = is_yield(n)
    live = bool(cfg.get("live"))
    v = build_view(cfg)
    save_view(v)
    print(f"Reserve TEST {'deposit' if yl else 'transfer'}  {v['ts']}   live {'ON' if live else 'OFF (simulate only)'}")
    for p in v["problems"]:
        print("  BLOCKED: " + p)
    if v["problems"]:
        return 2
    src = next((w for w in R.C["longs"] if w.get("enabled", True) and ((yl and not live) or Y.has_key(w))), None)
    if src is None:
        print("  BLOCKED: no trading wallet with a key file on this computer (a test send needs the key; add it first)")
        return 2
    name, bal = src["name"], v["balances"][src["name"]]
    if bal["usdc"] < amt:
        print(f"  BLOCKED: {name} has {bal['usdc']:.6f} USDC, less than the {amt:.6f} test amount")
        return 2
    if bal["sol"] < R.C["min_sol"] + 0.00002:
        print(f"  BLOCKED: {name} SOL {bal['sol']} is below the {R.C['min_sol']} floor")
        return 2
    dest = f"{Y.VENUE} (receipt stays in {name})" if yl else f"your reserve {v['address']}"
    print(f"  {'WILL SEND' if live else 'WOULD SEND (live is OFF: simulate only)'} exactly ${amt:.6f} USDC   from {name} {src['address']}   to {dest}")
    print("  This is a TEST. It is logged separately and is never counted as profit; no profit row is consumed.")
    if not ask_word(confirm, "STORE"):
        print("Not confirmed, nothing sent. Type STORE to confirm:  python neutral.py --test-store " + f"{amt:g} --confirm STORE")
        return 2
    if not take_lock("neutral-test"):
        return 2
    try:
        info = {}
        try:
            sig, info = send_to_reserve(n, name, amt, not live)
        except R.Halt as e:
            R.save_json(R.HALT, {"at": R.stamp(), "error": str(e)})
            print("HALT: " + str(e))
            return 3
        except Exception as e:
            print(f"ERROR: {str(e)[:600]}")
            return 1
        say_sim(info)
        if not sig:
            print(f"SIMULATED: ${amt:.6f} USDC {name} -> {'Kamino USDC yield' if yl else 'reserve'} (live is OFF, nothing sent, nothing written). Turn live on to send the test.")
            return 0
        tx = Y.read_back(sig)
        row = {"ts": R.stamp(), "kind": TEST_KIND, "wallet": name, "from": src["address"], "amount_usdc": amt, "tx": sig, "counted_as_profit": False}
        if yl:
            ok, d = Y.verify_deposit(tx, src["address"], info.get("c_mint"), amt)
            row.update({"to": "kamino_usdc", "venue": Y.VENUE, "verified": ok, "chain_usdc_change": d and d[0], "chain_ktoken_change": d and d[1]})
            seen = f"{name} USDC {d[0]:+.6f}, kUSDC receipt {d[1]:+.6f}" if d else "no read-back"
        else:
            ok, to_dst, from_src = verify_test_tx(tx, src["address"], v["address"], R.USDC, amt)
            row.update({"to": v["address"], "verified": ok, "chain_to_reserve": to_dst, "chain_from_wallet": from_src})
            seen = f"reserve +{to_dst}, {name} {from_src}"
        R.append_jsonl(R.STATE / TEST_LOG, row)
        print(f"TEST SENT: ${amt:.6f} USDC {name} -> {'Kamino USDC yield' if yl else 'reserve'}  https://solscan.io/tx/{sig}")
        if ok:
            print(f"VERIFIED on-chain: {seen}. Logged in state/{TEST_LOG} as a TEST (not profit).")
            return 0
        print(f"WARNING: the transaction landed but the chain read-back did not match ({seen}). Logged as unverified. Check the link above. Do NOT send it again.")
        return 1
    finally:
        drop_lock()

def do_withdraw(cfg, amount, wallet_name, confirm):
    """Yield mode: redeem the Kamino receipt back to USDC in the SAME wallet. amount = USDC or 'all'. Type WITHDRAW.
    Live gate: with live OFF it only simulates. Logged in state/reserve_withdrawals.jsonl (never the profit ledger)."""
    n = ncfg(cfg)
    if not is_yield(n):
        print("withdraw is for the yield reserve; in address mode the reserve is your other wallet (use your wallet app)")
        return 2
    live = bool(cfg.get("live"))
    R.configure(cfg)
    probs = [p for p in static_gates(cfg, n) if "Neutral is off" not in p]
    for p in probs:
        print("  BLOCKED: " + p)
    if probs:
        return 2
    if str(amount).lower() != "all":
        try:
            if float(amount) <= 0:
                raise ValueError
        except ValueError:
            print("--withdraw needs a USDC amount (for example 0.05) or the word all")
            return 2
    names = [w["name"] for w in R.C["longs"]]
    pos = Y.positions({w["name"]: w["address"] for w in R.C["longs"]})
    targets = [wallet_name] if wallet_name else [w for w in names if pos[w]["exists"] and pos[w]["ctoken"] > 0]
    if not targets or any(t not in pos or not pos[t]["exists"] or pos[t]["ctoken"] <= 0 for t in targets):
        print("  nothing to withdraw: no Kamino USDC position in " + (wallet_name or "any trading wallet"))
        return 2
    if str(amount).lower() != "all" and len(targets) > 1:
        print("  more than one wallet holds a position: add --wallet NAME to withdraw an amount (or use --withdraw all)")
        return 2
    for t in targets:
        print(f"  {'WILL WITHDRAW' if live else 'WOULD WITHDRAW (live is OFF: simulate only)'} {('everything' if str(amount).lower() == 'all' else '$' + str(amount))} "
              f"from {t}'s Kamino USDC position (worth ${pos[t]['usdc_value']:.6f}) back to {t}'s own USDC")
    if not ask_word(confirm, "WITHDRAW"):
        print("Not confirmed, nothing sent. Type WITHDRAW to confirm:  python neutral.py --withdraw " + f"{amount} --confirm WITHDRAW")
        return 2
    if not take_lock("neutral-withdraw"):
        return 2
    try:
        for t in targets:
            try:
                sig, info = Y.withdraw(t, amount, dry=not live)
            except R.Halt as e:
                R.save_json(R.HALT, {"at": R.stamp(), "error": str(e)})
                print("HALT: " + str(e))
                return 3
            except Exception as e:
                print(f"ERROR on {t}: {str(e)[:600]}")
                return 1
            say_sim(info)
            if not sig:
                print(f"SIMULATED {t}: redeem {info['ctoken']:.6f} kUSDC -> about ${info['expected_usdc']:.6f} USDC (live is OFF, nothing sent, nothing written)")
                continue
            tx = Y.read_back(sig)
            ok, d = Y.verify_withdraw(tx, R.wallet(t)["address"], info["c_mint"], info["ctoken"])
            R.append_jsonl(R.STATE / WD_LOG, {"ts": R.stamp(), "kind": WD_KIND, "wallet": t, "ctoken": info["ctoken"], "usdc_back": d[0] if d else None,
                                              "tx": sig, "verified": ok, "counted_as_profit": False})
            print(f"WITHDRAWN {t}: {info['ctoken']:.6f} kUSDC -> ${(d[0] if d else 0):.6f} USDC  https://solscan.io/tx/{sig}")
            if not ok:
                print("WARNING: the transaction landed but the chain read-back did not match. Logged as unverified. Check the link above. Do NOT send it again.")
                return 1
        return 0
    finally:
        drop_lock()

def yield_status(cfg):
    """Quick read for the status line / panel: deposited, value now, earned, APY. No ledger verification, no keys."""
    R.configure(cfg)
    st = neutral_state(R.read_ledger())
    pos = Y.positions({w["name"]: w["address"] for w in R.C["longs"]})
    return yield_summary(pos, st["stored_usdc"], test_sent_total(), withdrawn_total(), Y.supply_apy())

# ------------------------------------------------------------------ setup, scheduling
def setup(address, replace_reserve):
    cfg = R.load_json(R.CONFIG)
    if cfg is None:
        raise SystemExit("config.json not found: run Part 1 first")
    if not address:
        if (cfg.get("reserve") or {}).get("address"):
            if not replace_reserve:
                raise SystemExit("config.json already has reserve.address (the Part 1 auto-forward). Neutral replaces it. Re-run with --replace-reserve to clear it.")
            cfg["reserve"]["address"] = ""
        cfg["neutral"] = {**DEFAULTS, **(cfg.get("neutral") or {}), "enabled": True, "mode": "yield"}
        R.save_json(R.CONFIG, cfg)
        print(f"Neutral is ON. Reserve = {Y.VENUE} yield, held by your own trading wallet (no reserve address, no key needed here). Auto-store is OFF.")
        print("Store profits needs live trading, and asks you to type STORE. Withdraw any time:  python neutral.py --withdraw all")
        return
    if not valid_addr(address):
        raise SystemExit("that is not a valid Solana address")
    if any(address == w.get("address") for w in cfg.get("longs", [])):
        raise SystemExit("that address is one of your trading wallets; use a separate address you own (a second wallet in Phantom works)")
    if (cfg.get("reserve") or {}).get("address"):
        if not replace_reserve:
            raise SystemExit("config.json already has reserve.address (the Part 1 auto-forward). Neutral replaces it. Re-run with --replace-reserve to clear it.")
        cfg["reserve"]["address"] = ""
    cfg["neutral"] = {**DEFAULTS, **(cfg.get("neutral") or {}), "enabled": True, "address": address, "mode": "address"}
    R.save_json(R.CONFIG, cfg)
    print("Neutral is ON. Reserve address saved (an address only, never a key). Auto-store is OFF. Store profits needs live trading, and asks you to type STORE.")
    print("The reserve needs a USDC token account: if it is new, send it a small amount of USDC once from your wallet app.")

def set_auto(on):
    cfg = R.load_json(R.CONFIG) or {}
    with CFG_LOCK:
        cfg.setdefault("neutral", {})
        cfg["neutral"] = {**DEFAULTS, **cfg["neutral"], "auto_store": bool(on)}
        R.save_json(R.CONFIG, cfg)
    return bool(on)

def auto_run():
    cfg = R.load_json(R.CONFIG) or {}
    n = ncfg(cfg)
    if not (n["enabled"] and n["auto_store"]):
        return 0
    return do_store(cfg, None, True)

def ps(script, **env):
    p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, env={**os.environ, **{k: str(v) for k, v in env.items()}})
    return p.returncode, (p.stdout + p.stderr).strip()

def schedule(task, remove=False):
    if os.name == "nt":
        if remove:
            print(ps("$t=Get-ScheduledTask -TaskName $env:N_TASK -ErrorAction SilentlyContinue; if($t){Unregister-ScheduledTask -TaskName $env:N_TASK -Confirm:$false; 'removed task'}else{'no such task'}", N_TASK=task)[1])
            return
        rc, out = ps("$a=New-ScheduledTaskAction -Execute ('\"'+$env:N_DIR+'\\neutral_auto.cmd\"') -WorkingDirectory $env:N_DIR; "
                     "$t=New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5); "
                     "$s=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 4); "
                     "Register-ScheduledTask -TaskName $env:N_TASK -Action $a -Trigger $t -Settings $s -Force | Out-Null; (Get-ScheduledTask -TaskName $env:N_TASK).State", N_DIR=HERE, N_TASK=task)
        print(("task " + task + " registered: " + out.splitlines()[-1]) if rc == 0 else "could not register the task:\n" + out)
        return
    wrap = str(HERE / "neutral_auto.sh")
    if shutil.which("crontab"):
        p = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        lines = [x for x in (p.stdout.splitlines() if p.returncode == 0 else []) if wrap not in x]
        if not remove:
            lines.append(f"*/5 * * * * {wrap}")
        subprocess.run(["crontab", "-"], input="\n".join(lines) + ("\n" if lines else ""), text=True)
        print("cron: " + ("removed" if remove else "added  */5 * * * * " + wrap))
    else:
        print("cron is not on this computer. Run  nohup bash -c 'while :; do ./neutral_auto.sh; sleep 300; done' &  or schedule neutral_auto.sh yourself.")


# ------------------------------------------------------------------ panel (own tiny server, port 8766)
def runner_python():
    for c in (HERE / ".venv" / "Scripts" / "python.exe", HERE / ".venv" / "bin" / "python"):
        if c.exists():
            return str(c)
    return sys.executable

def panel_state():
    cfg = R.load_json(DATA / "config.json", {}) or {}
    n = ncfg(cfg)
    entries = []
    try:
        entries = [json.loads(x) for x in (DATA / "state" / "ledger.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    except FileNotFoundError:
        pass
    pv = R.load_json(DATA / "state" / "neutral-preview.json", None)
    st = neutral_state(entries)
    return {"demo": DEMO, "enabled": n["enabled"], "auto_store": n["auto_store"], "live": bool(cfg.get("live")), "min_move_usd": n["min_move_usd"], "alert_usd": n["alert_usd"],
            "mode": n["mode"], "venue": Y.VENUE if is_yield(n) else "address",
            "address": ((n["address"][:4] + ".." + n["address"][-4:]) if n["address"] and not is_yield(n) else None), "state": st, "view": pv,
            "stale": bool(pv and pv.get("ledger_rows") != len(entries)), "ledger_rows": len(entries),
            "halt": (DATA / "state" / "HALT.json").exists(), "paused": (DATA / "state" / "PAUSE.json").exists(), "job": dict(JOB),
            "history": [e for e in entries if e.get("kind") == "store_profits"][-8:][::-1]}

def demo_ledger(d):
    (d / "state").mkdir(parents=True, exist_ok=True)
    cfg = {"live": False, "timezone": "America/New_York", "longs": [{"name": "L1", "address": "DemoWalletL1" + "1" * 20, "enabled": True}],
           "neutral": {**DEFAULTS, "enabled": True, "mode": "yield"}}
    (d / "config.json").write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    rows = [{"ts": "2026-11-25 09:41 AM EST", "kind": "long_sell_to_close", "wallet": "L1", "net_profit_usdc": 0.42, "sig": "DEMO-close-A"},
            {"ts": "2026-11-25 11:05 AM EST", "kind": "short_buy_to_close", "wallet": "L1", "net_profit_usdc": 0.58, "sig": "DEMO-close-B"}]
    (d / "state" / "ledger.jsonl").write_text("\n".join(json.dumps(x) for x in rows) + "\n", encoding="utf-8")

def demo_refresh(d):
    entries = [json.loads(x) for x in (d / "state" / "ledger.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    st = neutral_state(entries)
    pv = preview(entries, None, 0.25, {"L1": 4.0})
    pos = {"L1": {"receipt_account": "DEMO", "exists": st["stored_usdc"] > 0, "ctoken": r6(st["stored_usdc"] / 1.2118), "usdc_value": r6(st["stored_usdc"] * 1.0004)}}
    y = yield_summary(pos, st["stored_usdc"], 0, 0, 0.0416)
    v = {"ts": "demo", "enabled": True, "auto_store": False, "live": False, "mode": "yield", "venue": Y.VENUE, "address": "", "ledger_rows": len(entries), "state": st, "problems": [],
         "notes": ["DEMO: sample ledger, no wallet, nothing is sent"], "preview": pv, "yield": y,
         "gauge": {"onchain": y["value_now"], "ledger_expected": y["deposited"], "gap": y["earned"], "tracks_ledger": y["tracks_ledger"], "pct_of_funds": r6(100 * y["value_now"] / 20.0)}}
    (d / "state" / "neutral-preview.json").write_text(json.dumps(v, indent=1), encoding="utf-8")

def job_bg(args, label):
    try:
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        p = subprocess.run([runner_python(), "neutral.py"] + args, cwd=str(HERE), capture_output=True, text=True, timeout=600, env=env, **kw)
        JOB.update({"state": "done" if p.returncode == 0 else "error", "label": label, "rc": p.returncode, "out": p.stdout[-1800:], "err": p.stderr[-500:]})
    except Exception as e:
        JOB.update({"state": "error", "label": label, "err": f"{type(e).__name__}: {e}"[:400]})

def start_job(args, label):
    with JOB_LOCK:
        if JOB.get("state") == "running":
            return 409, {"error": "another job is running"}
        JOB.clear()
        JOB.update({"state": "running", "label": label})
    threading.Thread(target=job_bg, args=(args, label), daemon=True).start()
    return 200, {"ok": True}

def api_refresh(body):
    if DEMO:
        demo_refresh(DATA)
        return 200, {"ok": True, "demo": True}
    return start_job(["--preview"], "refresh")

def api_store(body):
    if body.get("confirm") != "STORE":
        return 400, {"error": "Store profits needs confirm=STORE"}
    if DEMO:
        entries = [json.loads(x) for x in (DATA / "state" / "ledger.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        pv = preview(entries, None, 0.25, {"L1": 4.0})
        if not pv["can_store"]:
            return 400, {"error": pv["why_not"]}
        with open(DATA / "state" / "ledger.jsonl", "a", encoding="utf-8") as f:
            for w, d in pv["wallets"].items():
                if d["go"]:
                    f.write(json.dumps(store_event(w, d, ["DEMO-not-on-chain"], "demo", "kamino_usdc")) + "\n")
        demo_refresh(DATA)
        JOB.clear()
        JOB.update({"state": "done", "label": "store", "out": "DEMO: pretended to move the neutral third. Nothing was sent on-chain."})
        return 200, {"ok": True, "demo": True}
    return start_job(["--store", "--confirm", "STORE"], "store")

def api_auto(body):
    v = body.get("value")
    if not isinstance(v, bool):
        return 400, {"error": "value must be true/false"}
    if v and body.get("confirm") != "AUTO":
        return 400, {"error": "turning auto-store on needs confirm=AUTO"}
    if DEMO:
        return 400, {"error": "demo mode: auto-store switch is disabled"}
    set_auto(v)
    return 200, {"ok": True, "auto_store": v}

class H(BaseHTTPRequestHandler):
    server_version = "NeutralPanel/1"

    def log_message(self, *a):
        pass

    def _host_ok(self):
        host, o = (self.headers.get("Host") or "").lower(), self.headers.get("Origin")
        return host in (f"127.0.0.1:{PORT}", f"localhost:{PORT}") and (not o or o.lower() in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"))

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode("utf-8")
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                     ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _guard(self):
        path = urlparse(self.path).path
        if "keys" in path.lower() or ".." in path:
            self._send(403, {"error": "forbidden"}); return None
        if not self._host_ok():
            self._send(403, {"error": "bad host/origin"}); return None
        if path.startswith("/api/") and not secrets.compare_digest(self.headers.get("X-TCP-Token", ""), TOKEN):
            self._send(403, {"error": "bad token"}); return None
        return path

    def do_GET(self):
        path = self._guard()
        if path is None:
            return
        if path in ("/", "/index.html"):
            html = (HERE / "neutral_panel.html").read_text(encoding="utf-8").replace("__TCP_TOKEN__", TOKEN)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/api/neutral":
            try:
                return self._send(200, panel_state())
            except Exception as e:
                return self._send(500, {"error": f"{type(e).__name__}: {e}"[:300]})
        return self._send(204 if path == "/favicon.ico" else 404, b"" if path == "/favicon.ico" else {"error": "not found"})

    def do_POST(self):
        path = self._guard()
        if path is None:
            return
        if (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
            return self._send(415, {"error": "json only"})
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 4096)) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad json"})
        fn = {"/api/refresh": api_refresh, "/api/store": api_store, "/api/auto": api_auto}.get(path)
        if not fn:
            return self._send(404, {"error": "not found"})
        try:
            code, out = fn(body)
        except Exception as e:
            code, out = 500, {"error": f"{type(e).__name__}: {e}"[:300]}
        return self._send(code, out)

def serve(port, no_browser, demo):
    global PORT, DEMO, DATA
    PORT, DEMO = port, demo
    if demo:
        DATA = HERE / "neutral_demo"
        demo_ledger(DATA)
        demo_refresh(DATA)
    url = f"http://127.0.0.1:{PORT}/"
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError:
        print(f"Neutral panel already running (port {PORT} busy). Opening {url}")
        if not no_browser:
            webbrowser.open(url)
        return
    print(f"Neutral panel on {url}  (local only; close this window to stop){'  [DEMO DATA]' if demo else ''}")
    if not no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def main():
    ap = argparse.ArgumentParser(description="Trinity Neutral Reserve (local only)")
    ap.add_argument("--math-test", action="store_true")
    ap.add_argument("--setup", action="store_true")
    ap.add_argument("--address")
    ap.add_argument("--replace-reserve", action="store_true")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--store", action="store_true")
    ap.add_argument("--confirm")
    ap.add_argument("--test-store", type=float, metavar="USDC", help="put a tiny TEST amount through the reserve path (type STORE); never counted as profit")
    ap.add_argument("--withdraw", metavar="USDC|all", help="yield reserve: redeem back to USDC in the same wallet (type WITHDRAW)")
    ap.add_argument("--wallet", help="which trading wallet to withdraw from (default: every wallet that holds a position, with all)")
    ap.add_argument("--yield-status", action="store_true")
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--set-auto", choices=["on", "off"])
    ap.add_argument("--panel", action="store_true")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--port", type=int, default=int(os.environ.get("NEUTRAL_PORT", 8766)))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--schedule", action="store_true")
    ap.add_argument("--unschedule", action="store_true")
    ap.add_argument("--task-name", default="TrinityNeutralAuto")
    a = ap.parse_args()
    if a.math_test:
        math_test(); return
    if a.panel or a.demo:
        serve(a.port, a.no_browser, a.demo); return
    if a.setup:
        setup(a.address, a.replace_reserve); return
    if a.set_auto:
        if a.set_auto == "on":
            typed = a.confirm if a.confirm else (input("Auto-store moves the neutral third without asking each time (live trading must be on). Type AUTO to confirm: ") if sys.stdin.isatty() else "")
            if typed.strip() != "AUTO":
                raise SystemExit("not confirmed: auto-store stays OFF (type AUTO at the prompt, or add --confirm AUTO)")
        print(json.dumps({"auto_store": set_auto(a.set_auto == "on")})); return
    if a.schedule or a.unschedule:
        schedule(a.task_name, remove=a.unschedule); return
    cfg = R.load_json(R.CONFIG)
    if cfg is None:
        raise SystemExit("config.json not found: run Part 1 first")
    if a.auto:
        sys.exit(auto_run())
    if a.yield_status:
        y = yield_status(cfg)
        say_yield(y)
        print(json.dumps({k: v for k, v in y.items() if k != "wallets"}))
        return
    if a.test_store is not None:
        sys.exit(do_test_store(cfg, a.test_store, a.confirm))
    if a.withdraw is not None:
        sys.exit(do_withdraw(cfg, a.withdraw, a.wallet, a.confirm))
    if a.store:
        sys.exit(do_store(cfg, a.confirm, False))
    v = build_view(cfg)
    save_view(v)
    say_preview(v)

if __name__ == "__main__":
    main()

@@@ neutral_yield.py 6e4d4f991f713d2c
#!/usr/bin/env python3
"""
Trinity Neutral yield: the reserve third earns interest in Kamino Lend (main market, USDC reserve).

Your OWN trading wallet deposits USDC into Kamino's USDC reserve and receives Kamino's receipt token
(kUSDC, the reserve "collateral" token). The receipt token sits in that same wallet. Its USDC value grows
as borrowers pay interest, so the reserve earns yield without any borrow, loan or obligation.
Withdraw any time: the receipt token is redeemed back to USDC in the same wallet.

  deposit  = RefreshReserve + DepositReserveLiquidity  (USDC -> kUSDC, same wallet)
  withdraw = RefreshReserve + RedeemReserveCollateral  (kUSDC -> USDC, same wallet)

No borrow, no obligation, no swap, no JUP. Signing uses onion_runner.load_keypair (pubkey match first,
the key is never printed). Every transaction is simulated first; a dry run simulates WITHOUT any key
(unsigned, signature check off) so you can test with live OFF. Priority fee: none (compute price 0).
Stops at the first error and prints its exact text. Never retries a spend that already landed.
"""
import base64, json, math, struct, time

import onion_runner as R

KLEND = "KLend2g3cP87fffoy8q1mQqGKjrxjC8boSyAYavgmjD"
MARKET = "7u3HeHxYDLhnCoErrtycNokbQYbWGzLs6JSDqGAv5PfF"      # Kamino main market
RESERVE = "D6q6wuQSrifJKZYpR1M8R4YawnLDtDsMmWM1NbBmgJ59"     # its USDC reserve
SYSVAR_IX = "Sysvar1nstructions1111111111111111111111111"
SYSTEM = "11111111111111111111111111111111"
API = "https://api.kamino.finance"
VENUE = "Kamino Lend main market USDC"
DISC = {"refresh": bytes.fromhex("02da8aeb4fc91966"), "deposit": bytes.fromhex("a9c91e7e06cd6644"),
        "redeem": bytes.fromhex("ea75b57db98edc1d")}          # Anchor: sha256("global:<name>")[:8]
ATA_RENT = 0.00203928                                         # SOL, refunded when the receipt account is closed
CU_LIMIT = 200_000                                            # compute price is 0, so the priority fee is 0
F60 = 2 ** 60


# ------------------------------------------------------------------ pure (no network)
def pk(b):
    from solders.pubkey import Pubkey
    return str(Pubkey.from_bytes(bytes(b)))

def parse_reserve(data, market=MARKET):
    """Read the fields we need from a klend Reserve account and check the layout before trusting it."""
    d = bytes(data)
    if len(d) < 5256:
        raise RuntimeError(f"Kamino reserve account is {len(d)} bytes; layout not recognised, nothing was sent")
    u64 = lambda o: struct.unpack_from("<Q", d, o)[0]
    u128 = lambda o: int.from_bytes(d[o:o + 16], "little")
    r = {"lending_market": pk(d[32:64]), "liq_mint": pk(d[128:160]), "liq_supply": pk(d[160:192]),
         "available": u64(224), "borrowed_sf": u128(232), "decimals": u64(272),
         "fees_sf": u128(344) + u128(360) + u128(376), "liq_token_program": pk(d[408:440]),
         "c_mint": pk(d[2560:2592]), "c_supply": u64(2592), "last_slot": u64(16),
         "scope": pk(d[5112:5144]), "sb_price": pk(d[5160:5192]), "sb_twap": pk(d[5192:5224]), "pyth": pk(d[5224:5256])}
    bad = []
    if r["lending_market"] != market:
        bad.append("market")
    if r["liq_mint"] != R.USDC:
        bad.append("mint")
    if r["liq_token_program"] != R.TOKEN_PROGRAM:
        bad.append("token program")
    if r["decimals"] != 6:
        bad.append("decimals")
    if bad:
        raise RuntimeError("Kamino reserve layout check failed (" + ", ".join(bad) + "); nothing was sent. The program may have changed.")
    return r

def total_liquidity(r):
    """USDC (raw units) the reserve owes all depositors: available + borrowed - protocol and referrer fees."""
    return r["available"] + (r["borrowed_sf"] - r["fees_sf"]) / F60

def ctoken_to_usdc_raw(c_raw, r):
    if r["c_supply"] == 0:
        return int(c_raw)
    return int(math.floor(int(c_raw) * total_liquidity(r) / r["c_supply"]))

def usdc_to_ctoken_raw(u_raw, r, up=False):
    if r["c_supply"] == 0:
        return int(u_raw)
    x = int(u_raw) * r["c_supply"] / total_liquidity(r)
    return int(math.ceil(x) if up else math.floor(x))

def token_amount(acct_b64):
    """SPL token account amount (raw) from base64 account data; 0 if missing."""
    if not acct_b64:
        return 0
    d = base64.b64decode(acct_b64[0] if isinstance(acct_b64, list) else acct_b64)
    return struct.unpack_from("<Q", d, 64)[0] if len(d) >= 72 else 0

def deltas(tx, owner, c_mint):
    """(usdc_delta, ctoken_delta) for owner in a getTransaction(jsonParsed) result. None if missing or failed."""
    m = (tx or {}).get("meta")
    if not m or m.get("err"):
        return None
    def bal(lst, mint):
        return sum(float(b["uiTokenAmount"]["uiAmountString"]) for b in (lst or []) if b.get("owner") == owner and b.get("mint") == mint)
    return (round(bal(m.get("postTokenBalances"), R.USDC) - bal(m.get("preTokenBalances"), R.USDC), 6),
            round(bal(m.get("postTokenBalances"), c_mint) - bal(m.get("preTokenBalances"), c_mint), 6))

def verify_deposit(tx, owner, c_mint, amount):
    d = deltas(tx, owner, c_mint)
    ok = d is not None and abs(d[0] + amount) < 1e-6 and d[1] > 0
    return ok, d

def verify_withdraw(tx, owner, c_mint, c_ui):
    d = deltas(tx, owner, c_mint)
    ok = d is not None and abs(d[1] + c_ui) < 1e-6 and d[0] > 0
    return ok, d


# ------------------------------------------------------------------ instructions
def _ix(program, data, metas):
    from solders.pubkey import Pubkey
    from solders.instruction import Instruction, AccountMeta
    return Instruction(Pubkey.from_string(program), bytes(data), [AccountMeta(Pubkey.from_string(a), s, w) for a, s, w in metas])

def lma(market=MARKET):
    from solders.pubkey import Pubkey
    return str(Pubkey.find_program_address([b"lma", bytes(Pubkey.from_string(market))], Pubkey.from_string(KLEND))[0])

def opt(a):
    return KLEND if a == SYSTEM else a          # klend reads its own program id as "no oracle"

def refresh_ix(r, reserve=RESERVE, market=MARKET):
    return _ix(KLEND, DISC["refresh"], [(reserve, False, True), (market, False, False), (opt(r["pyth"]), False, False),
                                        (opt(r["sb_price"]), False, False), (opt(r["sb_twap"]), False, False), (opt(r["scope"]), False, False)])

def cu_ix():
    return _ix(R.CB_PROGRAM, b"\x02" + struct.pack("<I", CU_LIMIT), [])

def deposit_ixs(owner, usdc_raw, r, reserve=RESERVE, market=MARKET):
    usdc_ata, c_ata = R.ata(owner, R.USDC), R.ata(owner, r["c_mint"])
    return [cu_ix(),
            _ix(R.ATA_PROGRAM, b"\x01", [(owner, True, True), (c_ata, False, True), (owner, False, False), (r["c_mint"], False, False),
                                        (SYSTEM, False, False), (R.TOKEN_PROGRAM, False, False)]),   # create-if-missing, idempotent
            refresh_ix(r, reserve, market),
            _ix(KLEND, DISC["deposit"] + struct.pack("<Q", int(usdc_raw)), [
                (owner, True, False), (reserve, False, True), (market, False, False), (lma(market), False, False),
                (R.USDC, False, False), (r["liq_supply"], False, True), (r["c_mint"], False, True),
                (usdc_ata, False, True), (c_ata, False, True), (R.TOKEN_PROGRAM, False, False), (R.TOKEN_PROGRAM, False, False),
                (SYSVAR_IX, False, False)])]

def redeem_ixs(owner, c_raw, r, close_after=False, reserve=RESERVE, market=MARKET):
    usdc_ata, c_ata = R.ata(owner, R.USDC), R.ata(owner, r["c_mint"])
    ixs = [cu_ix(), refresh_ix(r, reserve, market),
           _ix(KLEND, DISC["redeem"] + struct.pack("<Q", int(c_raw)), [
               (owner, True, False), (market, False, False), (reserve, False, True), (lma(market), False, False),
               (R.USDC, False, False), (r["c_mint"], False, True), (r["liq_supply"], False, True),
               (c_ata, False, True), (usdc_ata, False, True), (R.TOKEN_PROGRAM, False, False), (R.TOKEN_PROGRAM, False, False),
               (SYSVAR_IX, False, False)])]
    if close_after:   # empty receipt account: close it so its rent comes back to the same wallet
        ixs.append(_ix(R.TOKEN_PROGRAM, b"\x09", [(c_ata, False, True), (owner, False, True), (owner, True, False)]))
    return ixs


# ------------------------------------------------------------------ chain reads
def read_reserve(reserve=RESERVE, market=MARKET):
    v = R.rpc("getAccountInfo", [reserve, {"encoding": "base64", "commitment": "confirmed"}])["value"]
    if not v or v.get("owner") != KLEND:
        raise RuntimeError("Kamino USDC reserve account not found or not owned by klend; nothing was sent")
    return parse_reserve(base64.b64decode(v["data"][0]), market)

def supply_apy(reserve=RESERVE, market=MARKET):
    """Current supply APY from Kamino's public API (display only). None if unreachable."""
    try:
        rows = R.fetch_json(f"{API}/kamino-market/{market}/reserves/metrics")
        row = next((x for x in rows if x.get("reserve") == reserve), None)
        return round(float(row["supplyApy"]), 6) if row else None
    except Exception:
        return None

def positions(addrs, r=None):
    """addrs: {label: wallet}. Receipt-token balance and its USDC value now, per wallet. One RPC pass."""
    r = r or read_reserve()
    labels = list(addrs)
    keys = [R.ata(addrs[l], r["c_mint"]) for l in labels]
    vals = []
    for i in range(0, len(keys), 9):
        vals += R.rpc("getMultipleAccounts", [keys[i:i + 9], {"encoding": "base64", "commitment": "confirmed"}])["value"]
    out = {}
    for l, k, v in zip(labels, keys, vals):
        c = token_amount(v["data"]) if v else 0
        out[l] = {"receipt_account": k, "exists": bool(v), "ctoken": c / 1e6, "usdc_value": ctoken_to_usdc_raw(c, r) / 1e6}
    return out


# ------------------------------------------------------------------ simulate / send
def simulate_unsigned(owner, ixs, watch=()):
    """Dry run with NO key: unsigned transaction, signature check off, fresh blockhash from the node.
    Returns units, the last log lines and post-simulation raw token amounts for `watch` accounts."""
    from solders.hash import Hash
    from solders.message import Message
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    tx = Transaction.new_unsigned(Message.new_with_blockhash(ixs, Pubkey.from_string(owner), Hash.default()))
    opts = {"encoding": "base64", "sigVerify": False, "replaceRecentBlockhash": True, "commitment": "confirmed"}
    if watch:
        opts["accounts"] = {"encoding": "base64", "addresses": list(watch)}
    res = R.rpc("simulateTransaction", [base64.b64encode(bytes(tx)).decode(), opts])["value"]
    logs = res.get("logs") or []
    if res.get("err"):
        raise RuntimeError("simulate failed: " + json.dumps(res["err"]) + ("\n" + "\n".join(logs[-12:]) if logs else ""))
    after = [token_amount(a["data"]) if a else 0 for a in (res.get("accounts") or [])]
    return {"units": res.get("unitsConsumed"), "logs": logs, "after": after, "size": len(bytes(tx))}

def has_key(w):
    """True if this wallet's key file exists on this computer (the file is not opened here)."""
    return (R.BASE / w["key_file"]).exists()

def _run(name, ixs, dry, watch):
    owner = R.wallet(name)["address"]
    if dry:
        return None, simulate_unsigned(owner, ixs, watch)
    kp = R.load_keypair(name)
    tx = R.signed_tx(kp, ixs)
    del kp
    units = R.simulate(tx)
    return R.send(tx), {"units": units}

def deposit(name, usd, dry):
    """USDC -> Kamino USDC reserve, from and to the same wallet. Returns (signature or None, info)."""
    owner = R.wallet(name)["address"]
    raw = int(round(float(usd) * 1e6))
    if raw <= 0:
        raise RuntimeError("deposit amount must be positive")
    r = read_reserve()
    ixs = deposit_ixs(owner, raw, r)
    usdc_ata, c_ata = R.ata(owner, R.USDC), R.ata(owner, r["c_mint"])
    pre = R.rpc("getMultipleAccounts", [[usdc_ata, c_ata], {"encoding": "base64", "commitment": "confirmed"}])["value"]
    before = [token_amount(a["data"]) if a else 0 for a in pre]
    sig, info = _run(name, ixs, dry, (usdc_ata, c_ata))
    info.update({"venue": VENUE, "usdc": raw / 1e6, "expected_ctoken": usdc_to_ctoken_raw(raw, r) / 1e6, "c_mint": r["c_mint"],
                 "receipt_account": c_ata, "creates_receipt_account": not bool(pre[1]), "before": before})
    if dry and info.get("after"):
        info["usdc_change"] = (info["after"][0] - before[0]) / 1e6
        info["ctoken_change"] = (info["after"][1] - before[1]) / 1e6
    return sig, info

def withdraw(name, usd, dry):
    """Kamino USDC reserve -> USDC, same wallet. usd = an amount or 'all'. Returns (signature or None, info)."""
    owner = R.wallet(name)["address"]
    r = read_reserve()
    c_ata = R.ata(owner, r["c_mint"])
    v = R.rpc("getAccountInfo", [c_ata, {"encoding": "base64", "commitment": "confirmed"}])["value"]
    have = token_amount(v["data"]) if v else 0
    if have <= 0:
        raise RuntimeError(f"{name} has no Kamino USDC position to withdraw")
    if str(usd).lower() == "all":
        c_raw, close = have, True
    else:
        want = int(round(float(usd) * 1e6))
        if want <= 0:
            raise RuntimeError("withdraw amount must be positive")
        c_raw = usdc_to_ctoken_raw(want, r, up=True)
        if c_raw > have:
            raise RuntimeError(f"{name} position is worth ${ctoken_to_usdc_raw(have, r) / 1e6:.6f}; asked for ${want / 1e6:.6f}")
        close = c_raw == have
    usdc_ata = R.ata(owner, R.USDC)
    sig, info = _run(name, redeem_ixs(owner, c_raw, r, close), dry, (usdc_ata,))
    info.update({"venue": VENUE, "ctoken": c_raw / 1e6, "expected_usdc": ctoken_to_usdc_raw(c_raw, r) / 1e6, "c_mint": r["c_mint"],
                 "closes_receipt_account": close})
    return sig, info

def read_back(sig):
    for _ in range(10):
        try:
            t = R.rpc("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0, "commitment": "confirmed"}])
        except Exception:
            t = None
        if t and t.get("meta"):
            return t
        time.sleep(2)
    return None

@@@ neutral_panel.html 848891aa81b918c8
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="tcp-token" content="__TCP_TOKEN__">
<title>Trinity Neutral Reserve</title>
<style>
:root{--bg:#04050c;--p:#0a0e1d;--p2:#0f1530;--ln:#1c2547;--tx:#d9e3ff;--mu:#7b88b8;--cy:#2ef2ff;--mg:#ff3df2;--gd:#ffc94d;--gr:#3dff9a;--rd:#ff4d6d;--vi:#9b7bff}
*{box-sizing:border-box}html,body{margin:0;background:radial-gradient(1000px 500px at 15% -10%,#14123a 0,transparent 60%),radial-gradient(800px 450px at 110% 10%,#0b2a3a 0,transparent 55%),var(--bg);color:var(--tx);font:13px/1.45 "Segoe UI",system-ui,sans-serif;min-height:100%}
.wrap{max-width:1100px;margin:0 auto;padding:14px 18px 40px}
header{display:flex;align-items:center;gap:14px;flex-wrap:wrap;padding:8px 4px 14px;border-bottom:1px solid var(--ln)}
h1{margin:0;font-size:19px;letter-spacing:.3em;font-weight:700;background:linear-gradient(90deg,var(--cy),var(--vi),var(--mg));-webkit-background-clip:text;background-clip:text;color:transparent}
h1 small{display:block;color:var(--mu);letter-spacing:.2em;font-size:10px;-webkit-text-fill-color:var(--mu)}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin-left:auto}
.chip{padding:4px 10px;border-radius:999px;border:1px solid var(--ln);background:var(--p);font-weight:600;font-size:12px;white-space:nowrap}
.chip.ok{border-color:var(--gr);color:var(--gr)}.chip.warn{border-color:var(--gd);color:var(--gd)}.chip.bad{border-color:var(--rd);color:var(--rd)}.chip.cy{border-color:var(--cy);color:var(--cy)}
.grid{display:grid;gap:14px;margin-top:14px;grid-template-columns:1.1fr 1fr}
@media(max-width:900px){.grid{grid-template-columns:1fr}}
.card{background:linear-gradient(180deg,var(--p2),var(--p));border:1px solid var(--ln);border-radius:14px;padding:12px 14px}
.card h2{margin:0 0 8px;font-size:11px;letter-spacing:.25em;color:var(--mu);font-weight:700;text-transform:uppercase}
.kv{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;font-variant-numeric:tabular-nums}.kv span:nth-child(odd){color:var(--mu)}.kv span:nth-child(even){text-align:right}
.pos{color:var(--gr)}.neg{color:var(--rd)}.mu{color:var(--mu)}.small{font-size:11px;color:var(--mu)}.mono{font-family:Consolas,ui-monospace,monospace;font-size:11px}
.bar{height:14px;border-radius:7px;background:#121a36;border:1px solid var(--ln);overflow:hidden;margin:6px 0}
.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--cy),var(--vi))}
.thirds{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:8px 0}
.third{border:1px solid var(--ln);border-radius:10px;padding:8px;text-align:center;background:#0c1228}
.third b{display:block;font-size:17px;font-variant-numeric:tabular-nums}.third span{font-size:11px;color:var(--mu);letter-spacing:.08em}
.third.n{border-color:var(--cy);box-shadow:0 0 14px #2ef2ff33}.third.n b{color:var(--cy)}
.btn{padding:8px 14px;border-radius:9px;border:1px solid var(--ln);background:#121a36;color:var(--tx);font-weight:700;cursor:pointer}
.btn:hover{border-color:var(--cy)}.btn.go{border-color:var(--gr);color:var(--gr)}.btn:disabled{opacity:.35;cursor:not-allowed}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:8px}
.sw{display:flex;align-items:center;gap:10px;padding:7px 0;border-top:1px solid #151d3b;margin-top:10px}.sw .lab{flex:1}.sw .lab b{display:block}.sw .lab i{font-style:normal;color:var(--mu);font-size:11px}
.tg{width:54px;height:28px;border-radius:999px;border:1px solid var(--ln);background:#1a2140;position:relative;cursor:pointer;flex:none}
.tg::after{content:"";position:absolute;top:3px;left:3px;width:20px;height:20px;border-radius:50%;background:#56608c;transition:.2s}.tg.on{background:#0d3b3f;border-color:var(--cy)}.tg.on::after{left:29px;background:var(--cy)}
.prob{border:1px solid var(--rd);background:#2a0b14;color:#ffd0d8;border-radius:10px;padding:7px 10px;margin:6px 0}
.note{border:1px solid var(--gd);background:#2a220a;color:#ffe9b0;border-radius:10px;padding:7px 10px;margin:6px 0}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{padding:5px 6px;border-bottom:1px solid #151d3b;text-align:right;white-space:nowrap}th:first-child,td:first-child{text-align:left}th{color:var(--mu);font-weight:600;font-size:11px;letter-spacing:.08em}
pre{white-space:pre-wrap;margin:6px 0 0;color:#b9c6f5;font-size:11px}
#modal{position:fixed;inset:0;background:#000b;display:none;align-items:center;justify-content:center;z-index:9}
#modal .box{background:var(--p2);border:1px solid var(--cy);border-radius:14px;padding:18px;max-width:520px;width:92%}
#modal input{width:100%;padding:8px;border-radius:8px;border:1px solid var(--ln);background:#0a0e1d;color:var(--tx);font:700 15px Consolas,monospace;margin:8px 0}
#toast{position:fixed;bottom:14px;left:50%;transform:translateX(-50%);background:#12204a;border:1px solid var(--cy);border-radius:10px;padding:8px 14px;display:none;z-index:10}
</style>
</head>
<body>
<div class="wrap">
<header>
 <h1>NEUTRAL RESERVE<small>TRINITY ONION COIL - PART 3</small></h1>
 <div class="chips" id="chips"></div>
</header>
<div id="probs"></div>
<div class="grid">
 <div class="card">
  <h2>Split preview (verified profit waiting)</h2>
  <div id="prev"></div>
  <div class="row"><button class="btn go" id="store" disabled>Store profits</button><button class="btn" id="refresh">Re-verify on-chain</button><span class="small" id="stale"></span></div>
  <div class="sw"><div class="lab"><b>Auto-store</b><i>Moves the neutral third by itself every 5 minutes once it is at least the minimum. Needs live trading ON.</i></div><div class="tg" id="auto"></div></div>
 </div>
 <div class="card">
  <h2>Reserve gauge</h2>
  <div id="gauge"></div>
 </div>
</div>
<div class="grid" style="grid-template-columns:1fr">
 <div class="card"><h2>Stored so far</h2><div id="hist"></div><pre id="job"></pre></div>
</div>
<p class="small">Default reserve: the neutral third is deposited from your own trading wallet into Kamino Lend's USDC reserve (main market). The receipt token stays in that same wallet and earns the variable supply APY; no borrow, no obligation, no swap. Optional address mode sends USDC to a separate address you own instead. Lending carries smart-contract risk. Not financial advice.</p>
</div>
<div id="modal"><div class="box"><h2 style="margin:0 0 6px;color:var(--cy)" id="mt"></h2><div id="mb" class="small" style="font-size:13px;color:var(--tx)"></div><input id="mi" autocomplete="off" spellcheck="false"><div class="row"><button class="btn go" id="mok">Confirm</button><button class="btn" id="mno">Cancel</button></div></div></div>
<div id="toast"></div>
<script>
const TOKEN=document.querySelector('meta[name=tcp-token]').content;let S=null;
const $=id=>document.getElementById(id);
const esc=s=>String(s==null?"":s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const usd=x=>x==null?"-":"$"+(+x).toFixed(4);
function toast(t){const e=$("toast");e.textContent=t;e.style.display="block";clearTimeout(toast.t);toast.t=setTimeout(()=>e.style.display="none",5000)}
async function api(p,body){const r=await fetch(p,{method:body?"POST":"GET",headers:{"X-TCP-Token":TOKEN,"Content-Type":"application/json"},body:body?JSON.stringify(body):undefined});const j=await r.json();if(!r.ok)throw new Error(j.error||r.status);return j}
function ask(title,html,word){return new Promise(res=>{$("mt").textContent=title;$("mb").innerHTML=html;$("mi").value="";$("mi").placeholder="type "+word;$("modal").style.display="flex";$("mi").focus();
 const done=v=>{$("modal").style.display="none";$("mok").onclick=$("mno").onclick=null;res(v)};$("mok").onclick=()=>done($("mi").value.trim()===word);$("mno").onclick=()=>done(false)})}
function render(){
 const s=S,v=s.view,pv=v&&v.preview,ch=[];
 ch.push(`<span class="chip ${s.enabled?"ok":"warn"}">NEUTRAL ${s.enabled?"ON":"OFF"}</span>`,`<span class="chip ${s.live?"ok":"warn"}">${s.live?"LIVE":"DRY-RUN: simulate only"}</span>`,`<span class="chip ${s.auto_store?"cy":""}">AUTO-STORE ${s.auto_store?"ON":"OFF"}</span>`);
 if(s.mode==="yield")ch.push(`<span class="chip cy">RESERVE: KAMINO USDC YIELD</span>`);if(s.address)ch.push(`<span class="chip mono">reserve ${esc(s.address)}</span>`);if(s.demo)ch.push('<span class="chip bad">DEMO DATA</span>');
 $("chips").innerHTML=ch.join("");
 let pr="";(v&&v.problems||[]).forEach(p=>pr+=`<div class="prob">${esc(p)}</div>`);if(s.halt)pr+='<div class="prob">state/HALT.json exists: the runner stopped itself. Clear it in the Trinity Control Panel after you read it.</div>';
 (v&&v.notes||[]).forEach(p=>pr+=`<div class="note">${esc(p)}</div>`);if(!v)pr+='<div class="note">No preview yet. Press Re-verify on-chain.</div>';
 $("probs").innerHTML=pr;
 if(pv){const t=pv.thirds;let h=`<div class="kv"><span>Unstored verified profit</span><span class="pos">${usd(pv.unstored_basis)}</span><span>Closes waiting</span><span>${Object.values(pv.wallets).reduce((a,w)=>a+w.closes.length,0)}</span></div>
  <div class="thirds"><div class="third"><b>${usd(t.long)}</b><span>LONG REINVEST</span></div><div class="third"><b>${usd(t.short)}</b><span>SHORT FUND</span></div><div class="third n"><b>${usd(t.neutral)}</b><span>NEUTRAL RESERVE</span></div></div>
  <div class="small">Long and short thirds stay in your wallets as bookkeeping. Only the neutral third moves, as USDC.</div><table style="margin-top:6px"><tr><th>Wallet</th><th>Moves</th><th>Status</th></tr>`;
  for(const[w,d]of Object.entries(pv.wallets))h+=`<tr><td>${esc(w)}</td><td class="${d.go?"pos":"mu"}">${usd(d.move)}</td><td class="small" style="text-align:right;white-space:normal">${d.go?"ready":esc(d.reason)}</td></tr>`;
  h+="</table>";if(pv.skipped_unverified.length)h+=`<div class="note">${pv.skipped_unverified.length} close(s) not counted: the chain has not confirmed every transaction of that trade yet.</div>`;
  $("prev").innerHTML=h}else $("prev").innerHTML='<span class="mu">-</span>';
 const can=!!(pv&&pv.can_store)&&!(v.problems&&v.problems.length)&&!s.stale;$("store").disabled=!can;$("store").title=can?"":(s.stale?"The ledger changed: Re-verify first":(pv&&pv.why_not)||"Nothing to store");
 $("stale").textContent=s.stale?"Ledger changed since the last check: re-verify.":(v?"Checked "+v.ts:"");
 $("auto").className="tg"+(s.auto_store?" on":"");
 const y=v&&v.yield,g=v&&v.gauge;if(y){const apy=y.supply_apy==null?"-":(100*y.supply_apy).toFixed(2)+"%";let w="";for(const[k,p]of Object.entries(y.wallets||{}))if(p.exists)w+=`<span>${esc(k)} receipt</span><span>${p.ctoken.toFixed(6)} kUSDC = ${usd(p.usdc_value)}</span>`;
  $("gauge").innerHTML=`<div style="font-size:26px;font-weight:800;color:var(--cy)">${usd(y.value_now)}</div><div class="small">USDC earning in ${esc(y.venue)}, held by your own wallet</div><div class="bar"><i style="width:${Math.min(100,(g&&g.pct_of_funds)||0)}%"></i></div>
  <div class="kv"><span>Supply APY now</span><span class="pos">${apy}</span><span>Deposited (stores + tests - withdrawals)</span><span>${usd(y.deposited)}</span><span>Earned so far</span><span class="${y.earned>=0?"pos":"neg"}">${usd(y.earned)}</span><span>Tracks records</span><span class="${y.tracks_ledger?"pos":"neg"}">${y.tracks_ledger?"yes":"NO"}</span>${w}</div>
  <div class="small" style="margin-top:6px">APY is variable. Withdraw any time, back to the same wallet: <span class="mono">python neutral.py --withdraw all</span> (type WITHDRAW).${y.tracks_ledger?"":" The position does not match this tool's records: a deposit or withdrawal happened outside it. Shown, never auto-corrected."}</div>`}
 else if(g){const pct=Math.min(100,(g.pct_of_funds||0));$("gauge").innerHTML=`<div style="font-size:26px;font-weight:800;color:var(--cy)">${usd(g.onchain)}</div><div class="small">USDC in the reserve, on-chain</div><div class="bar"><i style="width:${pct}%"></i></div>
  <div class="kv"><span>Share of your USDC</span><span>${g.pct_of_funds==null?"-":g.pct_of_funds.toFixed(1)+"%"}</span><span>Ledger says stored</span><span>${usd(g.ledger_expected)}</span><span>Difference</span><span class="${g.tracks_ledger?"pos":"neg"}">${usd(g.gap)}</span><span>Tracks ledger</span><span class="${g.tracks_ledger?"pos":"neg"}">${g.tracks_ledger?"yes":"NO"}</span></div>
  <div class="small" style="margin-top:6px">${g.tracks_ledger?"The reserve matches what was stored.":"A deposit or withdrawal happened outside this tool (or you parked USDC in a lending vault: set neutral.parked_elsewhere_usd in config.json). It is shown, never auto-corrected."}</div>`}
 else $("gauge").innerHTML=`<div class="small">Stored so far (ledger): <b>${usd(s.state.stored_usdc)}</b><br>Reserve balance appears after Re-verify.</div>`;
 const st=s.state;let h=`<div class="kv"><span>Stored in the reserve</span><span class="pos">${usd(st.stored_usdc)}</span><span>Long reinvest (bookkeeping)</span><span>${usd(st.long_cash_earmark)}</span><span>Short fund (bookkeeping)</span><span>${usd(st.short_fund_earmark)}</span><span>Store events</span><span>${st.stores}</span></div>`;
 if(s.history.length){h+='<table style="margin-top:8px"><tr><th>When</th><th>Wallet</th><th>Neutral USDC</th><th>Transaction</th></tr>';s.history.forEach(e=>{const sig=(e.tx||[])[0]||"";const link=sig&&!sig.startsWith("DEMO")?`<a style="color:var(--cy)" target="_blank" rel="noopener" href="https://solscan.io/tx/${esc(sig)}">${esc(sig.slice(0,8))}..</a>`:esc(sig||"-");h+=`<tr><td>${esc(e.ts)}</td><td>${esc(e.wallet)}</td><td>${usd(e.neutral_moved)}</td><td>${link}</td></tr>`});h+="</table>"}
 $("hist").innerHTML=h;const j=s.job||{};$("job").textContent=j.state&&j.state!=="idle"?(j.state==="running"?"working: "+(j.label||"")+" ...":(j.out||"")+(j.err?"\n"+j.err:"")):"";
}
async function load(){try{S=await api("/api/neutral");render()}catch(e){$("probs").innerHTML='<div class="prob">'+esc(e.message)+"</div>"}}
$("refresh").onclick=async()=>{try{await api("/api/refresh",{});toast("Re-verifying closes on-chain...")}catch(e){toast(e.message)}load()};
$("store").onclick=async()=>{const pv=S.view.preview,yl=S.mode==="yield";let b=yl?"<p>Deposits the neutral third of verified profit, as USDC, into Kamino's USDC reserve. The receipt stays in the same wallet and earns yield:</p><ul>":"<p>Moves the neutral third of verified profit, as USDC, from your own trading wallet to your own reserve:</p><ul>";
 for(const[w,d]of Object.entries(pv.wallets))if(d.go)b+=`<li>${esc(w)}: <b>${usd(d.move)}</b> ${yl?"into Kamino USDC (stays in "+esc(w)+")":"to "+esc(S.address)}</li>`;
 b+=`</ul><p>${S.demo?"DEMO data: this writes a sample row and sends nothing on-chain.":(S.live?"It simulates first, then sends once. Network fee about $0.001.":"Live is OFF, so this only simulates and writes nothing.")}</p><p>Type <b>STORE</b> to confirm.</p>`;
 if(await ask("Store profits",b,"STORE")){try{await api("/api/store",{confirm:"STORE"});toast("Working...")}catch(e){toast(e.message)}load()}};
$("auto").onclick=async()=>{try{if(S.auto_store){await api("/api/auto",{value:false})}else if(await ask("Turn auto-store ON","<p>The neutral third will move by itself every 5 minutes whenever it is at least "+usd(S.min_move_usd)+" and live trading is ON. Nothing else changes.</p><p>Type <b>AUTO</b> to confirm.</p>","AUTO")){await api("/api/auto",{value:true,confirm:"AUTO"})}}catch(e){toast(e.message)}load()};
load();setInterval(load,4000);
</script>
</body>
</html>

@@@ neutral_auto.cmd e5c52b71280c01ef
@echo off
REM Task Scheduler wrapper for auto-store. Does nothing unless neutral.auto_store is true AND live trading is on in config.json.
cd /d "%~dp0"
if not exist logs mkdir logs
".venv\Scripts\python.exe" neutral.py --auto >> logs\neutral-auto.log 2>&1

@@@ neutral_auto.sh 5d68f62d76dffee6
#!/usr/bin/env bash
# cron wrapper for auto-store (*/5 * * * *). Does nothing unless neutral.auto_store is true AND live trading is on in config.json.
cd "$(dirname "$0")" || exit 1
mkdir -p logs
./.venv/bin/python neutral.py --auto >> logs/neutral-auto.log 2>&1

@@@ neutral_start.cmd f07fba7c4ec942e6
@echo off
REM Starts the Neutral panel (127.0.0.1:8766 only) and opens your browser. Add --demo for sample data.
cd /d "%~dp0"
set PY=python
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
start "Trinity Neutral Reserve" /min "%PY%" neutral.py --panel %*

@@@ neutral_start.sh 6e933a8e75e0342b
#!/usr/bin/env bash
# Starts the Neutral panel on http://127.0.0.1:8766 (local only). Add --demo for sample data.
cd "$(dirname "$0")" || exit 1
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" neutral.py --panel "$@"
'''


main()
