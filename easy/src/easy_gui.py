#!/usr/bin/env python3
"""
Trinity Onion Easy: the click-through window. Read it before you trust it.

This window runs the SAME programs you can read in this folder (setup_onion.py, onion_runner.py, easy_keytool.py).
It never makes a key, never shows or logs a key, and never sends your key anywhere: a key you add is passed straight
to easy_keytool.py, which saves it in the 'keys' folder here (same as `onion_runner.py --import-key`). Live trading
is OFF until you click Go live, type LIVE and confirm a second time. Nothing is downloaded except pip packages.
"""
import json, os, queue, subprocess, sys, threading, time, webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIN = os.name == "nt"
VPY = HERE / (".venv/Scripts/python.exe" if WIN else ".venv/bin/python")
NOWIN = 0x08000000 if WIN else 0                       # CREATE_NO_WINDOW: no black console boxes
TASK = os.environ.get("TRINITY_TASK_NAME", "OnionRunner")
NO_TASK = bool(os.environ.get("TRINITY_EASY_NOTASK"))  # test switch: never touch the scheduler
SHORTCUT = "Trinity Onion"
PORT = 8765
OK_MARK = HERE / "state" / "easy_test_ok.json"

# plain-English text for each step of setup_onion.py (no jargon on screen)
STEP_TEXT = {1: "Checking this computer", 2: "Unpacking the files (each one is checked)", 3: "Installing", 4: "Installing", 5: "Checking the math",
             6: "Saving your wallet address", 7: "Checking the safety settings", 8: "Practice run (nothing is sent)",
             9: "Setting up the 5-minute check", 10: "Almost done", 11: "Almost done"}
LABEL_TEXT = {"Python 3.10 or newer": "This computer is ready", "Verify checksums, write files": "Files unpacked and checked",
              "Python environment (.venv)": "Installed what it needs", "Install packages (pip)": "Installed what it needs",
              "Math check": "Math self-check passed", "Wallet key": "Wallet address saved", "Config: live OFF": "Live trading is OFF (practice mode)",
              "Dry-run": "Practice run worked, nothing was sent", "Scheduled every 5 minutes": "Checks your wallet every 5 minutes",
              "Control Panel shortcut": "Control Panel shortcut", "Control Panel running": "Control Panel is open"}
GREEN, RED, GREY, AMBER, BLUE, INK, BG = "#1a7f37", "#cf222e", "#6e7781", "#9a6700", "#0969da", "#1f2328", "#f6f8fa"


# ------------------------------------------------------------------ plain logic (no window; unit-tested)
def valid_address(a):
    return isinstance(a, str) and 32 <= len(a) <= 44 and a.isalnum() and not any(c in a for c in "0OIl")


def looks_like_private_key(s):
    """A pasted private key is ~87-88 base58 characters (or a long list of numbers). The address box must never hold one."""
    s = (s or "").strip()
    return len(s) >= 60 or s.startswith("[")


def cfg_path():
    return HERE / "config.json"


def read_cfg():
    try:
        return json.loads(cfg_path().read_text(encoding="utf-8"))
    except Exception:
        return None


def cfg_address():
    c = read_cfg()
    try:
        a = c["longs"][0].get("address")
        return a if valid_address(a) else ""
    except Exception:
        return ""


def key_exists():
    c = read_cfg()
    try:
        return (HERE / c["longs"][0]["key_file"]).exists()
    except Exception:
        return (HERE / "keys" / "L1.json").exists()


def live_on():
    c = read_cfg()
    return bool(c and c.get("live"))


def test_passed(addr):
    try:
        return json.loads(OK_MARK.read_text(encoding="utf-8")).get("address") == addr and bool(addr)
    except Exception:
        return False


def mark_test_ok(addr):
    OK_MARK.parent.mkdir(exist_ok=True)
    OK_MARK.write_text(json.dumps({"address": addr, "at": time.strftime("%Y-%m-%d %H:%M:%S")}), encoding="utf-8")


