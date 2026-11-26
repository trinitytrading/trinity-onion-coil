"""Key + live + panel + stop flows, headless. Uses a PUBLIC deterministic test vector (seed 0x07*32) as a throwaway key;
nothing is funded, nothing is sent. usage: xvfb-run -a python test_gui_headless2.py <scratch dir> <screens dir>"""
import json, os, stat, sys, time
from pathlib import Path
D, S = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
os.chdir(D); sys.path.insert(0, str(D))
os.environ["TRINITY_EASY_NOTASK"] = "1"
import easy_gui as G
import tkinter, tkinter.messagebox as mb
from PIL import ImageGrab
from solders.keypair import Keypair
kp = Keypair.from_seed(bytes([7]) * 32); PUB = str(kp.pubkey()); SECRET = str(kp)
F1 = "GKQivhg1PX7a5TVC2bQ7KW1W1u1Ssvm1E7kkwrQJmYgW"
opened = []; G.webbrowser.open = lambda u: opened.append(u)

def grab(name):
    app.root.update(); ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(S / name); print("shot", S / name)
def pump(cond, t=240):
    t0 = time.time()
    while not cond() and time.time() - t0 < t:
        app.root.update(); time.sleep(0.05)
    assert cond(), "timeout"
def widgets(w, cls):
    out = []
    for c in w.winfo_children():
        if isinstance(c, cls): out.append(c)
        out += widgets(c, cls)
    return out

app = G.build_app(); app.root.geometry("+20+10")
# key dialog before setup is refused politely
app.addr.set(PUB); app.act["key"](); assert "Test it first" in app.status["text"]
app.act["test"](); pump(lambda: not app.busy); assert app.status["text"].startswith("Test passed"), app.status["text"]

# -- keytool: wrong wallet is refused, nothing saved
Path("config.json").write_text(Path("config.json").read_text().replace(PUB, F1))
rc, out = G.run_cmd([str(G.VPY), "easy_keytool.py", "--stdin"], stdin_text=SECRET + "\n")
assert rc == 1 and "DIFFERENT wallet" in out and SECRET not in out and not Path("keys/L1.json").exists(), out
Path("config.json").write_text(Path("config.json").read_text().replace(F1, PUB))
# bad key / bad file
rc, out = G.run_cmd([str(G.VPY), "easy_keytool.py", "--stdin"], stdin_text="not-a-key\n"); assert rc == 1 and "not a valid private key" in out
Path("bad.json").write_text("[1,2,3]"); rc, out = G.run_cmd([str(G.VPY), "easy_keytool.py", "--file", "bad.json"]); assert rc == 1 and "not a Solana keypair" in out
Path("bad.json").unlink()

# -- the dialog: hidden entry, wiped after save
app.root.after(300, lambda: None)
app.act["key"]()
dlg = app.key_dialog_win
ent = [e for e in widgets(dlg, tkinter.Entry)][0]
assert ent.cget("show") == "●"
ent.insert(0, SECRET); grab("easy-3-add-key-hidden.png")
save = [b for b in widgets(dlg, tkinter.Button) if b.cget("text") == "Save key"][0]
save.invoke(); app.root.update()
assert not dlg.winfo_exists() or ent.get() == "", "box wiped"
assert Path("keys/L1.json").exists(), "key file saved"
kf = json.loads(Path("keys/L1.json").read_text()); assert len(kf) == 64 and bytes(kf) == bytes(kp)
if os.name == "posix": assert stat.S_IMODE(Path("keys/L1.json").stat().st_mode) == 0o600
assert json.loads(Path("config.json").read_text())["longs"][0]["address"] == PUB
assert "Key saved" in app.status["text"] and SECRET not in app.status["text"]
app.refresh(); assert str(app.b_live["state"]) == "normal" and "saved" in app.key_msg["text"]
# saving again must refuse to overwrite
rc, out = G.run_cmd([str(G.VPY), "easy_keytool.py", "--stdin"], stdin_text=SECRET + "\n"); assert rc == 1 and "already saved" in out and SECRET not in out
# the address can't be swapped under a saved key
assert G.can_change_address(F1)[0] is False
# --file path with a keypair json (other folder is not needed: file route on a fresh copy)
# no key text anywhere in the logs/state we control
for f in list(Path(".").rglob("*")):
    if f.is_file() and ".venv" not in f.parts and f.name != "L1.json" and f.suffix in (".json", ".log", ".jsonl", ".txt", ".md", ""):
        try: assert SECRET not in f.read_text(errors="ignore"), f
        except UnicodeDecodeError: pass
