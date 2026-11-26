#!/usr/bin/env python3
"""
Trinity Control Panel installer (plain-text installer). Read it before you run it.

What it does: unpacks the files listed at the bottom (as readable text, no encoding tricks) into the
folder this file is in. Before writing anything it checks a checksum of every file, so a bad copy/paste
is caught instead of installed. It never overwrites an existing file (use --force to replace), never
writes outside its own folder, never touches your keys, and runs nothing and downloads nothing.
"""
import hashlib, sys
from pathlib import Path

NEXT = """Control panel files are in place. Next, in the same folder:  python setup_onion.py --panel   (Mac/Linux: python3 setup_onion.py --panel)"""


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
@@@ tcp/tcp_server.py f8070bb06ff0b1af
#!/usr/bin/env python3
"""
Trinity Control Panel (TCP): a local dashboard for onion_runner.py.

  python tcp/tcp_server.py            # http://127.0.0.1:8765, opens your browser
  python tcp/tcp_server.py --demo     # sample data only: no wallet, no runner needed

Safety: binds 127.0.0.1 only; Host/Origin checked on every request; every /api call needs a random
per-start token; serves one page plus a JSON API (never files from disk, never anything under keys/).
Switches only edit config.json (atomic write) or state/PAUSE.json, and each change is appended to
logs/tcp-switches.jsonl. The runner re-reads config.json on every run. Standard library only.
"""
import argparse, hashlib, json, math, os, secrets, subprocess, sys, threading, time, webbrowser
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

TCP_DIR = Path(__file__).resolve().parent
BASE = TCP_DIR.parent
SIZES = [0.12, 0.18, 0.27, 0.40, 0.61, 0.91, 1.37, 2.05]
DEMO, PORT, TOKEN = False, 8765, secrets.token_urlsafe(24)
RUN, RUN_LOCK, CFG_LOCK = {"state": "idle"}, threading.Lock(), threading.Lock()
STATUS = {"state": "idle"}


def paths():
    s, p, lg = BASE / "state", BASE / "packets", BASE / "logs"
    return {"state": s, "packets": p, "logs": lg, "config": BASE / "config.json", "halt": s / "HALT.json",
            "lock": s / "run.lock", "pause": s / "PAUSE.json", "swlog": lg / "tcp-switches.jsonl"}


# ------------------------------------------------------------------ files (never keys/)
def safe_path(p):
    p = Path(p).resolve()
    if {x.lower() for x in p.parts} & {"keys"} or p.suffix.lower() in (".key", ".pem") or "keypair" in p.name.lower():
        raise PermissionError("TCP never reads key material")
    if BASE not in p.parents and p != BASE:
        raise PermissionError("outside the runner folder")
    return p

