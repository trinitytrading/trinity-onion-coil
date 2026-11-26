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