def can_change_address(addr):
    """(ok, message). An address can't be swapped under a saved key; a different address needs a different wallet/folder."""
    cur = cfg_address()
    if cur and addr != cur and key_exists():
        return False, "A key for the wallet " + cur[:6] + "… is already saved here, so the address can't be changed."
    return True, ""


def apply_address(addr):
    """Write the address into config.json if it exists (before first setup, setup_onion.py --address does it)."""
    c = read_cfg()
    if c is None:
        return True
    ok, msg = can_change_address(addr)
    if not ok:
        return False
    if c["longs"][0].get("address") != addr:
        c["longs"][0]["address"] = addr
        cfg_path().write_text(json.dumps(c, indent=2) + "\n", encoding="utf-8")
        if OK_MARK.exists():
            OK_MARK.unlink()
    return True


def setup_args(addr, schedule):
    a = [str(VPY if VPY.exists() else sys.executable), "setup_onion.py", "--address", addr, "--no-key", "--no-panel", "--no-browser"]
    if not schedule or NO_TASK:
        a.append("--no-task")
    return a


def parse_setup_output(text):
    """The CHECKLIST block of setup_onion.py -> [(label, PASS|SKIP|FAIL)], plus the first FAIL message."""
    rows, fail_msg, prev = [], "", None
    for ln in text.splitlines():
        s = ln.strip()
        for st in ("PASS", "SKIP", "FAIL"):
            if ln.startswith("  " + st + " ") and "SETUP CHECKLIST" not in ln and len(ln) > 8 and ln[2:7].strip() == st:
                rows.append((ln[7:].strip(), st))
        if s.startswith("FAIL ") and not fail_msg:
            fail_msg = s[5:].strip()
    return rows, fail_msg


def friendly_rows(rows, hide=("Control Panel shortcut", "Control Panel running")):
    out = []
    for label, st in rows:
        if label in hide:
            continue
        txt = LABEL_TEXT.get(label, label)
        if label == "Wallet key" and st == "SKIP":
            txt = "Watch-only: it can look and practice, it can't trade (no key added)"
        if label == "Scheduled every 5 minutes" and st == "SKIP":
            continue
        item = (txt, {"PASS": "ok", "FAIL": "bad", "SKIP": "skip"}[st])
        if item not in out:
            out.append(item)
    return out


def latest_summary():
    try:
        p = json.loads((HERE / "packets" / "latest.json").read_text(encoding="utf-8"))
        return p
    except Exception:
        return {}


def go_live_allowed(typed, second_confirm):
    """Live needs the exact word LIVE AND a second yes. Anything else keeps it off."""
    return typed == "LIVE" and second_confirm is True


def env():
    e = dict(os.environ)
    e.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    return e


def run_cmd(args, stdin_text=None, timeout=1800):
    """Run a program with no window; returns (exit code, combined output). Key text, if any, only goes through stdin."""
    try:
        p = subprocess.run(args, cwd=str(HERE), input=stdin_text, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, creationflags=NOWIN, env=env(), stdin=None if stdin_text is not None else subprocess.DEVNULL)
        return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()
    except Exception as e:
        return 1, "could not run: " + type(e).__name__


def stream_cmd(args, on_line):
    """Same, but calls on_line(text) as lines arrive (for the progress bar)."""
    out = []
    try:
        p = subprocess.Popen(args, cwd=str(HERE), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                             encoding="utf-8", errors="replace", creationflags=NOWIN, env=env())
        for ln in p.stdout:
            out.append(ln.rstrip("\n"))
            on_line(ln.rstrip("\n"))
        p.wait()
        return p.returncode, "\n".join(out)
    except Exception as e:
        return 1, "could not run: " + type(e).__name__


