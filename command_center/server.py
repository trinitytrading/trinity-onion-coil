#!/usr/bin/env python3
"""
Local HTML Web Command Center for the Solana Sailors Fleet Kit.

  python command_center/server.py              # http://127.0.0.1:8787
  python command_center/server.py --demo       # sample data, no wallets
  python command_center/server.py --no-browser

Laptop Standalone Mode: buttons call local Python (dry-run by default).
Cloud Linux Agent Mode: accessible DOM ids, labels, and status cards.

Binds 127.0.0.1 only. Never reads keys/. CSP-clean (no inline script or style).
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
BASE = HERE.parent
sys.path.insert(0, str(BASE))

from fleet.engine import park_and_spawn, simulate_ship_cycle
from fleet.nested import inspect_book, pause_coil
from fleet.planner import plan_phase1, plan_strcx
from fleet.state import default_fleet_state, load_fleet, save_fleet
from fleet.strcx import accounting

HOST, PORT, TOKEN, DEMO = "127.0.0.1", 8787, secrets.token_urlsafe(24), False
DATA = BASE
RUN_LOCK = threading.Lock()
DEMO_FLEET = None
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


def python_bin():
    for c in (BASE / ".venv" / "Scripts" / "python.exe", BASE / ".venv" / "bin" / "python"):
        if c.exists():
            return str(c)
    return sys.executable


def demo_state():
    fleet = default_fleet_state()
    fleet["mode"] = "dry-run"
    fleet["demo"] = True
    # Park S1 long and spawn inner #2 so the tab strip has nested coils.
    book = fleet["ships"]["S1"]["book"]
    book["long"]["coils"][0]["status"] = "parked"
    book["long"]["coils"][0]["layers"] = [{"n": 1, "usd": 0.1, "px": 0.25, "status": "open"}]
    from fleet.nested import spawn_nested
    spawn_nested(book, "long", reason="demo parked")
    tape = [
        {"mode": "dry-run", "symbol": "JUP", "ship": "S1", "side": "sell to close",
         "profit_usd": 0.031, "fee_usd": 0.002, "sig": None, "solscan": "dry-run — no tx"},
        {"mode": "dry-run", "symbol": "JUP", "ship": "S1", "side": "buy to close",
         "profit_usd": 0.028, "fee_usd": 0.002, "sig": None, "solscan": "dry-run — no tx"},
    ]
    fleet["tape"] = tape
    fleet["reserves"]["usdc_liquid"]["usd"] = 4.5
    fleet["reserves"]["strcx"]["raw"] = 2_000_000  # 0.02 STRCx at 8 decimals
    fleet["reserves"]["strcx"]["ui"] = 0.02
    fleet["reserves"]["strcx"]["usd"] = 2.0
    return fleet


def demo_fleet():
    global DEMO_FLEET
    if DEMO_FLEET is None:
        DEMO_FLEET = demo_state()
    return DEMO_FLEET


def build_state():
    if DEMO:
        fleet = demo_fleet()
    else:
        fleet = load_fleet(DATA)
        tape_path = DATA / "state" / "fleet-tape.jsonl"
        tape = []
        if tape_path.exists():
            for line in tape_path.read_text(encoding="utf-8").splitlines()[-50:]:
                try:
                    tape.append(json.loads(line))
                except ValueError:
                    pass
        fleet["tape"] = tape or fleet.get("tape") or []
    ships = []
    for name, ship in (fleet.get("ships") or {}).items():
        ships.append({
            "name": name,
            "symbol": ship.get("symbol"),
            "mint": ship.get("mint"),
            "decimals": ship.get("decimals"),
            "enabled": ship.get("enabled", True),
            "funding": ship.get("funding"),
            "nested": inspect_book(ship.get("book") or {}),
        })
    res = fleet.get("reserves") or {}
    strcx = res.get("strcx") or {}
    liquid = float((res.get("usdc_liquid") or {}).get("usd") or 0)
    return {
        "mode": "dry-run",
        "live": False,
        "demo": bool(DEMO or fleet.get("demo")),
        "phase": fleet.get("phase", 1),
        "ships": ships,
        "tape": fleet.get("tape") or [],
        "reserves": {
            "usdc_liquid": liquid,
            "strcx": accounting(liquid, strcx, 100.0) if strcx else {},
        },
        "manual": "/Captains_Manual.pdf",
        "laptop_standalone": True,
        "cloud_agent_mode": True,
    }


def do_action(body):
    action = (body or {}).get("action")
    if DEMO:
        fleet = demo_fleet()
        if action == "dry-run":
            for ship in fleet["ships"].values():
                book = ship["book"]
                long_c = book["long"]["coils"][-1]
                short_c = book["short_v2"]["coils"][-1]
                if long_c["status"] in ("flat",) or not long_c.get("layers"):
                    long_c["status"] = "open"
                    long_c["layers"] = [{"n": 1, "usd": 0.1, "px": 0.25, "status": "open"}]
                if short_c["status"] in ("flat",) or not short_c.get("layers"):
                    short_c["status"] = "open"
                    short_c["layers"] = [{"n": 1, "usd": 0.1, "px": 0.25, "status": "open"}]
            fleet.setdefault("tape", []).append({
                "mode": "dry-run", "symbol": "JUP", "ship": "S1", "side": "sell to close",
                "profit_usd": 0.03, "fee_usd": 0.002, "sig": None, "solscan": "dry-run — no tx",
            })
            return 200, {"ok": True, "demo": True, "mode": "dry-run", "action": action,
                         "note": "demo dry-run cycle complete — no tx"}
        if action == "spawn-nested":
            from fleet.nested import mark_parked, spawn_nested
            ship, side = body.get("ship") or "S1", body.get("side") or "long"
            book = fleet["ships"][ship]["book"]
            outer = book["long" if side == "long" else "short_v2"]["coils"][0]
            if outer.get("status") != "parked":
                mark_parked(book, side, 1)
            inner = spawn_nested(book, side, reason="demo parked")
            return 200, {"ok": True, "demo": True, "mode": "dry-run", "spawned": inner,
                         "note": f"spawned nested onion #{inner['id']} on {ship} {side}"}
        if action == "pause-nested":
            ship = body.get("ship") or "S1"
            pause_coil(fleet["ships"][ship]["book"], body.get("side") or "long", int(body.get("coil") or 2))
            return 200, {"ok": True, "demo": True, "paused": True, "mode": "dry-run",
                         "note": "inner coil paused (demo)"}
        if action == "plan-strcx":
            return 200, plan_strcx()
        if action in ("plan", "inspect"):
            return 200, plan_phase1() if action == "plan" else build_state()
        return 400, {"error": "unknown action"}
    if action == "dry-run":
        fleet = load_fleet(DATA)
        out = [simulate_ship_cycle(DATA, name, float(body.get("price") or 0.25)) for name in fleet.get("ships") or {}]
        return 200, {"ok": True, "mode": "dry-run", "ships": out, "note": "dry-run cycle complete — no tx"}
    if action == "spawn-nested":
        ship, side = body.get("ship") or "S1", body.get("side") or "long"
        out = park_and_spawn(DATA, ship, side)
        out["ok"] = True
        out["note"] = f"spawned nested onion #{out['spawned']['id']} on {ship} {side}"
        return 200, out
    if action == "pause-nested":
        fleet = load_fleet(DATA)
        ship = body.get("ship") or "S1"
        pause_coil(fleet["ships"][ship]["book"], body.get("side") or "long", int(body.get("coil") or 2))
        save_fleet(DATA, fleet)
        return 200, {"ok": True, "paused": True, "mode": "dry-run", "note": "inner coil paused"}
    if action == "plan":
        return 200, plan_phase1()
    if action == "plan-strcx":
        return 200, plan_strcx()
    if action == "inspect":
        return 200, build_state()
    return 400, {"error": "unknown action"}


class Handler(BaseHTTPRequestHandler):
    server_version = "FleetCC/2"

    def log_message(self, *a):
        pass

    def _host_ok(self):
        host = (self.headers.get("Host") or "").lower()
        origin = self.headers.get("Origin")
        allowed = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        if host not in allowed:
            return False
        if origin and origin.lower() not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            return False
        return True

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode("utf-8")
        self.send_response(code)
        for k, v in (
            ("Content-Type", ctype),
            ("Content-Length", str(len(data))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "no-referrer"),
            ("Content-Security-Policy", CSP),
        ):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _guard(self, api=False):
        path = urlparse(self.path).path
        if "keys" in path.lower() or ".." in path:
            self._send(403, {"error": "forbidden"})
            return None
        if not self._host_ok():
            self._send(403, {"error": "bad host/origin"})
            return None
        if api and not secrets.compare_digest(self.headers.get("X-Fleet-Token", ""), TOKEN):
            self._send(403, {"error": "bad token"})
            return None
        return path

    def do_GET(self):
        path = urlparse(self.path).path
        api = path.startswith("/api/")
        path = self._guard(api=api)
        if path is None:
            return
        if path in ("/", "/index.html"):
            html = (STATIC / "index.html").read_text(encoding="utf-8").replace("__FLEET_TOKEN__", TOKEN)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        static_map = {
            "/app.css": ("app.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "application/javascript; charset=utf-8"),
            "/logo.svg": ("../../assets/trinity-sailboat-logo.svg", "image/svg+xml"),
        }
        if path in static_map:
            rel, ctype = static_map[path]
            fp = (STATIC / rel).resolve() if not rel.startswith("../") else (HERE / rel).resolve()
            if path == "/logo.svg":
                fp = (BASE / "assets" / "trinity-sailboat-logo.svg").resolve()
            if not fp.exists():
                return self._send(404, {"error": "missing " + path})
            return self._send(200, fp.read_bytes(), ctype)
        if path in ("/Captains_Manual.pdf", "/docs/Captains_Manual.pdf"):
            pdf = BASE / "docs" / "Captains_Manual.pdf"
            if not pdf.exists():
                return self._send(404, {"error": "Captains_Manual.pdf not generated yet"})
            return self._send(200, pdf.read_bytes(), "application/pdf")
        if path == "/api/state":
            try:
                return self._send(200, build_state())
            except Exception as e:
                return self._send(500, {"error": f"{type(e).__name__}: {e}"[:300]})
        if path == "/favicon.ico":
            ico = BASE / "assets" / "trinity-sailboat-logo.ico"
            if ico.exists():
                return self._send(200, ico.read_bytes(), "image/x-icon")
            return self._send(204, b"")
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        path = self._guard(api=True)
        if path is None:
            return
        if path != "/api/action":
            return self._send(404, {"error": "not found"})
        if (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
            return self._send(415, {"error": "json only"})
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 8192)) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad json"})
        if body.get("action") == "live":
            return self._send(403, {"error": "LIVE refused from the Command Center. Dry-run stays ON."})
        try:
            with RUN_LOCK:
                code, out = do_action(body)
        except Exception as e:
            code, out = 500, {"error": f"{type(e).__name__}: {e}"[:300]}
        return self._send(code, out)


def make_server(port=8787, demo=False, base=None):
    global PORT, DEMO, DATA, TOKEN
    PORT = int(port)
    DEMO = bool(demo)
    DATA = Path(base) if base else BASE
    TOKEN = secrets.token_urlsafe(24)
    global DEMO_FLEET
    DEMO_FLEET = None
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    real_port = httpd.server_address[1]
    PORT = real_port
    return httpd, real_port, TOKEN


def main():
    global PORT, DEMO
    ap = argparse.ArgumentParser(description="Trinity Fleet Command Center (local only)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("FLEET_PORT", 8787)))
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    httpd, port, _token = make_server(port=args.port, demo=args.demo, base=BASE)
    url = f"http://127.0.0.1:{port}/"
    print(f"Trinity Fleet Command on {url}  (local only; dry-run default)")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
