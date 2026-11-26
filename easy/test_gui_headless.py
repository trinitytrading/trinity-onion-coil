"""Headless GUI test (run under xvfb-run) in a scratch folder that holds the easy_*.py files + a .venv.
usage: xvfb-run -a -s "-screen 0 1000x900x24" python test_gui_headless.py <scratch dir> <screens dir>"""
import json, os, sys, time
from pathlib import Path
D, S = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
os.chdir(D); sys.path.insert(0, str(D))
os.environ["TRINITY_EASY_NOTASK"] = "1"
import easy_gui as G
from PIL import ImageGrab
S.mkdir(exist_ok=True)
F1 = "GKQivhg1PX7a5TVC2bQ7KW1W1u1Ssvm1E7kkwrQJmYgW"

# ---- pure logic
assert G.valid_address(F1) and not G.valid_address("abc") and not G.valid_address(F1 + "0")
assert G.looks_like_private_key("5" * 88) and G.looks_like_private_key("[1,2,3]") and not G.looks_like_private_key(F1)
assert G.go_live_allowed("LIVE", True) and not G.go_live_allowed("live", True) and not G.go_live_allowed("LIVE", False) and not G.go_live_allowed("LIVE ", True)
rows, fm = G.parse_setup_output("x\n       FAIL pip failed:\n  PASS  Python 3.10 or newer\n  SKIP  Wallet key\n  FAIL  Install packages (pip)\n")
assert rows == [("Python 3.10 or newer", "PASS"), ("Wallet key", "SKIP"), ("Install packages (pip)", "FAIL")] and fm.startswith("pip failed"), (rows, fm)
fr = G.friendly_rows(rows)
assert fr[0][0] == "This computer is ready" and "Watch-only" in fr[1][0] and fr[2][1] == "bad"
assert "venv" not in " ".join(G.LABEL_TEXT.values()).lower() and "pip" not in " ".join(list(G.LABEL_TEXT.values()) + list(G.STEP_TEXT.values())).lower()
print("pure logic OK")

def grab(name):
    app.root.update()
    img = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
    img.save(S / name); print("shot", S / name)

def pump(cond, t=240):
    t0 = time.time()
    while not cond() and time.time() - t0 < t:
        app.root.update(); time.sleep(0.05)
    assert cond(), "timeout"

app = G.build_app()
app.root.geometry("+20+10"); app.root.update()
assert str(app.b_test["state"]) == "disabled" and str(app.b_live["state"]) == "disabled" and str(app.b_panel["state"]) == "disabled"
assert "OFF" in app.live_lbl["text"]
grab("easy-1-start.png")

# private key pasted into the address box is erased
app.addr.set("5" * 88); app.root.update()
assert app.addr.get() == "" and "SECRET" in app.addr_msg["text"]
app.addr.set("notanaddress"); app.root.update(); assert "✗" in app.addr_msg["text"]
app.addr.set(F1); app.root.update()
assert "✓" in app.addr_msg["text"] and str(app.b_test["state"]) == "normal" and str(app.b_live["state"]) == "disabled"

# Test it (math + dry run), real subprocess, F1 public address, no key
app.act["test"](); pump(lambda: not app.busy)
txt = app.status["text"]; print("STATUS:", txt)
assert txt.startswith("Test passed. Nothing was sent."), txt
labels = [t for t, k in app.rows]; kinds = [k for t, k in app.rows]
assert "Math self-check passed" in labels and "Practice run worked, nothing was sent" in labels and "bad" not in kinds, app.rows
cfg = json.loads(Path("config.json").read_text()); assert cfg["live"] is False and cfg["longs"][0]["address"] == F1
assert not Path("keys/L1.json").exists() and G.test_passed(F1)
assert str(app.b_live["state"]) == "disabled" and "OFF" in app.live_lbl["text"]
grab("easy-2-test-passed.png")

# Go live without a key does nothing
app.act["live"](); assert json.loads(Path("config.json").read_text())["live"] is False

# changing the address updates config (no key yet)
assert G.apply_address(F1) is True
print("GUI core flow OK")
print("RESULT-DIR", D)