print("key flow OK")

# -- Go live: cancel paths keep it OFF
def drive(actions):
    def go():
        dlg = app.live_dialog
        e = widgets(dlg, tkinter.Entry)[0]
        cont = [b for b in widgets(dlg, tkinter.Button) if b.cget("text") == "Continue"][0]
        actions(dlg, e, cont)
    app.root.after(400, go)
def wrong(dlg, e, cont):
    e.insert(0, "live"); app.root.update(); assert str(cont["state"]) == "disabled"; dlg.destroy()
drive(wrong); app.act["live"](); assert not G.live_on()
def typed_but_declined(dlg, e, cont):
    e.insert(0, "LIVE"); app.root.update(); assert str(cont["state"]) == "normal"; grab("easy-4-go-live-confirm.png")
    mb.askyesno = lambda *a, **k: False; cont.invoke()
    if dlg.winfo_exists(): dlg.destroy()
drive(typed_but_declined); app.act["live"](); assert not G.live_on() and "stays OFF" in app.status["text"]
# test not passed for this address -> refused (mark removed)
G.OK_MARK.unlink(); app.act["live"](); assert not G.live_on() and "Test it first" in app.status["text"]
app.act["test"]()  # re-run (fresh mark) -- key exists now; dry-run uses the key file only to read nothing live
pump(lambda: not app.busy)
if not G.test_passed(PUB):
    # a throwaway test vector is not a funded wallet; the dry-run may refuse it. Mark manually ONLY for this headless test.
    print("note: test run with throwaway key said:", app.status["text"][:160]); G.mark_test_ok(PUB)
# -- Go live: typed LIVE + second confirm
def typed_and_confirmed(dlg, e, cont):
    e.insert(0, "LIVE"); mb.askyesno = lambda *a, **k: True; cont.invoke()
drive(typed_and_confirmed); app.act["live"](); pump(lambda: not app.busy)
assert G.live_on() and "Live is ON" in app.status["text"] and "LIVE IS ON" in app.live_lbl["text"] and app.b_live["text"] == "Turn live OFF"
grab("easy-5-live-on.png")
# turn it off again
app.act["live"](); pump(lambda: not app.busy); assert not G.live_on() and "OFF again" in app.status["text"]
print("live flow OK")

# -- watch (scheduler disabled in tests) and the arg builder
G.NO_TASK = False; a = G.setup_args(PUB, True); assert "--no-task" not in a and "--no-key" in a and "--address" in a
G.NO_TASK = True; assert "--no-task" in G.setup_args(PUB, True)
assert [x for x in G.setup_args(PUB, False) if x == "--no-task"]

# -- control panel (starts local panel on 8765, then stop kills it)
app.act["panel"](); pump(lambda: not app.busy)
print("PANEL:", app.status["text"]); assert opened and opened[-1].endswith(":8765/"), opened
grab("easy-6-panel-opened.png")
mb.askyesno = lambda *a, **k: True
app.act["stop"](); pump(lambda: not app.busy)
print("STOP:", app.status["text"]); assert app.status["text"].startswith("Stopped. Live is OFF") and Path("keys/L1.json").exists(), "keys kept"
assert not G.live_on()
grab("easy-7-stopped.png")
print("ALL GUI FLOWS OK")