def is_watching():
    if WIN:
        rc, _ = run_cmd(["schtasks", "/Query", "/TN", TASK], timeout=20)
        return rc == 0
    if (HERE / "state" / "loop.pid").exists():
        return True
    rc, out = run_cmd(["crontab", "-l"], timeout=10)
    return rc == 0 and str(HERE / "run_onion.sh") in out


# ------------------------------------------------------------------ the window
def build_app():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("Trinity Onion: Easy Setup")
    root.geometry("780x870")
    root.minsize(720, 700)
    root.configure(bg=BG)
    F = "Segoe UI" if WIN else "DejaVu Sans"
    f_big, f_mid, f_small, f_h = (F, 13, "bold"), (F, 11), (F, 10), (F, 20, "bold")
    A = type("App", (), {})()
    A.root, A.busy, A.q = root, False, queue.Queue()
    A.addr = tk.StringVar(value=cfg_address())
    A.rows = []

    def card(parent, title):
        fr = tk.Frame(parent, bg="white", highlightbackground="#d0d7de", highlightthickness=1)
        fr.pack(fill="x", padx=18, pady=4)
        tk.Label(fr, text=title, bg="white", fg=INK, font=(F, 12, "bold"), anchor="w").pack(fill="x", padx=14, pady=(6, 1))
        return fr

    foot = tk.Frame(root, bg=BG)
    foot.pack(side="bottom", fill="x", padx=18, pady=(2, 10))
    tk.Button(foot, text="Open my folder", font=f_small, command=lambda: open_folder()).pack(side="left")
    tk.Button(foot, text="Show details", font=f_small, command=lambda: toggle_details()).pack(side="left", padx=8)
    A.b_stop = tk.Button(foot, text="Stop / Uninstall", font=f_small, fg=RED, command=lambda: act_stop())
    A.b_stop.pack(side="right")
    tk.Label(root, text="Trinity Onion", bg=BG, fg=INK, font=f_h).pack(anchor="w", padx=20, pady=(8, 0))
    tk.Label(root, text="Watches your wallet and practices the ladder trades. It only trades for real if you say so.",
             bg=BG, fg=GREY, font=f_mid, anchor="w", justify="left", wraplength=700).pack(fill="x", padx=20)
    A.live_lbl = tk.Label(root, text="", font=(F, 12, "bold"), bg=BG, anchor="w")
    A.live_lbl.pack(fill="x", padx=20, pady=(2, 0))

    # 1. address
    c1 = card(root, "1.  Your wallet address")
    tk.Label(c1, text="Paste the PUBLIC address of a fresh Solana wallet (safe to share). Never paste a secret key here.",
             bg="white", fg=GREY, font=f_small, anchor="w", justify="left", wraplength=690).pack(fill="x", padx=14)
    row = tk.Frame(c1, bg="white")
    row.pack(fill="x", padx=14, pady=3)
    A.entry = tk.Entry(row, textvariable=A.addr, font=("Consolas" if WIN else "DejaVu Sans Mono", 12), relief="solid", bd=1)
    A.entry.pack(side="left", fill="x", expand=True, ipady=4)
    tk.Button(row, text="Paste", font=f_mid, command=lambda: paste(), width=8).pack(side="left", padx=(8, 0))
    A.addr_msg = tk.Label(c1, text="", bg="white", font=f_small, anchor="w", justify="left", wraplength=690)
    A.addr_msg.pack(fill="x", padx=14, pady=(0, 4))

    # 2. key
    c2 = card(root, "2.  Add my key so it can trade   (optional)")
    tk.Label(c2, text="Skip this to just watch and practice. A key is saved only on this computer and never leaves it. Use a brand-new wallet with a few dollars.",
             bg="white", fg=GREY, font=f_small, anchor="w", justify="left", wraplength=690).pack(fill="x", padx=14)
    row = tk.Frame(c2, bg="white")
    row.pack(fill="x", padx=14, pady=5)
    A.key_btn = tk.Button(row, text="Add my key so it can trade", font=f_mid, command=lambda: key_dialog())
    A.key_btn.pack(side="left")
    A.key_msg = tk.Label(row, text="", bg="white", font=f_small, anchor="w")
    A.key_msg.pack(side="left", padx=12)

    # 3. big buttons
    c3 = card(root, "3.  Go")
    grid = tk.Frame(c3, bg="white")
    grid.pack(fill="x", padx=14, pady=2)

    def big(text, color, cmd, col, r):
        b = tk.Button(grid, text=text, font=f_big, bg=color, fg="white", activebackground=color, activeforeground="white", relief="flat",
                      disabledforeground="#eaeef2", command=cmd, height=1, pady=10, cursor="hand2")
        b.grid(row=r, column=col, sticky="nsew", padx=5, pady=5)
        grid.columnconfigure(col, weight=1)
        return b

    A.b_test = big("Test it", BLUE, lambda: act_test(), 0, 0)
    A.b_watch = big("Start watching", "#1a7f37", lambda: act_watch(), 1, 0)
    A.b_live = big("Go live", "#bc4c00", lambda: act_live(), 0, 1)
    A.b_panel = big("Open Control Panel", "#6639ba", lambda: act_panel(), 1, 1)
    tk.Label(c3, text="Test it: math check + one practice run.   Start watching: repeats it every 5 minutes.   Go live: needs a key.",
             bg="white", fg=GREY, font=f_small, anchor="w", justify="left", wraplength=690).pack(fill="x", padx=14, pady=(0, 6))

    # status
    c4 = card(root, "What is happening")
    A.bar = ttk.Progressbar(c4, mode="determinate", maximum=11)
    A.bar.pack(fill="x", padx=14, pady=(2, 2))
    A.status = tk.Label(c4, text="Ready. Paste your address, then click Test it.", bg="white", fg=INK, font=f_mid, anchor="w", justify="left", wraplength=690)
    A.status.pack(fill="x", padx=14)
    A.list = tk.Frame(c4, bg="white")
    A.list.pack(fill="x", padx=14, pady=(2, 4))
    A.watch_lbl = tk.Label(c4, text="", bg="white", fg=GREY, font=f_small, anchor="w", justify="left", wraplength=690)
    A.watch_lbl.pack(fill="x", padx=14, pady=(0, 2))
    A.last_lbl = tk.Label(c4, text="", bg="white", fg=GREY, font=f_small, anchor="w", justify="left", wraplength=690)
    A.last_lbl.pack(fill="x", padx=14, pady=(0, 6))

    A.details = tk.Text(root, height=8, font=("Consolas" if WIN else "DejaVu Sans Mono", 9), bg="#0d1117", fg="#c9d1d9", state="disabled", wrap="word")
    A.details_on = False

    # ---- helpers
    def set_status(text, color=INK):
        A.status.config(text=text, fg=color)

    def show_rows(rows):
        for w in A.list.winfo_children():
            w.destroy()
        A.list.columnconfigure(0, weight=1)
        A.list.columnconfigure(1, weight=1)
        for n, (txt, kind) in enumerate(rows):
            mark, col = {"ok": ("✓", GREEN), "bad": ("✗", RED), "skip": ("–", GREY)}[kind]
            r = tk.Frame(A.list, bg="white")
            r.grid(row=n // 2, column=n % 2, sticky="w", padx=(0, 10))
            tk.Label(r, text=mark, fg=col, bg="white", font=(F, 11, "bold"), width=2).pack(side="left")
            tk.Label(r, text=txt, fg=col if kind != "skip" else GREY, bg="white", font=f_small, anchor="w", wraplength=330, justify="left").pack(side="left")
        A.rows = rows

    def center(dlg):
        dlg.update_idletasks()
        w, h = dlg.winfo_width(), dlg.winfo_height()
        x = root.winfo_rootx() + max(0, (root.winfo_width() - w) // 2)
        y = root.winfo_rooty() + max(0, (root.winfo_height() - h) // 3)
        dlg.geometry(f"+{x}+{y}")

    def detail(text):
        A.details.config(state="normal")
        A.details.insert("end", text + "\n")
        A.details.see("end")
        A.details.config(state="disabled")

    def toggle_details():
        A.details_on = not A.details_on
        if A.details_on:
            A.details.pack(fill="both", padx=18, pady=(0, 10))
        else:
            A.details.pack_forget()

    def open_folder():
        try:
            if WIN:
                os.startfile(str(HERE))
            else:
                subprocess.Popen(["xdg-open", str(HERE)])
        except Exception:
            set_status("Your files are in: " + str(HERE))

    def check_addr(*_):
        v = A.addr.get().strip()
        if looks_like_private_key(v):
            A.addr.set("")
            A.addr_msg.config(text="✗  That looked like a SECRET key, so it was erased. Never paste a secret key here. Paste the public address.", fg=RED)
        elif not v:
            A.addr_msg.config(text="", fg=GREY)
        elif valid_address(v):
            A.addr_msg.config(text="✓  Looks like a valid address", fg=GREEN)
        else:
            A.addr_msg.config(text="✗  That doesn't look like a Solana address yet (it is 32 to 44 letters and numbers)", fg=RED)
        refresh_buttons()

    def paste():
        try:
            A.addr.set(root.clipboard_get().strip())
        except Exception:
            set_status("Nothing to paste. Copy your address first.", AMBER)

    def refresh_buttons(*_):
        v = A.addr.get().strip()
        good = valid_address(v)
        busy = A.busy
        def setb(b, enabled, color, text=None):
            b.config(state="normal" if enabled else "disabled", bg=color if enabled else "#afb8c1", activebackground=color,
                     **({"text": text} if text else {}))
        setb(A.b_test, good and not busy, BLUE)
        setb(A.b_watch, good and not busy, GREEN)
        setb(A.b_panel, not busy and bool(read_cfg()), "#6639ba")
        A.key_btn.config(state="normal" if not busy else "disabled")
        A.b_stop.config(state="normal" if not busy else "disabled")
        haskey, lv = key_exists(), live_on()
        setb(A.b_live, haskey and not busy, GREEN if lv else "#bc4c00", "Turn live OFF" if lv else "Go live")
        if haskey:
            A.key_msg.config(text="✓  A key is saved on this computer", fg=GREEN)
        else:
            A.key_msg.config(text="No key yet: watch-only (it can practice, not trade)", fg=GREY)
        if lv:
            A.live_lbl.config(text="●  LIVE IS ON: it can trade real money from your wallet", fg=RED)
        else:
            A.live_lbl.config(text="●  LIVE IS OFF: practice only, nothing is traded", fg=GREEN)
        p = latest_summary()
        if p.get("ts_local"):
            A.last_lbl.config(text=f"Last check: {p.get('ts_local')}  ({p.get('mode', '?')}, price {p.get('price', '?')})")

    A.addr.trace_add("write", check_addr)

    def refresh_watch():
        def work():
            w = is_watching()
            A.q.put(("watch", w))
        threading.Thread(target=work, daemon=True).start()

    def start_job(label, fn):
        if A.busy:
            return
        A.busy = True
        refresh_buttons()
        A.bar.config(value=0)
        set_status(label + "…", BLUE)
        threading.Thread(target=lambda: A.q.put(("done", fn())), daemon=True).start()

    def poll():
        try:
            while True:
                kind, val = A.q.get_nowait()
                if kind == "line":
                    detail(val)
                    s = val.strip()
                    if s.startswith("[") and "/" in s[:6]:
                        try:
                            n = int(s[1:s.index("/")])
                            A.bar.config(value=n)
                            set_status(STEP_TEXT.get(n, "Working") + "… (step %d of 11)" % n, BLUE)
                        except ValueError:
                            pass
                elif kind == "watch":
                    A.watch_lbl.config(text=("✓  Watching: it checks your wallet every 5 minutes while this computer is on and you are signed in."
                                             if val else "Not watching yet. Click Start watching to check every 5 minutes."),
                                       fg=GREEN if val else GREY)
                elif kind == "done":
                    A.busy = False
                    val()
                    refresh_buttons()
                    refresh_watch()
        except queue.Empty:
            pass
        root.after(120, poll)

    # ---- actions
    def run_setup(schedule):
        addr = A.addr.get().strip()
        ok, msg = can_change_address(addr)
        if not ok:
            set_status(msg, RED)
            return
        apply_address(addr)

        def work():
            rc, out = stream_cmd(setup_args(addr, schedule), lambda ln: A.q.put(("line", ln)))
            rows, fail_msg = parse_setup_output(out)

            def finish():
                show_rows(friendly_rows(rows))
                if rc == 0 and not any(s == "FAIL" for _, s in rows):
                    A.bar.config(value=11)
                    pk = latest_summary()
                    mark_test_ok(addr)
                    price = pk.get("price")
                    if schedule:
                        set_status("All good. It is now watching your wallet every 5 minutes. Live is still OFF." + (f"  Price now: {price}" if price else ""), GREEN)
                    else:
                        set_status("Test passed. Nothing was sent." + (f"  Price now: {price}." if price else "") + "  Next: Start watching.", GREEN)
                    if not key_exists():
                        set_status(A.status.cget("text") + "  (Add a key only if you want it to trade.)", GREEN)
                else:
                    set_status("Something went wrong: " + (fail_msg.split("\n")[0][:200] or "see Show details") + "   Fix that, then click again. Nothing was traded.", RED)
                    if not A.details_on:
                        toggle_details()
            return finish
        return work

    def act_test():
        w = run_setup(False)
        if w:
            start_job("Testing", w)

    def act_watch():
        w = run_setup(True)
        if w:
            start_job("Starting", w)

    def act_panel():
        def work():
            msgs = []
            if not (HERE / "tcp" / "tcp_server.py").exists():
                rc, out = run_cmd([str(VPY), "setup_panel.py"])
                if rc != 0:
                    return lambda: set_status("Could not unpack the Control Panel: " + out.splitlines()[-1][:160], RED)
            rc, out = run_cmd([str(VPY), "setup_onion.py", "--panel", "--no-browser"])
            rows, fail_msg = parse_setup_output(out)

            def finish():
                if rc == 0:
                    webbrowser.open(f"http://127.0.0.1:{PORT}/")
                    set_status("The Control Panel is open in your web browser (it only runs on this computer).", GREEN)
                else:
                    set_status("The Control Panel did not start: " + (fail_msg or "see Show details"), RED)
                detail(out)
            return finish
        start_job("Opening the Control Panel", work)

    def act_live():
        if live_on():
            def work():
                rc, out = run_cmd([str(VPY), "onion_runner.py", "--set-live", "off"])
                def fin():
                    show_rows([])
                    set_status("Live is OFF again. Practice only." if rc == 0 else "Could not turn live off: " + out[-120:], GREEN if rc == 0 else RED)
                return fin
            start_job("Turning live off", work)
            return
        if not key_exists():
            set_status("Go live needs a key. Click 'Add my key so it can trade' first.", AMBER)
            return
        addr = cfg_address()
        if not test_passed(addr):
            set_status("Please click Test it first. Live only unlocks after a passing practice run for this wallet.", AMBER)
            return
        typed, second = ask_live()
        if not go_live_allowed(typed, second):
            set_status("Live stays OFF.", GREY)
            return

        def work():
            rc, out = run_cmd([str(VPY), "onion_runner.py", "--set-live", "on", "--yes"])   # LIVE was typed here in the window, then confirmed twice

            def finish():
                show_rows([])
                set_status("Live is ON. The 5-minute check can now trade real money with this wallet (click Start watching if it isn't running). "
                           "Turn live off any time with the same button." if rc == 0 else "Could not turn live on: " + out[-120:], AMBER if rc == 0 else RED)
            return finish
        start_job("Turning live on", work)

    def ask_live():
        dlg = tk.Toplevel(root)
        dlg.title("Go live?")
        dlg.configure(bg="white")
        dlg.transient(root)
        dlg.geometry("560x330")
        res = {"typed": "", "second": False}
        tk.Label(dlg, text="Turn on LIVE trading?", font=(F, 16, "bold"), bg="white", fg=RED).pack(anchor="w", padx=18, pady=(14, 4))
        tk.Label(dlg, text="Live means the runner will make REAL swaps with the money in your wallet, by itself, every 5 minutes. You can lose money. "
                           "Use only a few dollars you can afford to lose. You can turn it off any time.\n\nTo continue, type the word LIVE below.",
                 font=f_mid, bg="white", justify="left", wraplength=520, anchor="w").pack(fill="x", padx=18)
        v = tk.StringVar()
        e = tk.Entry(dlg, textvariable=v, font=(F, 14, "bold"), width=12, justify="center", relief="solid", bd=1)
        e.pack(pady=10, ipady=4)
        go = tk.Button(dlg, text="Continue", font=f_big, bg=RED, fg="white", state="disabled", relief="flat", width=14)
        go.pack(pady=4)
        tk.Button(dlg, text="Cancel (stay in practice mode)", font=f_small, command=dlg.destroy).pack()
        v.trace_add("write", lambda *_: go.config(state="normal" if v.get() == "LIVE" else "disabled"))

        def cont():
            if v.get() != "LIVE":
                return
            if messagebox.askyesno("Are you really sure?", "Last check. Turn on LIVE trading with real money?", default="no", icon="warning", parent=dlg):
                res.update(typed="LIVE", second=True)
                dlg.destroy()
        go.config(command=cont)
        center(dlg)
        dlg.grab_set()
        e.focus_set()
        A.live_dialog = dlg
        root.wait_window(dlg)
        return res["typed"], res["second"]

    def key_dialog():
        if not read_cfg():
            set_status("Click Test it first (it sets things up), then add your key.", AMBER)
            return
        addr = A.addr.get().strip()
        if not valid_address(addr):
            set_status("Paste your wallet address first, so we can check the key belongs to it.", AMBER)
            return
        dlg = tk.Toplevel(root)
        dlg.title("Add my key")
        dlg.configure(bg="white")
        dlg.transient(root)
        dlg.geometry("560x400")
        A.key_dialog_win = dlg
        tk.Label(dlg, text="Add my key", font=(F, 16, "bold"), bg="white").pack(anchor="w", padx=18, pady=(14, 4))
        tk.Label(dlg, text="The key is saved only on this computer and checked against the address you pasted. It is never shown, never printed and "
                           "never sent anywhere. Use a NEW wallet with a few dollars.", font=f_small, fg=GREY, bg="white", justify="left",
                 wraplength=520, anchor="w").pack(fill="x", padx=18)
        tk.Label(dlg, text="Paste your private key (hidden):", font=f_mid, bg="white").pack(anchor="w", padx=18, pady=(12, 2))
        kv = tk.StringVar()
        ke = tk.Entry(dlg, textvariable=kv, show="●", font=(F, 12), relief="solid", bd=1, width=48)
        ke.pack(padx=18, ipady=5, anchor="w")
        msg = tk.Label(dlg, text="", bg="white", font=f_small, wraplength=520, justify="left", anchor="w")
        msg.pack(fill="x", padx=18, pady=8)

        def finish(rc, out):
            kv.set("")                                     # wipe the box either way
            if rc == 0 and out.startswith("SAVED "):
                dlg.destroy()
                set_status("Key saved on this computer for " + out[6:].strip()[:8] + "…  Live is still OFF.", GREEN)
                refresh_buttons()
            else:
                msg.config(text="✗  " + (out.replace("ERROR: ", "") or "could not save the key"), fg=RED)

        def save_text():
            text = kv.get().strip()
            if not text:
                msg.config(text="Paste the key first.", fg=AMBER)
                return
            rc, out = run_cmd([str(VPY), "easy_keytool.py", "--stdin"], stdin_text=text + "\n", timeout=120)
            text = None
            finish(rc, out.splitlines()[-1] if out else "")

        def pick_file():
            p = filedialog.askopenfilename(parent=dlg, title="Choose your keypair file (.json)", filetypes=[("Keypair file", "*.json"), ("All files", "*.*")])
            if p:
                rc, out = run_cmd([str(VPY), "easy_keytool.py", "--file", p], timeout=120)
                finish(rc, out.splitlines()[-1] if out else "")
        row = tk.Frame(dlg, bg="white")
        row.pack(fill="x", padx=18, pady=4)
        tk.Button(row, text="Save key", font=f_big, bg=GREEN, fg="white", relief="flat", width=12, command=save_text).pack(side="left")
        tk.Button(row, text="Choose a key file…", font=f_mid, command=pick_file).pack(side="left", padx=10)
        tk.Button(row, text="Cancel", font=f_mid, command=dlg.destroy).pack(side="right")
        center(dlg)
        dlg.grab_set()
        ke.focus_set()

    def act_stop():
        if not messagebox.askyesno("Stop / Uninstall", "This will:\n  •  turn live trading OFF\n  •  stop the 5-minute check\n  •  remove the shortcuts\n\n"
                                   "Your files and your key stay on this computer (to erase the key too, delete the 'keys' folder yourself).\n\nContinue?",
                                   default="no", parent=root):
            return

        def work():
            if read_cfg():
                run_cmd([str(VPY), "onion_runner.py", "--set-live", "off"])
            rc, out = run_cmd([str(VPY), "setup_onion.py", "--uninstall"] + (["--task-name", TASK] if TASK != "OnionRunner" else []))
            if WIN:
                run_cmd(["powershell", "-NoProfile", "-Command",
                         "$f=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Trinity Onion.lnk'; if(Test-Path $f){Remove-Item $f -Force}"], timeout=60)

            def finish():
                detail(out)
                set_status("Stopped. Live is OFF, the 5-minute check and the shortcuts are removed. Your files and key are still in " + str(HERE) + ".", GREEN if rc == 0 else RED)
                show_rows([("Live trading is OFF", "ok"), ("5-minute check stopped", "ok" if rc == 0 else "bad")])
            return finish
        start_job("Stopping", work)

    A.act = dict(test=act_test, watch=act_watch, live=act_live, panel=act_panel, stop=act_stop, paste=paste, key=key_dialog)
    A.refresh, A.set_status, A.show_rows, A.ask_live = refresh_buttons, set_status, show_rows, ask_live
    check_addr()
    refresh_buttons()
    refresh_watch()
    root.after(120, poll)
    root.protocol("WM_DELETE_WINDOW", lambda: root.destroy())
    return A


def main():
    try:
        if "--check" in sys.argv:             # self-check used by the launcher: open the window for a moment, then close it
            a = build_app()
            a.root.after(300, a.root.destroy)
            a.root.mainloop()
            print("gui-check OK")
            return
        a = build_app()
        a.root.mainloop()
    except Exception:
        import traceback
        (HERE / "gui_error.log").write_text(traceback.format_exc(), encoding="utf-8")
        try:
            from tkinter import messagebox
            messagebox.showerror("Trinity Onion", "The window could not open. Details were saved in:\n" + str(HERE / "gui_error.log"))
        except Exception:
            pass
        sys.exit(1)


if __name__ == "__main__":
    main()
