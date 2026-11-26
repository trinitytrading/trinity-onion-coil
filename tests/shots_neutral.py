import json, shutil, sys, threading, time
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import onion_runner as R, neutral as N
from playwright.sync_api import sync_playwright
OUT = Path("/workspace/tcp-screens")
def shoot(page, name, full=True):
    page.wait_for_timeout(700); page.screenshot(path=str(OUT / name), full_page=full); print("wrote", OUT / name)
REAL = len(sys.argv) > 1 and sys.argv[1] == "real"
with sync_playwright() as pw:
    br = pw.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    pg = br.new_page(viewport={"width": 1180, "height": 760})
    if REAL:
        for d in ("state", "logs"): shutil.rmtree(HERE / d, ignore_errors=True)
        (HERE / "state").mkdir()
        A = "Vote111111111111111111111111111111111111111"
        R.save_json(HERE / "config.json", {"live": True, "timezone": "UTC", "longs": [{"name": "L1", "address": "So11111111111111111111111111111111111111112"}, {"name": "L2", "address": "Stake11111111111111111111111111111111111111"}], "neutral": {**N.DEFAULTS, "enabled": True, "address": A, "auto_store": True}})
        led = [{"kind": "long_sell_to_close", "wallet": "L1", "net_profit_usdc": 1.4985, "sig": "5xREALsigL1" + "a" * 20}, {"kind": "long_sell_to_close", "wallet": "L2", "net_profit_usdc": 0.30, "sig": "5xREALsigL2" + "b" * 20},
               {"kind": "long_sell_to_close", "wallet": "L1", "net_profit_usdc": 0.9, "sig": "5xREALsigOLD" + "c" * 20},
               {"kind": "store_profits", "ts": "2026-11-25 09:15 AM EST", "wallet": "L1", "basis_usdc": 0.9, "thirds": {"long": 0.3, "short": 0.3, "neutral": 0.3}, "neutral_moved": 0.3, "carry": 0.0, "sigs": ["5xREALsigOLD" + "c" * 20], "tx": ["3kStoreTx" + "d" * 40]}]
        for e in led: R.append_jsonl(HERE / "state" / "ledger.jsonl", e)
        pv = N.preview(led, {"5xREALsigL1" + "a" * 20}, 0.25, {"L1": 5.0, "L2": 5.0})
        st = N.neutral_state(led)
        v = {"ts": "2026-11-25 02:20 PM EST", "enabled": True, "auto_store": True, "live": True, "address": A, "ledger_rows": len(led), "state": st, "notes": [], "preview": pv,
             "problems": ["state/PAUSE.json exists (Pause all is on)"], "gauge": N.gauge(0.30 + 0.5, st, 0.0, 14.0)}
        R.save_json(HERE / "state" / "neutral-preview.json", v)
        PORT = 8899; threading.Thread(target=N.serve, args=(PORT, True, False), daemon=True).start(); time.sleep(1.2)
        pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_timeout(1500); shoot(pg, "neutral-real-blocked.png"); br.close(); sys.exit(0)
    # ---- demo
    shutil.rmtree(HERE / "neutral_demo", ignore_errors=True)
    PORT = 8898; threading.Thread(target=N.serve, args=(PORT, True, True), daemon=True).start(); time.sleep(1.2)
    pg.goto(f"http://127.0.0.1:{PORT}/"); pg.wait_for_selector("#store:not([disabled])")
    shoot(pg, "neutral-demo.png")
    pg.click("#store"); pg.wait_for_selector("#modal", state="visible"); pg.fill("#mi", "STORE"); shoot(pg, "neutral-demo-confirm.png", False)
    pg.click("#mok"); pg.wait_for_timeout(1500); shoot(pg, "neutral-demo-stored.png")
    br.close()