def jload(p, default=None):
    try:
        return json.loads(safe_path(p).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default

def jlines(p, tail=None):
    try:
        lines = safe_path(p).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for x in (lines[-tail:] if tail else lines):
        try:
            out.append(json.loads(x))
        except ValueError:
            pass
    return out

def tail_text(p, n=4):
    try:
        return safe_path(p).read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except FileNotFoundError:
        return []

def atomic_write(p, obj):
    p = safe_path(p)
    tmp = p.with_suffix(p.suffix + ".tcp.tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    for _ in range(10):                      # Windows: the runner may hold the file for a moment
        try:
            os.replace(tmp, p); return
        except PermissionError:
            time.sleep(0.2)
    raise RuntimeError("could not replace the file (busy)")

def append_log(obj):
    P = paths(); P["logs"].mkdir(exist_ok=True)
    with open(safe_path(P["swlog"]), "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, separators=(",", ":")) + "\n")


# ------------------------------------------------------------------ config, time, switches
def prof(cfg):
    names = [w["name"] for w in cfg.get("longs", [])]
    return {"names": names, "sym": cfg.get("token", {}).get("symbol", "TOKEN"), "tz": cfg.get("timezone", "UTC"),
            "sizes": cfg.get("ladder", {}).get("sizes_usdc", SIZES),
            "short_wallet": (cfg.get("short") or {}).get("wallet", names[0] if names else "L1")}

def now_local(tz):
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(timezone.utc).astimezone(ZoneInfo(tz))
    except Exception:
        return datetime.now().astimezone()

def stamp(tz):
    return now_local(tz).strftime("%Y-%m-%d %I:%M:%S %p %Z")

def ts_utc(s, tz):
    """ISO (UTC) or the runner's local stamp '2026-11-25 09:30 AM EST' -> sortable UTC string."""
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        try:
            from zoneinfo import ZoneInfo
            d = datetime.strptime(str(s)[:19].strip(), "%Y-%m-%d %I:%M %p").replace(tzinfo=ZoneInfo(tz))
        except Exception:
            return ""
    return d.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if d.tzinfo else d.strftime("%Y-%m-%d %H:%M:%S")

def sw_get(cfg, key):
    if key == "live":
        return bool(cfg.get("live"))
    if key == "auto_open_starters":
        return bool(cfg.get("auto_open_starters", True))
    if key == "short_enabled":
        return bool((cfg.get("short") or {}).get("enabled"))
    w = next((w for w in cfg.get("longs", []) if w["name"] == key.split(":", 1)[1]), None)
    return bool(w.get("enabled", True)) if w else None

def sw_set(cfg, key, val):
    if key in ("live", "auto_open_starters"):
        cfg[key] = val
    elif key == "short_enabled":
        cfg.setdefault("short", {})["enabled"] = val
    else:
        next(w for w in cfg["longs"] if w["name"] == key.split(":", 1)[1])["enabled"] = val

def switch_keys(names):
    return ["live", "short_enabled", "auto_open_starters"] + [f"enabled:{n}" for n in names]


# ------------------------------------------------------------------ fills + P/L
def collect_fills(P, pf):
    fills = {}
    def add(sig, **kw):
        if isinstance(sig, str) and len(sig) >= 40:
            cur = fills.setdefault(sig, {"sig": sig})
            for k, v in kw.items():
                if v is not None and cur.get(k) is None:
                    cur[k] = v
    for n in pf["names"]:
        for o in (jload(P["state"] / f"book-{n}.json", {}) or {}).get("onions", []):
            for i, l in enumerate(o.get("layers", [])):
                add(l.get("sig"), who=n, side="buy", what="starter" if i == 0 else f"add L{i + 1}", usd=l.get("spent"),
                    px=l.get("fill_price"), at=l.get("filled_at"))
            t = o.get("take") or {}
            add(t.get("sig"), who=n, side="sell", what="sell to close", usd=t.get("usdc"), at=t.get("at"), net=t.get("net_profit_usdc"))
    sh = jload(P["state"] / "short.json", {}) or {}
    for l in sh.get("layers", []):
        add(l.get("sig"), who=pf["short_wallet"] + " short", side="sell", what="sell to open", usd=l.get("usdc"), px=l.get("fill_price"), at=l.get("at"))
    for e in jlines(P["state"] / "ledger.jsonl"):
        k = e.get("kind", "")
        if k == "forward_reserve":
            add(e.get("sig"), who=e.get("from"), side="xfer", what="forward to reserve", usd=e.get("usdc"), at=e.get("ts"))
        elif k == "long_sell_to_close":
            add(e.get("sig"), who=e.get("wallet"), side="sell", what="sell to close", usd=e.get("usdc_received"), at=e.get("ts"), net=e.get("net_profit_usdc"))
        elif k == "short_buy_to_close":
            add(e.get("sig"), who=pf["short_wallet"] + " short", side="buy", what="buy to close", at=e.get("ts"), net=e.get("net_profit_usdc"))
    out = sorted(fills.values(), key=lambda f: ts_utc(f.get("at"), pf["tz"]), reverse=True)[:25]
    for f in out:                                 # show ISO/UTC stamps in the runner's local time
        a = str(f.get("at") or "")
        if "T" in a[:11]:
            try:
                from zoneinfo import ZoneInfo
                f["at"] = datetime.fromisoformat(a).astimezone(ZoneInfo(pf["tz"])).strftime("%Y-%m-%d %I:%M %p %Z")
            except Exception:
                pass
    return out

def closed_by_wallet(P, names):
    by, tot, n = {x: 0.0 for x in names}, 0.0, 0
    by["short"] = 0.0
    for e in jlines(P["state"] / "ledger.jsonl"):
        k = e.get("kind")
        if k in ("long_sell_to_close", "short_buy_to_close") and e.get("net_profit_usdc") is not None:
            key = "short" if k == "short_buy_to_close" else e.get("wallet")
            by[key] = by.get(key, 0.0) + float(e["net_profit_usdc"]); tot += float(e["net_profit_usdc"]); n += 1
    return {k: round(v, 6) for k, v in by.items()}, round(tot, 6), n


# ------------------------------------------------------------------ state assembly
def wrapper_flag():
    for fn in ("run_onion.cmd", "run_onion.sh"):
        try:
            t = (BASE / fn).read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            continue
        lines = [x for x in t.splitlines() if "onion_runner.py" in x and not x.strip().lower().startswith(("rem", "#"))]
        if lines:
            return "--live" if "--live" in lines[-1] else ("--dry-run" if "--dry-run" in lines[-1] else "(config)")

def build_state():
    P = paths()
    cfg = jload(P["config"], {}) or {}
    pf = prof(cfg)
    tz = pf["tz"]
    latest = jload(P["packets"] / "latest.json", {}) or {}
    rows = jlines(P["packets"] / f"{now_local(tz):%Y-%m-%d}.jsonl", tail=400)
    if not rows:                                   # just after midnight, or demo data: use the newest day file
        days = sorted(P["packets"].glob("????-??-??.jsonl"))
        rows = jlines(days[-1], tail=400) if days else []
    price, bal, longs = latest.get("price"), latest.get("balances") or {}, latest.get("longs") or {}
    closed_by, closed_tot, n_closes = closed_by_wallet(P, pf["names"])
    falcons, open_tot = [], 0.0
    for n in pf["names"]:
        v = dict(longs.get(n) or {"flat": True})
        v["name"] = n
        v["open_pl"] = round(v["held"] * price - v["committed"], 6) if (not v.get("flat") and price and v.get("held") is not None) else 0.0
        open_tot += v["open_pl"]
        v["closed_pl"] = closed_by.get(n, 0.0)
        v["enabled"] = sw_get(cfg, f"enabled:{n}")
        v["bal"] = bal.get(n) or {}
        falcons.append(v)
    s = dict(latest.get("short") or {"flat": True})
    s["open_pl"] = round(s["usdc_received"] - s["sold"] * price, 6) if (not s.get("flat") and price and s.get("sold")) else 0.0
    s["closed_pl"], s["wallet"] = closed_by.get("short", 0.0), pf["short_wallet"]
    open_tot += s["open_pl"]
    age = None
    try:
        age = int(time.time() - datetime.fromisoformat(latest["ts_utc"]).timestamp())
    except (KeyError, ValueError):
        pass
    changed = cfg.get("tcp_changed_at") or {}
    switches = {k: {"value": sw_get(cfg, k), "changed_at": changed.get(k)} for k in switch_keys(pf["names"])}
    pause = (jload(P["pause"], {"at": "?"}) or {"at": "?"}) if P["pause"].exists() else None
    lock_age = int(time.time() - P["lock"].stat().st_mtime) if P["lock"].exists() else None
    err_today = [e for r in rows for e in r.get("errors", [])]
    return {
        "demo": DEMO, "sym": pf["sym"], "sizes": pf["sizes"], "server_time": stamp(tz),
        "price": price, "price_source": latest.get("price_source"), "sol_usd": latest.get("sol_usd"),
        "falcons": falcons, "short": s,
        "reserve": {"usd": latest.get("reserve_usd"), "balances": bal.get("reserve")},
        "pl": {"closed_total": closed_tot, "closes": n_closes, "open_total": round(open_tot, 6), "total": round(closed_tot + open_tot, 6)},
        "pending": latest.get("pending"), "fills": collect_fills(P, pf),
        "spark": [[r.get("ts"), r.get("px")] for r in rows if r.get("px")][-288:],
        "status": {"last_run": latest.get("ts_local"), "age_s": age, "mode": latest.get("mode"), "live_cfg": bool(cfg.get("live")),
                   "wrapper": wrapper_flag(), "halt": (jload(P["halt"], {"error": "HALT.json present"}) if P["halt"].exists() else None),
                   "pause": pause, "lock_age_s": lock_age, "errors": latest.get("errors") or [], "notes": latest.get("notes") or [],
                   "sims": latest.get("sims") or [], "errors_today": len(err_today), "last_error_today": err_today[-1] if err_today else None,
                   "runs_today": len(rows), "scheduler_tail": tail_text(P["logs"] / "scheduler.log"), "elapsed_s": latest.get("elapsed_s")},
        "switches": switches, "run_now": dict(RUN), "status_post": {**STATUS, **status_files()}, "switch_log": jlines(P["swlog"], tail=12)[::-1],
    }


# ------------------------------------------------------------------ actions
def do_switch(body):
    P = paths()
    key, val = body.get("key"), body.get("value")
    if not isinstance(val, bool):
        return 400, {"error": "value must be true/false"}
    with CFG_LOCK:
        cfg = jload(P["config"])
        if cfg is None:
            return 400, {"error": "config.json not found"}
        if key not in switch_keys(prof(cfg)["names"]):
            return 400, {"error": f"unknown switch {key}"}
        if key == "live" and val and body.get("confirm") != "LIVE":
            return 400, {"error": "turning live on needs confirm=LIVE"}
        old, ts = sw_get(cfg, key), stamp(prof(cfg)["tz"])
        sw_set(cfg, key, val)
        cfg.setdefault("tcp_changed_at", {})[key] = ts
        atomic_write(P["config"], cfg)
        append_log({"ts": ts, "switch": key, "from": old, "to": val, "by": "TCP"})
    return 200, {"ok": True, "key": key, "value": val, "changed_at": ts}

def do_pause(body):
    P = paths()
    on, was = body.get("on"), paths()["pause"].exists()
    ts = stamp(prof(jload(P["config"], {}) or {})["tz"])
    if on is True:
        P["state"].mkdir(exist_ok=True)
        atomic_write(P["pause"], {"at": ts, "by": "TCP", "note": "The runner skips every swap and forward while this file exists"})
    elif on is False:
        if body.get("confirm") != "RESUME":
            return 400, {"error": "resume needs confirm=RESUME"}
        if was:
            safe_path(P["pause"]).unlink()
    else:
        return 400, {"error": "on must be true/false"}
    append_log({"ts": ts, "switch": "pause_all", "from": was, "to": on, "by": "TCP"})
    return 200, {"ok": True, "paused": on}

def do_clear_halt(body):
    P = paths()
    if body.get("confirm") != "CLEAR":
        return 400, {"error": "clear HALT needs confirm=CLEAR"}
    if not P["halt"].exists():
        return 200, {"ok": True, "note": "no HALT present"}
    dest = P["state"] / f"HALT-cleared-{datetime.now():%Y%m%d-%H%M%S}.json"
    h = jload(P["halt"], {})
    os.replace(safe_path(P["halt"]), safe_path(dest))          # kept as a record, not deleted
    append_log({"ts": stamp(prof(jload(P["config"], {}) or {})["tz"]), "switch": "clear_halt", "halt": h, "archived_as": dest.name, "by": "TCP"})
    return 200, {"ok": True, "archived_as": dest.name}

def runner_python():
    for c in (BASE / ".venv" / "Scripts" / "python.exe", BASE / ".venv" / "bin" / "python"):
        if c.exists():
            return str(c)
    return sys.executable

def do_run(body):
    P = paths()
    if DEMO:
        return 400, {"error": "demo mode: Run now is disabled (sample data only)"}
    if body.get("mode") not in ("configured", "dry-run"):
        return 400, {"error": "mode must be configured or dry-run"}
    cfg = jload(P["config"], {}) or {}
    flag = "--dry-run" if body["mode"] == "dry-run" or not cfg.get("live") else "--live"
    if P["lock"].exists() and time.time() - P["lock"].stat().st_mtime < 600:
        return 409, {"error": "a runner cycle is already in progress (state/run.lock)"}
    with RUN_LOCK:
        if RUN.get("state") == "running":
            return 409, {"error": "Run now already running"}
        tz = prof(cfg)["tz"]
        RUN.clear(); RUN.update({"state": "running", "started": stamp(tz), "flag": flag})
    append_log({"ts": stamp(tz), "action": "run_now", "flag": flag, "by": "TCP"})
    threading.Thread(target=_run_bg, args=(flag, tz), daemon=True).start()
    return 200, {"ok": True, "flag": flag}

def do_status_post(body):
    """Share status: runs onion_runner.py --status-post (read-only chain checks, no keys) and shows the card. Posts nothing."""
    P = paths()
    if DEMO:
        return 400, {"error": "demo mode: Share status needs a real wallet address and real fills (try the command line on your own folder)"}
    with RUN_LOCK:
        if STATUS.get("state") == "running":
            return 409, {"error": "already verifying"}
        STATUS.clear(); STATUS.update({"state": "running", "started": stamp(prof(jload(P["config"], {}) or {})["tz"])})
    threading.Thread(target=_status_bg, daemon=True).start()
    return 200, {"ok": True}

def _status_bg():
    try:
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        p = subprocess.run([runner_python(), "onion_runner.py", "--status-post"], cwd=str(BASE), capture_output=True, text=True, timeout=600, env=env, **kw)
        STATUS.update({"state": "done" if p.returncode == 0 else "error", "rc": p.returncode, "out": p.stdout[-1500:], "err": p.stderr[-400:]})
    except Exception as e:
        STATUS.update({"state": "error", "err": f"{type(e).__name__}: {e}"[:400]})

def status_files():
    d = paths()["packets"] / "status"
    post = (d / "post.txt").read_text(encoding="utf-8") if (d / "post.txt").exists() else ""
    rep = jload(d / "latest.json", {}) or {}
    return {"post": post, "has_png": (d / "latest.png").exists(), "verified_trades": rep.get("verified_trades"),
            "closed_pl_verified": rep.get("closed_pl_verified"), "flags": len(rep.get("flags") or []), "generated": rep.get("ts")}

def _run_bg(flag, tz):
    P = paths()
    try:
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        p = subprocess.run([runner_python(), "onion_runner.py", flag], cwd=str(BASE), capture_output=True, text=True, timeout=240, env=env, **kw)
        out, err = (p.stdout.strip().splitlines() or [""])[-1][:1500], p.stderr.strip()[-800:]
        P["logs"].mkdir(exist_ok=True)
        with open(P["logs"] / "tcp-run.log", "a", encoding="utf-8") as f:
            f.write(f"{stamp(tz)} {flag} rc={p.returncode}\n{p.stdout[-4000:]}\n{err}\n")
        RUN.update({"state": "done", "finished": stamp(tz), "rc": p.returncode, "out": out, "err": err[-300:]})
    except Exception as e:
        RUN.update({"state": "error", "finished": stamp(tz), "err": f"{type(e).__name__}: {e}"[:400]})


# ------------------------------------------------------------------ demo data (generated, no wallets)
def make_demo(d):
    """Writes sample files into tcp/demo/ so the panel can be previewed. Fake signatures, no real wallets."""
    sig = lambda n: hashlib.sha256(n.encode()).hexdigest()
    (d / "state").mkdir(parents=True, exist_ok=True); (d / "packets").mkdir(exist_ok=True)
    cfg = {"live": False, "timezone": "America/New_York", "token": {"symbol": "JUP"}, "auto_open_starters": True,
           "longs": [{"name": n, "enabled": True} for n in ("L1", "L2", "L3")], "short": {"enabled": True, "wallet": "L1"}}
    atomic_write(d / "config.json", cfg)
    lay = lambda n, spent, tok, px, at, s: {"n": n, "spent": spent, "status": "open", "token": tok, "fill_price": px, "sig": sig(s), "filled_at": at}
    atomic_write(d / "state" / "book-L1.json", {"take_line": 0.233562, "onions": [
        {"id": 1, "status": "taken", "layers": [lay(1, 0.12, 0.5155, 0.2328, "2026-11-24 09:05 AM EST", "a")],
         "take": {"usdc": 0.1232, "at": "2026-11-24 01:40 PM EST", "net_profit_usdc": 0.0021, "sig": sig("b")}},
        {"id": 2, "status": "open", "layers": [lay(1, 0.12, 0.5128, 0.234, "2026-11-24 02:10 PM EST", "c"), lay(2, 0.18, 0.7937, 0.2268, "2026-11-25 04:15 AM EST", "d")]}]})
    atomic_write(d / "state" / "book-L2.json", {"take_line": 0.23342, "onions": [{"id": 1, "status": "open", "layers": [lay(1, 0.12, 0.5236, 0.2292, "2026-11-25 05:20 AM EST", "e")]}]})
    atomic_write(d / "state" / "book-L3.json", {"onions": []})
    sl = lambda n, usdc, tok, px, at, s: {"n": n, "usdc": usdc, "token": tok, "fill_price": px, "status": "open", "sig": sig(s), "at": at}
    atomic_write(d / "state" / "short.json", {"status": "open", "layers": [sl(1, 0.12, 0.51173, 0.2345, "2026-11-23 07:30 PM EST", "f"), sl(2, 0.18, 0.75314, 0.239, "2026-11-23 11:05 PM EST", "g")]})
    with open(d / "state" / "ledger.jsonl", "w") as f:
        for e in ({"ts": "2026-11-24T18:40:00+00:00", "kind": "long_sell_to_close", "wallet": "L1", "net_profit_usdc": 0.0021, "usdc_received": 0.1232, "sig": sig("b")},
                  {"ts": "2026-11-22T15:00:00+00:00", "kind": "short_buy_to_close", "wallet": "L1", "net_profit_usdc": 0.0046, "sig": sig("h")},
                  {"ts": "2026-11-21T12:00:00+00:00", "kind": "long_sell_to_close", "wallet": "L2", "net_profit_usdc": 0.0031, "usdc_received": 0.12, "sig": sig("i")}):
            f.write(json.dumps(e) + "\n")
    with open(d / "packets" / "2026-11-25.jsonl", "w") as f:
        for i in range(115):
            f.write(json.dumps({"ts": f"2026-11-25 {i // 12 % 12 or 12:02d}:{i % 12 * 5:02d} AM EST", "px": round(0.2285 + 0.0045 * i / 115 + 0.0012 * math.sin(i / 7), 6)}) + "\n")
    V = lambda w, o, lay_, c, h, avg, tk, na, ns, lf: {"wallet": w, "flat": False, "onion": o, "layers": lay_, "committed": c, "held": h, "avg": avg, "take": tk, "next_add": na, "next_size": ns, "last_fill": lf}
    atomic_write(d / "packets" / "latest.json", {
        "ts_local": "2026-11-25 09:30 AM EST", "ts_utc": "2026-11-25T14:30:00+00:00", "mode": "dry-run", "price": 0.2331, "price_source": "demo", "sol_usd": 67.0,
        "balances": {"L1": {"sol": 0.021, "usdc": 4.7, "token": 2.57}, "L2": {"sol": 0.019, "usdc": 4.88, "token": 0.52}, "L3": {"sol": 0.02, "usdc": 5.0, "token": 0},
                     "reserve": {"sol": 0.01, "usdc": 0.412, "token": 0}},
        "pending": {"to_reserve_total": 0.0014, "batch_at": 0.25}, "reserve_usd": 0.412, "errors": [], "notes": [], "sims": [], "elapsed_s": 0.6,
        "longs": {"L1": V("L1", 2, 2, 0.3, 1.3065, 0.229621, 0.233562, 0.219996, 0.27, 0.2268), "L2": V("L2", 1, 1, 0.12, 0.5236, 0.229183, 0.23342, 0.220032, 0.18, 0.2292),
                  "L3": {"wallet": "L3", "flat": True, "starter_trigger": 0.226891}},
        "short": {"flat": False, "layers": 2, "sold": 1.26487, "usdc_received": 0.3, "avg": 0.237179, "buy_to_close": 0.2322, "sell_to_open_next": 0.24617, "next_size": 0.27, "share": 0.0201}})


# ------------------------------------------------------------------ http
class H(BaseHTTPRequestHandler):
    server_version = "TCP/1"

    def log_message(self, *a):
        pass

    def _host_ok(self):
        host, o = (self.headers.get("Host") or "").lower(), self.headers.get("Origin")
        return host in (f"127.0.0.1:{PORT}", f"localhost:{PORT}") and (not o or o.lower() in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"))

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode("utf-8")
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")):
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
            html = (TCP_DIR / "index.html").read_text(encoding="utf-8").replace("__TCP_TOKEN__", TOKEN)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/api/state":
            try:
                return self._send(200, build_state())
            except Exception as e:
                return self._send(500, {"error": f"{type(e).__name__}: {e}"[:300]})
        if path == "/api/status-image":
            f = safe_path(paths()["packets"] / "status" / "latest.png")
            if not f.exists():
                return self._send(404, {"error": "no card yet"})
            return self._send(200, f.read_bytes(), "image/png")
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
        fn = {"/api/switch": do_switch, "/api/pause": do_pause, "/api/clear-halt": do_clear_halt, "/api/run": do_run, "/api/status-post": do_status_post}.get(path)
        if not fn:
            return self._send(404, {"error": "not found"})
        try:
            code, out = fn(body)
        except Exception as e:
            code, out = 500, {"error": f"{type(e).__name__}: {e}"[:300]}
        return self._send(code, out)


def main():
    global PORT, DEMO, BASE
    ap = argparse.ArgumentParser(description="Trinity Control Panel (local only)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("TCP_PORT", 8765)))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--demo", action="store_true", help="show generated sample data (no wallet, no runner)")
    a = ap.parse_args()
    PORT = a.port
    if a.demo:
        DEMO, BASE = True, TCP_DIR / "demo"
        make_demo(BASE)
    url = f"http://127.0.0.1:{PORT}/"
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError:
        print(f"TCP already running (port {PORT} busy). Opening {url}")
        if not a.no_browser:
            webbrowser.open(url)
        return
    print(f"Trinity Control Panel on {url}  (local only; close this window to stop){'  [DEMO DATA]' if DEMO else ''}")
    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    main()

@@@ tcp/index.html 17377e782b9c0a56
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="tcp-token" content="__TCP_TOKEN__">
<title>Trinity Control Panel</title>
<style>
:root{--bg:#04050c;--p:#0a0e1d;--p2:#0f1530;--ln:#1c2547;--tx:#d9e3ff;--mu:#7b88b8;--cy:#2ef2ff;--mg:#ff3df2;--gd:#ffc94d;--gr:#3dff9a;--rd:#ff4d6d;--vi:#9b7bff}
*{box-sizing:border-box}html,body{margin:0;background:radial-gradient(1200px 600px at 20% -10%,#14123a 0,transparent 60%),radial-gradient(900px 500px at 110% 10%,#0b2a3a 0,transparent 55%),var(--bg);color:var(--tx);font:13px/1.4 "Segoe UI",system-ui,-apple-system,Roboto,sans-serif}
a{color:var(--cy)}
.wrap{max-width:1500px;margin:0 auto;padding:14px 18px 40px}
header{display:flex;align-items:center;gap:14px;flex-wrap:wrap;padding:8px 4px 14px;border-bottom:1px solid var(--ln)}
.brand{display:flex;align-items:center;gap:10px}
.brand h1{margin:0;font-size:20px;letter-spacing:.32em;font-weight:700;background:linear-gradient(90deg,var(--cy),var(--vi),var(--mg));-webkit-background-clip:text;background-clip:text;color:transparent}
.brand small{display:block;color:var(--mu);letter-spacing:.2em;font-size:10px}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin-left:auto}
.chip{padding:4px 10px;border-radius:999px;border:1px solid var(--ln);background:var(--p);font-weight:600;font-size:12px;white-space:nowrap}
.chip.live{border-color:var(--gr);color:var(--gr);box-shadow:0 0 12px #3dff9a55}
.chip.dry{border-color:var(--gd);color:var(--gd)}
.chip.bad{border-color:var(--rd);color:var(--rd);box-shadow:0 0 12px #ff4d6d66;animation:pulse 1.2s infinite}
.chip.warn{border-color:var(--gd);color:var(--gd)}
.chip.px{border-color:var(--cy);color:var(--cy);font-size:14px}
@keyframes pulse{50%{opacity:.55}}
.grid{display:grid;gap:14px;margin-top:14px}
.g-coils{grid-template-columns:repeat(4,minmax(220px,1fr))}
.g-mid{grid-template-columns:minmax(330px,1.05fr) minmax(330px,1fr) minmax(340px,1fr)}
.g-bot{grid-template-columns:1.4fr 1fr}
@media(max-width:1100px){.g-coils{grid-template-columns:repeat(2,1fr)}.g-mid,.g-bot{grid-template-columns:1fr}}
.card{background:linear-gradient(180deg,var(--p2),var(--p));border:1px solid var(--ln);border-radius:14px;padding:12px 14px;position:relative;overflow:hidden}
.card h2{margin:0 0 8px;font-size:11px;letter-spacing:.25em;color:var(--mu);font-weight:700;text-transform:uppercase;display:flex;align-items:center;gap:8px}
.card h2 .tag{margin-left:auto;letter-spacing:.05em}
.coil{cursor:pointer}
.coil.off{filter:grayscale(.9) brightness(.6)}
.coil .nm{font-size:18px;font-weight:800;letter-spacing:.12em}
.coil svg{display:block;width:100%;height:auto}
.kv{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;font-variant-numeric:tabular-nums}
.kv span:nth-child(odd){color:var(--mu)}
.kv span:nth-child(even){text-align:right}
.pos{color:var(--gr)}.neg{color:var(--rd)}.mu{color:var(--mu)}
.flash{animation:flash 1.4s ease-out}
@keyframes flash{0%{box-shadow:inset 0 0 0 2px #fff,0 0 60px #fff;background:#2a3a7a}100%{box-shadow:none}}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{padding:5px 6px;border-bottom:1px solid #151d3b;text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}
th{color:var(--mu);font-weight:600;font-size:11px;letter-spacing:.08em}
tr.tot td{font-weight:800;border-top:1px solid var(--ln)}
.sw{display:flex;align-items:center;gap:10px;padding:7px 0;border-bottom:1px solid #151d3b}
.sw .lab{flex:1}.sw .lab b{display:block}.sw .lab i{font-style:normal;color:var(--mu);font-size:11px}
.tg{width:54px;height:28px;border-radius:999px;border:1px solid var(--ln);background:#1a2140;position:relative;cursor:pointer;transition:.2s;flex:none}
.tg::after{content:"";position:absolute;top:3px;left:3px;width:20px;height:20px;border-radius:50%;background:#56608c;transition:.2s}
.tg.on{background:#0d3b3f;border-color:var(--cy);box-shadow:0 0 12px #2ef2ff55}.tg.on::after{left:29px;background:var(--cy)}
.tg.live.on{background:#0f3d24;border-color:var(--gr);box-shadow:0 0 14px #3dff9a77}.tg.live.on::after{background:var(--gr)}
.tg.pause.on{background:#3d2a0a;border-color:var(--gd);box-shadow:0 0 14px #ffc94d77}.tg.pause.on::after{background:var(--gd)}
.btn{padding:7px 12px;border-radius:9px;border:1px solid var(--ln);background:#121a36;color:var(--tx);font-weight:700;cursor:pointer}
.btn:hover{border-color:var(--cy)}.btn.red{border-color:var(--rd);color:var(--rd)}.btn.go{border-color:var(--gr);color:var(--gr)}
.btn:disabled{opacity:.35;cursor:not-allowed}
.halt{border:1px solid var(--rd);background:#2a0b14;color:#ffd0d8;border-radius:10px;padding:8px 10px;margin:6px 0}
.small{font-size:11px;color:var(--mu)}
.mono{font-family:Consolas,ui-monospace,monospace;font-size:11px}
.log{max-height:130px;overflow:auto}
.ladrow{display:flex;align-items:center;gap:8px;margin:7px 0}
.ladrow .who{width:52px;font-weight:800}
.lad{flex:1;display:flex;gap:3px;height:22px}
.seg{border-radius:4px;background:#141b38;border:1px solid #222c55;position:relative}
.seg.f{border-color:transparent}
.seg.nx{border:1px dashed var(--mu)}
.sizes{display:flex;gap:3px;margin-left:60px;font-size:10px;color:var(--mu)}
.modal{position:fixed;inset:0;background:#000a;display:none;align-items:center;justify-content:center;z-index:9}
.modal.show{display:flex}
.mbox{background:var(--p2);border:1px solid var(--cy);border-radius:14px;padding:18px;max-width:440px;width:92%;box-shadow:0 0 40px #2ef2ff33}
.mbox h3{margin:0 0 8px}.mbox input{width:100%;padding:8px;border-radius:8px;border:1px solid var(--ln);background:#060914;color:var(--tx);font-weight:700;letter-spacing:.2em;margin:8px 0}
.mbox .row{display:flex;gap:8px;justify-content:flex-end;margin-top:10px}
#toast{position:fixed;bottom:16px;right:16px;background:var(--p2);border:1px solid var(--cy);padding:10px 14px;border-radius:10px;display:none;z-index:10;max-width:420px}
.legend{display:flex;gap:12px;flex-wrap:wrap;font-size:11px;color:var(--mu);margin-top:4px}
.legend b{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:4px}
</style>
</head>
<body>
<div class="wrap">
<header>
  <div class="brand">
    <svg width="38" height="38" viewBox="0 0 40 40"><defs><linearGradient id="lg" x1="0" x2="1"><stop offset="0" stop-color="#2ef2ff"/><stop offset=".5" stop-color="#9b7bff"/><stop offset="1" stop-color="#ff3df2"/></linearGradient></defs><path d="M20 3 L37 34 H3 Z" fill="none" stroke="url(#lg)" stroke-width="2.5"/><path d="M20 13 L29 29 H11 Z" fill="none" stroke="url(#lg)" stroke-width="1.5" opacity=".7"/><circle cx="20" cy="24" r="2.6" fill="#2ef2ff"/></svg>
    <div><h1>TRINITY CONTROL PANEL</h1><small id="sub">ONION RUNNER | LOCAL COMMAND CENTER | 127.0.0.1</small></div>
  </div>
  <div class="chips" id="chips"></div>
</header>

<div class="grid g-coils" id="coils"></div>

<div class="grid g-mid">
  <div class="card"><h2>Price gauge <span class="tag small" id="pxsrc"></span></h2><svg id="gauge" viewBox="0 0 380 360"></svg>
    <div class="legend"><span><b style="background:#fff"></b>price</span><span><b style="background:var(--gr)"></b>take</span><span><b style="background:var(--vi)"></b>avg</span><span><b style="background:var(--gd)"></b>next add</span><span><b style="background:var(--rd)"></b>short</span></div>
    <svg id="spark" viewBox="0 0 380 70" style="margin-top:8px"></svg><div class="small" id="sparklab"></div></div>
  <div class="card"><h2>P/L &amp; reserve</h2><table id="pl"></table><div id="reserve" style="margin-top:10px"></div>
    <h2 style="margin-top:14px">Ladder <span class="tag small">0.12 -> 2.05 USDC</span></h2><div id="ladder"></div></div>
  <div class="card"><h2>Switches <span class="tag small">writes config.json | runner reads every run</span></h2><div id="switches"></div>
    <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap"><button class="btn red" id="clearHalt">Clear HALT</button><button class="btn go" id="runNow">Run now</button><button class="btn" id="runDry">Dry-run now</button><button class="btn" id="shareBtn">Share status</button></div>
    <div class="small" id="runstat" style="margin-top:6px"></div></div>
</div>

<div class="grid g-bot">
  <div class="card"><h2>Recent fills <span class="tag small">Solscan links</span></h2><div style="max-height:330px;overflow:auto"><table id="fills"></table></div></div>
  <div class="card"><h2>Run status</h2><div id="status"></div><h2 style="margin-top:12px">Switch log</h2><div class="log mono" id="swlog"></div></div>
</div>
<div class="small" style="margin-top:12px;text-align:center">Trinity Control Panel | local only | never reads key files | data from packets/latest.json, today's jsonl and state/ | refresh 6 s</div>
</div>

<div class="modal" id="modal"><div class="mbox"><h3 id="mt"></h3><div id="mb"></div><input id="mi" autocomplete="off"><div class="row"><button class="btn" id="mc">Cancel</button><button class="btn go" id="mo">Confirm</button></div></div></div>
<div class="modal" id="smodal"><div class="mbox" style="max-width:720px"><h3>Share status (Trinity Onion Coil)</h3>
<div class="small" id="sinfo">Re-reads each closed trade from the chain, then draws a card and writes post text. Nothing is posted for you.</div>
<img id="simg" alt="status card" style="display:none;width:100%;border-radius:10px;margin:8px 0;border:1px solid var(--ln)">
<textarea id="stxt" readonly rows="5" style="display:none;width:100%;background:#060914;color:var(--tx);border:1px solid var(--ln);border-radius:8px;padding:8px;font:12px Consolas,monospace"></textarea>
<div class="row"><button class="btn" id="sclose">Close</button><button class="btn" id="sregen">Verify again</button><button class="btn go" id="scopy">Copy post text</button></div>
<div class="small" style="margin-top:6px">To post: copy the text, then save the picture from packets\status\latest.png and attach it to your post yourself.</div></div></div>
<div id="toast"></div>

<script>
"use strict";
const TOKEN=document.querySelector('meta[name=tcp-token]').content;
const COL={L1:"#2ef2ff",L2:"#9b7bff",L3:"#ff3df2",L4:"#3dff9a",L5:"#ffc94d"};
const PAL=["#2ef2ff","#9b7bff","#ff3df2","#3dff9a","#ffc94d","#4da3ff"];
const SHORTC="#ff4d6d";
let S=null,prev=null,sparkTimers={};
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const f6=x=>x==null?"-":(+x).toFixed(6);
const f4=x=>x==null?"-":(+x).toFixed(4);
const usd=x=>x==null?"-":((x<0?"-$":"$")+Math.abs(+x).toFixed(4));
const pc=(a,b)=>{if(a==null||b==null)return"";const v=(a/b-1)*100;return(v>0?"+":"")+v.toFixed(2)+"%"};
const cls=x=>x>0?"pos":(x<0?"neg":"mu");
const colOf=(n,i)=>COL[n]||PAL[i%PAL.length];

async function api(path,body){
  const o={headers:{"X-TCP-Token":TOKEN}};
  if(body!==undefined){o.method="POST";o.headers["Content-Type"]="application/json";o.body=JSON.stringify(body)}
  const r=await fetch(path,o);const j=await r.json().catch(()=>({error:"bad response"}));
  if(!r.ok) throw new Error(j.error||("HTTP "+r.status));return j}
function toast(t,bad){const e=$("toast");e.textContent=t;e.style.borderColor=bad?"var(--rd)":"var(--cy)";e.style.display="block";clearTimeout(e._t);e._t=setTimeout(()=>e.style.display="none",4200)}
function ask(title,html,needText,okLabel){return new Promise(res=>{
  $("mt").textContent=title;$("mb").innerHTML=html;const i=$("mi");i.value="";i.style.display=needText?"block":"none";i.placeholder=needText?("type "+needText):"";
  $("mo").textContent=okLabel||"Confirm";$("modal").classList.add("show");if(needText)setTimeout(()=>i.focus(),50);
  const done=v=>{$("modal").classList.remove("show");$("mo").onclick=$("mc").onclick=null;res(v)};
  $("mc").onclick=()=>done(false);$("mo").onclick=()=>{if(needText&&i.value.trim().toUpperCase()!==needText){i.style.borderColor="var(--rd)";return}done(true)}})}

/* ---------------- coil drawing ---------------- */
function coilSVG(id,color,n,charge,short){
  const W=220,H=280,cx=110,base=250,step=19,rx=42;let g="";
  g+=`<defs><radialGradient id="tor${id}" cx="50%" cy="40%" r="60%"><stop offset="0" stop-color="#fff" stop-opacity="${.25+charge*.6}"/><stop offset=".5" stop-color="${color}" stop-opacity="${.25+charge*.6}"/><stop offset="1" stop-color="${color}" stop-opacity=".05"/></radialGradient>
  <filter id="gl${id}" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="${2+charge*5}" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>`;
  g+=`<rect x="${cx-62}" y="${base+8}" width="124" height="12" rx="3" fill="#121a36" stroke="#26305a"/><rect x="${cx-8}" y="${base+18}" width="16" height="10" fill="#1d2650"/>`;
  g+=`<rect x="${cx-rx}" y="${base-8*step-2}" width="${rx*2}" height="${8*step+8}" rx="10" fill="#0a0f22" stroke="#1a2346"/>`;
  for(let i=0;i<8;i++){
    const y=base-i*step-4,on=i<n,tilt=short?-6:6;
    const c=on?color:"#263058",w=on?4:2.5;
    g+=`<path d="M${cx-rx},${y+tilt} Q${cx},${y-9} ${cx+rx},${y-tilt}" fill="none" stroke="${c}" stroke-opacity=".35" stroke-width="2"/>`;
    g+=`<path d="M${cx-rx},${y+tilt} Q${cx},${y+13} ${cx+rx},${y-tilt}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" ${on?`filter="url(#gl${id})"`:""}/>`;
  }
  const ty=base-8*step-24;
  g+=`<line x1="${cx}" y1="${ty+8}" x2="${cx}" y2="${base-8*step}" stroke="#3a4680" stroke-width="5"/>`;
  g+=`<ellipse cx="${cx}" cy="${ty}" rx="64" ry="17" fill="url(#tor${id})" stroke="${color}" stroke-width="${2+charge*3}" filter="url(#gl${id})"/>`;
  g+=`<ellipse cx="${cx}" cy="${ty-3}" rx="38" ry="7" fill="none" stroke="#fff" stroke-opacity="${.15+charge*.5}"/>`;
  g+=`<g class="sparks"></g><g class="bolt"></g>`;
  g+=`<text x="${cx}" y="${H-0}" text-anchor="middle" fill="${color}" font-size="11" font-weight="700" letter-spacing="2">${short?"SHORT ":""}CHARGE ${Math.round(charge*100)}%</text>`;
  return `<svg viewBox="0 0 ${W} ${H+6}" data-ty="${ty}">${g}</svg>`}
function jag(x1,y1,x2,y2,seg,amp){let d=`M${x1.toFixed(1)},${y1.toFixed(1)}`;for(let i=1;i<seg;i++){const t=i/seg;d+=` L${(x1+(x2-x1)*t+(Math.random()-.5)*amp).toFixed(1)},${(y1+(y2-y1)*t+(Math.random()-.5)*amp).toFixed(1)}`}return d+` L${x2.toFixed(1)},${y2.toFixed(1)}`}
function animateSparks(card,color,charge){
  const id=card.id;clearInterval(sparkTimers[id]);
  const svg=card.querySelector("svg");if(!svg)return;const g=svg.querySelector(".sparks"),ty=+svg.dataset.ty;
  if(charge<0.55){g.innerHTML="";return}
  const tick=()=>{let h="";const k=charge>=.85?4:1;
    for(let i=0;i<k;i++){if(charge<.85&&Math.random()<.6)continue;const a=Math.random()*Math.PI*2,r=60+Math.random()*48*charge;
      const sx=110+Math.cos(a)*58,sy=ty+Math.sin(a)*14,ex=110+Math.cos(a)*r*1.25,ey=ty+Math.sin(a)*r*.75-12;
      h+=`<path d="${jag(sx,sy,ex,ey,7,10)}" stroke="#fff" stroke-width="1.6" fill="none" opacity=".95"/><path d="${jag(sx,sy,ex,ey,7,14)}" stroke="${color}" stroke-width="3" fill="none" opacity=".55"/>`}
    g.innerHTML=h};
  tick();sparkTimers[id]=setInterval(tick,charge>=.85?110:420)}
function discharge(card,color){
  const svg=card.querySelector("svg");if(!svg)return;const b=svg.querySelector(".bolt"),ty=+svg.dataset.ty;card.classList.remove("flash");void card.offsetWidth;card.classList.add("flash");
  let k=0;const t=setInterval(()=>{k++;let h="";for(let i=0;i<3;i++)h+=`<path d="${jag(110,ty,110+(Math.random()-.5)*160,270,10,26)}" stroke="#fff" stroke-width="${3-i}" fill="none"/><path d="${jag(110,ty,40+Math.random()*140,-10,8,20)}" stroke="${color}" stroke-width="2" fill="none"/>`;b.innerHTML=h;if(k>9){clearInterval(t);b.innerHTML=""}},80)}

function longCharge(v,px){if(v.flat||!px||v.take==null||v.avg==null)return 0;if(px<=v.avg)return 0;return Math.max(0,Math.min(1,(px-v.avg)/(v.take-v.avg)))}
function shortCharge(s,px){if(s.flat||!px||s.avg==null||s.buy_to_close==null)return 0;if(px>=s.avg)return 0;return Math.max(0,Math.min(1,(s.avg-px)/(s.avg-s.buy_to_close)))}

function renderCoils(){
  const px=S.price,host=$("coils");
  const items=S.falcons.map((v,i)=>({key:v.name,color:colOf(v.name,i),v,short:false}));
  items.push({key:"SHORT",color:SHORTC,v:S.short,short:true});
  if(host.children.length!==items.length){host.innerHTML=items.map(it=>`<div class="card coil" id="coil-${it.key}"></div>`).join("")}
  items.forEach(it=>{
    const card=$("coil-"+it.key),v=it.v;let n,ch,kv,title,off,badge;
    if(!it.short){
      n=v.flat?0:v.layers;ch=longCharge(v,px);off=v.enabled===false;
      title=`<span class="nm" style="color:${it.color}">${esc(v.name)}</span>`;
      badge=v.flat?"FLAT":`L${v.layers}/8 | onion ${v.onion??""}`;
      kv=v.flat?`<span>status</span><span>flat${v.starter_trigger?` | starter &lt;= ${f6(v.starter_trigger)}`:""}</span><span>closed P/L</span><span class="${cls(v.closed_pl)}">${usd(v.closed_pl)}</span>`:
      `<span>take</span><span class="pos">${f6(v.take)} <span class="mu">${pc(v.take,px)}</span></span>
       <span>avg</span><span>${f6(v.avg)}</span>
       <span>next add</span><span style="color:var(--gd)">${v.next_add?f6(v.next_add)+" <span class='mu'>"+pc(v.next_add,px)+"</span>":"ladder full"}</span>
       <span>next size</span><span>${v.next_size??"-"} USDC</span>
       <span>held</span><span>${f6(v.held)} ${esc(S.sym)}</span>
       <span>committed</span><span>$${(+v.committed).toFixed(4)}</span>
       <span>open P/L</span><span class="${cls(v.open_pl)}">${usd(v.open_pl)}</span>
       <span>closed P/L</span><span class="${cls(v.closed_pl)}">${usd(v.closed_pl)}</span>`;
    }else{
      n=v.flat?0:v.layers;ch=shortCharge(v,px);off=!(S.switches.short_enabled||{}).value;
      title=`<span class="nm" style="color:${SHORTC}">MIRROR SHORT</span><span class="small">${esc(v.wallet)}</span>`;
      badge=v.flat?"FLAT":`L${v.layers}/8`;
      kv=v.disabled?`<span>status</span><span>short side off</span><span>closed P/L</span><span class="${cls(v.closed_pl)}">${usd(v.closed_pl)}</span>`:v.flat?`<span>sell to open</span><span style="color:var(--rd)">${v.sell_to_open?f6(v.sell_to_open)+" <span class='mu'>"+pc(v.sell_to_open,px)+"</span>":"at market"}</span><span>next size</span><span>${v.next_size??"-"} USDC</span><span>closed P/L</span><span class="${cls(v.closed_pl)}">${usd(v.closed_pl)}</span>`:
      `<span>buy to close</span><span class="pos">${f6(v.buy_to_close)} <span class="mu">${pc(v.buy_to_close,px)}</span></span>
       <span>avg sold</span><span>${f6(v.avg)}</span><span>sell to open next</span><span style="color:var(--rd)">${f6(v.sell_to_open_next)}</span>
       <span>sold</span><span>${f6(v.sold)} ${esc(S.sym)}</span><span>share / cap</span><span>${v.share!=null?(v.share*100).toFixed(1)+"%":"-"} / 33%</span>
       <span>open P/L</span><span class="${cls(v.open_pl)}">${usd(v.open_pl)}</span><span>closed P/L</span><span class="${cls(v.closed_pl)}">${usd(v.closed_pl)}</span>`;
    }
    card.classList.toggle("off",off);
    card.innerHTML=`<h2>${title}<span class="tag">${off?'<span style="color:var(--rd)">OFF</span> | ':""}${badge}</span></h2>${coilSVG(it.key,it.short?SHORTC:it.color,n,ch,it.short)}<div class="kv">${kv}</div>`;
    card.onclick=()=>discharge(card,it.color);
    animateSparks(card,it.color,off?0:ch);
    // discharge detection: layers dropped to flat, or a new close fill for this coil
    if(prev){
      const pv=it.short?prev.short:prev.falcons.find(x=>x.name===v.name);
      const wasN=pv&&!pv.flat?pv.layers:0;
      const newClose=S.fills.some(f=>!prev.fills.some(p=>p.sig===f.sig)&&(it.short?(f.what==="buy to close"):(f.who===v.name&&f.what==="sell to close")));
      if((wasN>0&&n===0)||newClose)setTimeout(()=>discharge(card,it.color),60);
    }
  })}

/* ---------------- gauge + spark ---------------- */
function renderGauge(){
  const px=S.price,marks=[];
  S.falcons.forEach((v,i)=>{const c=colOf(v.name,i);if(v.flat){if(v.starter_trigger)marks.push({y:v.starter_trigger,c,l:v.name+" starter",d:"4 3"});return}
    marks.push({y:v.take,c:"#3dff9a",l:v.name+" take",cc:c});marks.push({y:v.avg,c:"#9b7bff",l:v.name+" avg",cc:c,d:"2 3"});if(v.next_add)marks.push({y:v.next_add,c:"#ffc94d",l:v.name+" add",cc:c,d:"6 3"})});
  const s=S.short;if(s.flat){if(s.sell_to_open)marks.push({y:s.sell_to_open,c:SHORTC,l:"short sell to open",d:"6 3"})}else{marks.push({y:s.buy_to_close,c:SHORTC,l:"short buy to close"});if(s.sell_to_open_next)marks.push({y:s.sell_to_open_next,c:SHORTC,l:"short add",d:"6 3"})}
  const ys=marks.map(m=>m.y).concat(px?[px]:[]);if(!ys.length){$("gauge").innerHTML="";return}
  let lo=Math.min(...ys),hi=Math.max(...ys);const pad=(hi-lo)*.06||lo*.01;lo-=pad;hi+=pad;
  const Y=v=>20+(hi-v)/(hi-lo)*320;let g=`<rect x="70" y="14" width="26" height="332" rx="13" fill="#0a0f22" stroke="#26305a"/>`;
  const nt=6;for(let i=0;i<=nt;i++){const v=lo+(hi-lo)*i/nt;g+=`<line x1="64" x2="70" y1="${Y(v)}" y2="${Y(v)}" stroke="#3a4680"/><text x="60" y="${Y(v)+4}" fill="#7b88b8" font-size="10" text-anchor="end">${v.toFixed(4)}</text>`}
  if(px){const p=Y(px);g+=`<defs><linearGradient id="fillg" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#2ef2ff" stop-opacity=".6"/><stop offset="1" stop-color="#ff3df2" stop-opacity=".25"/></linearGradient></defs><rect x="72" y="${p}" width="22" height="${344-p}" rx="11" fill="url(#fillg)"/>`}
  const sorted=marks.filter(m=>m.y!=null).map(m=>({...m,py:Y(m.y)})).sort((a,b)=>a.py-b.py);let last=-99;sorted.forEach(m=>{m.ly=Math.max(m.py,last+12);last=m.ly});
  sorted.forEach(m=>{g+=`<line x1="96" x2="118" y1="${m.py}" y2="${m.py}" stroke="${m.c}" stroke-width="2" ${m.d?`stroke-dasharray="${m.d}"`:""}/><path d="M118,${m.py} L128,${m.ly}" stroke="${m.c}" stroke-opacity=".5" fill="none"/><circle cx="133" cy="${m.ly}" r="3" fill="${m.cc||m.c}"/><text x="140" y="${m.ly+4}" fill="${m.c}" font-size="11">${esc(m.l)} <tspan fill="#d9e3ff">${f6(m.y)}</tspan></text>`});
  if(px){const p=Y(px);g+=`<line x1="40" x2="100" y1="${p}" y2="${p}" stroke="#fff" stroke-width="3" style="filter:drop-shadow(0 0 6px #2ef2ff)"/><text x="4" y="${p-6}" fill="#fff" font-weight="800" font-size="12">${f6(px)}</text>`}
  $("gauge").innerHTML=g;$("pxsrc").textContent=(S.price_source||"")+(S.sol_usd?` | SOL $${S.sol_usd}`:"");
  const sp=S.spark.filter(x=>x[1]);if(sp.length>1){const vs=sp.map(x=>x[1]),a=Math.min(...vs),b=Math.max(...vs),r=(b-a)||a*.001;
    const pts=sp.map((x,i)=>`${(i/(sp.length-1)*376+2).toFixed(1)},${(64-(x[1]-a)/r*58).toFixed(1)}`).join(" ");
    $("spark").innerHTML=`<polyline points="${pts}" fill="none" stroke="#2ef2ff" stroke-width="1.6" style="filter:drop-shadow(0 0 3px #2ef2ff)"/>`;
    $("sparklab").textContent=`Today: ${sp.length} runs | low ${a.toFixed(6)} | high ${b.toFixed(6)} | first ${sp[0][0]||""}`}else{$("spark").innerHTML="";$("sparklab").textContent="Today's price line appears after a few runs."}}

/* ---------------- P/L, ladder ---------------- */
function renderPL(){
  let h=`<tr><th>Side</th><th>Closed</th><th>Open @ mark</th><th>Total</th></tr>`;
  S.falcons.forEach((v,i)=>{const t=v.closed_pl+v.open_pl;h+=`<tr><td style="color:${colOf(v.name,i)};font-weight:800">${esc(v.name)} long</td><td class="${cls(v.closed_pl)}">${usd(v.closed_pl)}</td><td class="${cls(v.open_pl)}">${usd(v.open_pl)}</td><td class="${cls(t)}">${usd(t)}</td></tr>`});
  const s=S.short,st=s.closed_pl+s.open_pl;h+=`<tr><td style="color:${SHORTC};font-weight:800">Mirror short</td><td class="${cls(s.closed_pl)}">${usd(s.closed_pl)}</td><td class="${cls(s.open_pl)}">${usd(s.open_pl)}</td><td class="${cls(st)}">${usd(st)}</td></tr>`;
  h+=`<tr class="tot"><td>TOTAL (${S.pl.closes} closes)</td><td class="${cls(S.pl.closed_total)}">${usd(S.pl.closed_total)}</td><td class="${cls(S.pl.open_total)}">${usd(S.pl.open_total)}</td><td class="${cls(S.pl.total)}">${usd(S.pl.total)}</td></tr>`;
  $("pl").innerHTML=h;
  const r=S.reserve,pe=S.pending||{},pend=pe.to_reserve_total,bat=pe.batch_at;
  $("reserve").innerHTML=`<div class="kv"><span>Reserve</span><span style="color:var(--gd);font-weight:800">${r.usd!=null?"$"+(+r.usd).toFixed(4):"not set"}</span><span>pending forward</span><span>${pend!=null?"$"+(+pend).toFixed(4)+" / batch $"+bat:"-"}</span><span>wallet cash</span><span>${S.falcons.map(v=>`${esc(v.name)} $${v.bal.usdc!=null?(+v.bal.usdc).toFixed(2):"-"} | ${v.bal.sol!=null?(+v.bal.sol).toFixed(4):"-"} SOL`).join("<br>")}</span></div>`;
  const tot=S.sizes.reduce((a,b)=>a+b,0);let L="";
  const row=(name,c,n,flat)=>`<div class="ladrow"><span class="who" style="color:${c}">${esc(name)}</span><div class="lad">${S.sizes.map((z,i)=>`<div class="seg ${i<n?"f":""} ${(i===n&&!flat)?"nx":""}" style="flex:${z/tot};${i<n?`background:${c};box-shadow:0 0 10px ${c}88`:""}" title="L${i+1}: ${z} USDC"></div>`).join("")}</div></div>`;
  S.falcons.forEach((v,i)=>L+=row(v.name,colOf(v.name,i),v.flat?0:v.layers,v.flat));L+=row("Short",SHORTC,S.short.flat?0:S.short.layers,S.short.flat);
  L+=`<div class="sizes">${S.sizes.map(z=>`<span style="flex:${z/tot};text-align:center">${z}</span>`).join("")}</div>`;$("ladder").innerHTML=L}

/* ---------------- switches ---------------- */
const SWDESC={live:["Live trading","Real swaps are signed and sent. Off = dry-run (simulate only)."],short_enabled:["Short side","Mirror short: sell to open / adds. Off stops new sells; an open short can still buy to close at its profit line."],auto_open_starters:["Auto entry","The first wallet opens a new starter by itself when flat (after a take)."]};
function renderSwitches(){
  let h="";const sw=S.switches;
  const row=(k,lab,desc,v,ch,extra)=>`<div class="sw"><div class="lab"><b>${lab}</b><i>${desc}</i><br><i>${ch?"changed "+esc(ch):"default (never changed)"}</i></div><div class="tg ${extra||""} ${v?"on":""}" data-k="${k}" role="switch" aria-checked="${v}"></div></div>`;
  for(const k of ["live","short_enabled","auto_open_starters"]){const d=SWDESC[k];h+=row(k,d[0],d[1],sw[k].value,sw[k].changed_at,k==="live"?"live":"")}
  for(const k of Object.keys(sw).filter(k=>k.startsWith("enabled:"))){const n=k.split(":")[1];h+=row(k,`${n} enabled`,`Off = ${n} skips its starter, adds and take.`,sw[k].value,sw[k].changed_at)}
  const p=S.status.pause;h+=row("pause","Pause all",`Writes state/PAUSE.json: no swaps, no forwards (separate from HALT).`,!!p,p?(p.at||p.at_et):null,"pause");
  $("switches").innerHTML=h;
  document.querySelectorAll("#switches .tg").forEach(el=>el.onclick=()=>flip(el.dataset.k,!el.classList.contains("on")));
  $("clearHalt").disabled=!S.status.halt;
  const r=S.run_now||{};$("runstat").innerHTML=r.state&&r.state!=="idle"?`Run now: <b>${esc(r.state)}</b> ${esc(r.flag||"")} ${r.started?"| started "+esc(r.started):""} ${r.rc!=null?"| rc "+r.rc:""}<div class="mono">${esc((r.out||"")+(r.err?" "+r.err:""))}</div>`:`Run now uses the configured mode (${S.switches.live.value?"LIVE":"dry-run"}); Dry-run now never sends.`}
async function flip(k,v){
  try{
    if(k==="pause"){
      if(!v&&!await ask("Resume trading?","Removes state/PAUSE.json. The next scheduled run trades normally.","RESUME","Resume"))return;
      await api("/api/pause",{on:v,confirm:v?undefined:"RESUME"});toast(v?"Paused: runner will skip all swaps and forwards.":"Resumed.")}
    else if(k==="live"&&v){
      if(!await ask("Turn LIVE trading on?","Step 1 of 2. The runner will sign and send real swaps on its next run"+(S.status.wrapper?` (scheduler wrapper uses <b>${esc(S.status.wrapper)}</b>)`:"")+".","", "Continue"))return;
      if(!await ask("Confirm LIVE","Step 2 of 2. Type LIVE to switch the runner to live trading.","LIVE","Go live"))return;
      await api("/api/switch",{key:k,value:true,confirm:"LIVE"});toast("LIVE trading ON")}
    else{
      if(k==="live"&&!await ask("Switch to dry-run?","The runner will only simulate from its next run.","", "Dry-run"))return;
      await api("/api/switch",{key:k,value:v});toast(`${k} -> ${v?"ON":"OFF"}`)}
    await refresh()}catch(e){toast(e.message,true)}}
$("clearHalt").onclick=async()=>{const h=S.status.halt||{};if(!await ask("Clear HALT?",`<div class="halt mono">${esc(h.error||JSON.stringify(h))}</div>Check the chain first. The HALT file is archived (state/HALT-cleared-*.json), then sends can resume.`,"CLEAR","Clear HALT"))return;
  try{const r=await api("/api/clear-halt",{confirm:"CLEAR"});toast("HALT cleared -> "+(r.archived_as||"none"));refresh()}catch(e){toast(e.message,true)}};
async function runNow(mode){const live=S.switches.live.value&&mode==="configured";
  if(!await ask(live?"Run one LIVE cycle now?":"Run one dry-run cycle now?",live?"Runs onion_runner.py --live once. It trades only if a line is crossed, with all normal checks.":"Runs onion_runner.py --dry-run once. Simulates only; never sends.",live?"RUN":"",live?"Run live":"Run"))return;
  try{const r=await api("/api/run",{mode});toast("Started "+r.flag);setTimeout(refresh,1500)}catch(e){toast(e.message,true)}}
$("runNow").onclick=()=>runNow("configured");$("runDry").onclick=()=>runNow("dry-run");

/* ---------------- share status ---------------- */
let shareTimer=null;
async function shareShow(){
  const sp=(S&&S.status_post)||{};const run=sp.state==="running";
  $("sinfo").innerHTML=run?"Verifying on-chain, this can take a minute or two (free RPC servers are slow)...":
    sp.state==="error"?`<span class="neg">${esc(sp.err||"failed")}</span>`:
    (sp.generated?`Generated ${esc(sp.generated)} | verified trades <b>${sp.verified_trades}</b> | closed P/L (verified) <b>${f4(sp.closed_pl_verified)}</b> USDC | rows not fully verified ${sp.flags}`:"No card yet. Press Verify again.");
  $("scopy").disabled=!sp.post;$("stxt").style.display=sp.post?"block":"none";$("stxt").value=sp.post||"";
  if(sp.has_png&&!run){try{const r=await fetch("/api/status-image",{headers:{"X-TCP-Token":TOKEN}});if(r.ok){const b=await r.blob();const u=await new Promise(ok=>{const fr=new FileReader();fr.onload=()=>ok(fr.result);fr.readAsDataURL(b)});$("simg").src=u;$("simg").style.display="block"}}catch(e){}}
  else if(!sp.has_png)$("simg").style.display="none";
  if(run&&$("smodal").classList.contains("show")){clearTimeout(shareTimer);shareTimer=setTimeout(async()=>{await refresh();shareShow()},4000)}}
async function shareStart(){try{await api("/api/status-post",{});await refresh();shareShow()}catch(e){toast(e.message,true)}}
$("shareBtn").onclick=async()=>{$("smodal").classList.add("show");const sp=S.status_post||{};if(sp.state==="running"||sp.generated)shareShow();else shareStart()};
$("sregen").onclick=shareStart;
$("sclose").onclick=()=>{$("smodal").classList.remove("show");clearTimeout(shareTimer)};
$("scopy").onclick=async()=>{try{await navigator.clipboard.writeText($("stxt").value);toast("Post text copied")}catch(e){$("stxt").select();toast("Press Ctrl+C to copy",true)}};

/* ---------------- fills + status ---------------- */
function renderFills(){
  if(!S.fills.length){$("fills").innerHTML=`<tr><td class="mu">No fills recorded yet.</td></tr>`;return}
  $("fills").innerHTML=`<tr><th>When</th><th>Who</th><th>What</th><th>USDC</th><th>Price</th><th>Net</th><th>Tx</th></tr>`+S.fills.map(f=>`<tr><td>${esc(f.at||"")}</td><td style="font-weight:700;color:${f.who&&f.who.includes("short")?SHORTC:(COL[f.who]||"#d9e3ff")}">${esc(f.who||"")}</td><td class="${f.side==="sell"?"pos":(f.side==="xfer"?"mu":"")}">${esc(f.what||"")}</td><td>${f.usd!=null?(+f.usd).toFixed(4):"-"}</td><td>${f.px!=null?f6(f.px):"-"}</td><td class="${cls(f.net)}">${f.net!=null?usd(f.net):""}</td><td><a target="_blank" rel="noopener noreferrer" href="https://solscan.io/tx/${encodeURIComponent(f.sig)}">${esc(f.sig.slice(0,6))}...</a></td></tr>`).join("")}
function renderStatus(){
  const st=S.status,age=st.age_s;const ageTxt=age==null?"-":(age<120?age+" s ago":Math.round(age/60)+" min ago");
  let h=`<div class="kv"><span>last run</span><span>${esc(st.last_run||"none yet")} | <b class="${age!=null&&age>720?"neg":"pos"}">${ageTxt}</b></span>
  <span>mode</span><span><b>${esc(st.mode||"-")}</b></span><span>config live</span><span>${st.live_cfg?"true":"false"}${st.wrapper?` | wrapper ${esc(st.wrapper)}`:""}</span>
  <span>runs today</span><span>${st.runs_today} | errors today ${st.errors_today}</span><span>run lock</span><span>${st.lock_age_s!=null?"held "+st.lock_age_s+" s":"free"}</span>
  <span>elapsed</span><span>${st.elapsed_s??"-"} s</span></div>`;
  if(st.halt)h+=`<div class="halt"><b>HALT present</b> | all sends stopped<br><span class="mono">${esc(st.halt.error||"")} ${esc(st.halt.at_et||st.halt.at||"")}</span></div>`;
  if(st.pause)h+=`<div class="halt" style="border-color:var(--gd);background:#2a1f05;color:#ffe9b0"><b>PAUSED</b> since ${esc(st.pause.at||st.pause.at_et||"")}</div>`;
  if(st.errors.length)h+=`<div class="halt mono">${st.errors.map(esc).join("<br>")}</div>`;
  if(st.last_error_today&&!st.errors.length)h+=`<div class="small">last error today: <span class="mono">${esc(st.last_error_today)}</span></div>`;
  if(st.notes.length)h+=`<div class="small">notes: ${st.notes.map(esc).join(" | ")}</div>`;
  if(st.sims.length)h+=`<div class="small">sims: ${st.sims.map(s=>esc(s.kind+" "+(s.wallet||s.from||"")+" @"+(s.px??""))).join(" | ")}</div>`;
  if(st.scheduler_tail.length)h+=`<div class="small" style="margin-top:6px">scheduler.log</div><div class="mono log" style="max-height:70px">${st.scheduler_tail.map(esc).join("<br>")}</div>`;
  $("status").innerHTML=h;
  $("swlog").innerHTML=S.switch_log.length?S.switch_log.map(e=>esc(`${e.ts} ${e.switch||e.action} ${e.from!==undefined?e.from+" -> "+e.to:(e.flag||"")}${e.wiring_test?" (button test, not run)":""}`)).join("<br>"):"<span class='mu'>no switch changes yet</span>"}
function renderChips(){
  const st=S.status,m=(st.mode||"").toLowerCase();let c=(S.demo?`<span class="chip warn">DEMO DATA</span>`:"")+`<span class="chip px">${esc(S.sym)} ${f6(S.price)}</span>`;
  c+=st.halt?`<span class="chip bad">HALT</span>`:"";c+=st.pause?`<span class="chip warn">PAUSED</span>`:"";
  c+=S.switches.live.value?`<span class="chip live">&#9679; LIVE</span>`:`<span class="chip dry">DRY-RUN</span>`;
  c+=`<span class="chip">short ${S.switches.short_enabled.value?"ON":"OFF"}</span><span class="chip">auto entry ${S.switches.auto_open_starters.value?"ON":"OFF"}</span>`;
  c+=`<span class="chip ${st.age_s!=null&&st.age_s>720?"warn":""}">last run ${esc((st.last_run||"-").replace(/^\d{4}-\d\d-\d\d /,""))}</span>`;
  c+=st.errors.length?`<span class="chip bad">${st.errors.length} error</span>`:"";$("chips").innerHTML=c;
  $("sub").textContent=`ONION RUNNER | LOCAL WALLETS | 127.0.0.1 | ${S.server_time}`}
async function refresh(){
  try{const s=await api("/api/state");prev=S;S=s;renderChips();renderCoils();renderGauge();renderPL();renderSwitches();renderFills();renderStatus()}
  catch(e){toast("TCP: "+e.message,true)}}
refresh();setInterval(refresh,6000);
</script>
</body>
</html>

@@@ tcp_start.cmd ab402208c75873e8
@echo off
REM Starts the Trinity Control Panel (127.0.0.1 only) and opens your browser. Add --demo for sample data.
cd /d "%~dp0"
set PY=python
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
start "Trinity Control Panel" /min "%PY%" tcp\tcp_server.py %*

@@@ tcp_start.sh 04e36996bee64d27
#!/usr/bin/env bash
# Starts the Trinity Control Panel (127.0.0.1 only). Ctrl+C stops it. Add --demo for sample data.
cd "$(dirname "$0")" || exit 1
PY=python3
[ -x ./.venv/bin/python ] && PY=./.venv/bin/python
exec "$PY" tcp/tcp_server.py "$@"
'''


main()
