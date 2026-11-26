#!/usr/bin/env python3
"""
Trinity Onion Runner one-step setup wizard (plain-text installer). Read it before you run it.
Run:  python setup_onion.py   (Mac/Linux: python3 setup_onion.py)

Steps (PASS / SKIP / FAIL for each; it stops at the first FAIL): check Python 3.10+, check a checksum of every
file at the bottom and only then write them, make .venv, pip install, math check, hidden prompt for your NEW
wallet's key (Enter skips), confirm live is OFF, one dry-run, schedule every 5 minutes (Task Scheduler or
cron, or a background loop if cron is missing), then the control panel shortcut and launch (Windows, if the panel is installed).

Live trading stays OFF. Existing files are never overwritten (--force replaces code files, never config.json
or keys). The key is typed into a hidden prompt owned by onion_runner.py, saved only in keys/ here, and never
printed or logged. Nothing is downloaded except pip packages. Re-running is safe (it repairs what is missing).
Options: --address PUBLIC_ADDRESS --no-key --no-task --no-panel --no-browser --panel --force --port N --task-name NAME --shortcut-name NAME
         --auto (unattended: requires --address, implies --no-key --no-panel --no-browser; live stays OFF; schedules watch-only)
         --uninstall (removes the task, shortcut and running panel; keeps your files and keys)
"""
import hashlib, json, os, shlex, socket, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIN = os.name == "nt"
ARGV = sys.argv[1:]
VPY = HERE / (".venv/Scripts/python.exe" if WIN else ".venv/bin/python")
RESULTS = []


def opt(name, default):
    return ARGV[ARGV.index(name) + 1] if name in ARGV and ARGV.index(name) + 1 < len(ARGV) else default


TASK = opt("--task-name", "OnionRunner")
LNK = opt("--shortcut-name", "Trinity Control Panel")
PORT = int(opt("--port", "8765"))
TOTAL = 11


def say(n, label):
    print(f"\n[{n:>2}/{TOTAL}] {label}", flush=True)


def ok(label, msg=""):
    RESULTS.append((label, "PASS"))
    print("       PASS " + msg, flush=True)


def skip(label, msg):
    RESULTS.append((label, "SKIP"))
    print("       SKIP " + msg, flush=True)


def fail(label, msg):
    RESULTS.append((label, "FAIL"))
    print("       FAIL " + msg)
    summary()
    print("\nSTOPPED at the first failure, so nothing after it ran. Fix the problem above, then run this wizard again."
          "\nIt is safe to re-run: it never overwrites your files or keys.")
    sys.exit(1)


def summary():
    print("\n" + "=" * 60 + "\nSETUP CHECKLIST")
    for label, st in RESULTS:
        print(f"  {st:<5} {label}")
    print("=" * 60)


def run(cmd, timeout=900, env=None):
    p = subprocess.run(cmd, cwd=str(HERE), capture_output=True, text=True, timeout=timeout, env=env)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def tail(text, n=12):
    return "\n".join("         " + x for x in text.splitlines()[-n:])


def ps(script, **env):
    e = dict(os.environ)
    e.update({k: str(v) for k, v in env.items()})
    return run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], timeout=120, env=e)


def listening(port):
    s = socket.socket()
    s.settimeout(0.7)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def load_cfg():
    return json.loads((HERE / "config.json").read_text(encoding="utf-8"))


def save_cfg(cfg):
    (HERE / "config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def valid_address(a):
    return isinstance(a, str) and 32 <= len(a) <= 44 and a.isalnum() and not any(c in a for c in "0OIl")


# ------------------------------------------------------------------ 2: checksum-verify, then write
def unpack(force):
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
            return None, "refusing unsafe file name: " + name
    if bad:
        return None, ("NOTHING WAS WRITTEN. These files did not match their checksum: " + ", ".join(bad) +
                      "\n         The copy/paste lost or changed something. Copy the whole code block again, paste it over this file and save.")
    wrote, kept = 0, 0
    for name, f in files.items():
        path = HERE / name
        if path.exists() and (not force or name == "config.json"):
            kept += 1
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "\n".join(f["lines"]).strip("\n") + "\n"
        with open(path, "w", encoding="utf-8", newline="\r\n" if name.endswith(".cmd") else "\n") as out:
            out.write(text)
        if name.endswith(".sh"):
            path.chmod(0o755)
        wrote += 1
    return (wrote, kept), None


# ------------------------------------------------------------------ uninstall
def uninstall():
    print("Uninstall: removing the scheduled task, the Desktop shortcut and the running panel. Your files and keys stay.")
    if WIN:
        rc, out = ps("$t=Get-ScheduledTask -TaskName $env:ONION_TASK -ErrorAction SilentlyContinue; if($t){Unregister-ScheduledTask -TaskName $env:ONION_TASK -Confirm:$false; 'removed task'}else{'no such task'}", ONION_TASK=TASK)
        print("  task " + TASK + ": " + out)
        rc, out = ps("$f=Join-Path ([Environment]::GetFolderPath('Desktop')) ($env:ONION_LNK+'.lnk'); if(Test-Path $f){Remove-Item $f -Force; 'removed '+$f}else{'no shortcut'}", ONION_LNK=LNK)
        print("  shortcut: " + out)
        rc, out = ps("$c=Get-NetTCPConnection -LocalPort ([int]$env:ONION_PORT) -State Listen -ErrorAction SilentlyContinue; if(-not $c){'panel not running'}else{foreach($x in $c){$p=Get-CimInstance Win32_Process -Filter ('ProcessId='+$x.OwningProcess); if($p.CommandLine -like '*tcp_server.py*'){Stop-Process -Id $x.OwningProcess -Force; 'stopped panel'}else{'port busy with something else; left alone'}}}", ONION_PORT=PORT)
        print("  panel: " + out)
    else:
        rc, cur = run(["crontab", "-l"]) if shutil_which("crontab") else (1, "")
        keep = [x for x in cur.splitlines() if str(HERE / "run_onion.sh") not in x] if rc == 0 else []
        if shutil_which("crontab") and rc == 0:
            subprocess.run(["crontab", "-"], input="\n".join(keep) + ("\n" if keep else ""), text=True)
            print("  cron: removed the run_onion.sh line (if any)")
        else:
            print("  cron: nothing to remove")
        stop_loop()
        n = 0
        for d in Path("/proc").glob("[0-9]*") if Path("/proc").exists() else []:
            try:
                cl = (d / "cmdline").read_bytes().split(b"\0")
                if any(x.endswith(b"tcp_server.py") for x in cl) and os.readlink(d / "cwd") == str(HERE) and (str(PORT).encode() in cl or (PORT == 8765 and b"--port" not in cl)):
                    os.kill(int(d.name), 15)
                    n += 1
            except OSError:
                pass
        print("  panel: " + (f"stopped {n}" if n else "not running (or stop it with Ctrl+C in its window)"))
    keys = list((HERE / "keys").glob("*.json")) if (HERE / "keys").exists() else []
    if keys and sys.stdin.isatty():
        try:
            answer = input(f"\nYou have {len(keys)} key file(s) in {HERE / 'keys'}. Type DELETE KEY to delete them too, or press Enter to keep them: ").strip()
        except (EOFError, KeyboardInterrupt):
            answer = ""   # no keyboard / end of input counts as Enter: keep the keys
        if answer == "DELETE KEY":
            for k in keys:
                k.unlink()
            print("  key files deleted")
        else:
            print("  key files kept")
    elif keys:
        print("  key files kept (only an interactive typed confirmation deletes them)")
    print("Done. The folder " + str(HERE) + " is untouched. Delete it yourself if you want it gone.")


def shutil_which(x):
    import shutil
    return shutil.which(x)


def loop_pid():
    try:
        pid = int((HERE / "state" / "loop.pid").read_text().strip())
        os.kill(pid, 0)
        if Path("/proc").exists() and os.readlink("/proc/%d/cwd" % pid) != str(HERE):
            return None
        return pid
    except (OSError, ValueError):
        return None


def stop_loop():
    pid = loop_pid()
    if pid:
        try:
            os.killpg(pid, 15)
        except OSError:
            try:
                os.kill(pid, 15)
            except OSError:
                pass
        time.sleep(0.5)
        try:
            os.killpg(pid, 9)
        except OSError:
            try:
                os.kill(pid, 9)
            except OSError:
                pass
    for d in Path("/proc").glob("[0-9]*") if Path("/proc").exists() else []:
        try:
            cl = (d / "cmdline").read_bytes()
            if os.readlink(d / "cwd") == str(HERE) and (b"run_onion.sh" in cl or b"onion_runner.py" in cl) and b"setup_onion.py" not in cl and b"tcp_server.py" not in cl:
                os.kill(int(d.name), 15)
        except OSError:
            pass
    pf = HERE / "state" / "loop.pid"
    if pf.exists():
        pf.unlink()
    print("  loop: " + (f"stopped pid {pid}" if pid else "not running"))


# ------------------------------------------------------------------ the wizard
def panel_steps(wallet_ready):
    L = "Control Panel shortcut"
    say(10, "Desktop shortcut for the Trinity Control Panel")
    have = (HERE / "tcp" / "tcp_server.py").exists()
    if not have:
        skip(L, "the control panel is not installed yet (it is the optional Part 2 paste). Run this wizard again after installing it.")
    elif not WIN:
        skip(L, "desktop shortcuts are Windows only. Start the panel with ./tcp_start.sh")
    else:
        extra = f"; $l.Arguments='--port {PORT}'" if PORT != 8765 else ""
        rc, out = ps("$d=[Environment]::GetFolderPath('Desktop'); $f=Join-Path $d ($env:ONION_LNK+'.lnk'); $l=(New-Object -ComObject WScript.Shell).CreateShortcut($f); "
                     "$l.TargetPath=Join-Path $env:ONION_DIR 'tcp_start.cmd'; $l.WorkingDirectory=$env:ONION_DIR; $l.WindowStyle=7" + extra + "; $l.Save(); $f",
                     ONION_LNK=LNK, ONION_DIR=HERE)
        if rc != 0 or not out or not Path(out.splitlines()[-1]).exists():
            fail(L, "could not create the shortcut:\n" + tail(out))
        ok(L, out.splitlines()[-1])
    L = "Control Panel running"
    say(11, "Start the Trinity Control Panel")
    url = f"http://127.0.0.1:{PORT}/"
    if not have:
        skip(L, "panel not installed")
    elif "--no-panel" in ARGV:
        skip(L, "--no-panel")
    elif not WIN and "--panel" not in ARGV:
        skip(L, "not started on Mac/Linux by default (it is local-only). Start it with ./tcp_start.sh, or re-run with --panel")
    elif listening(PORT):
        ok(L, "already running at " + url)
    else:
        args = ["--port", str(PORT)] + (["--no-browser"] if "--no-browser" in ARGV else []) + ([] if wallet_ready else ["--demo"])
        kw = dict(cwd=str(HERE), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        if WIN:
            subprocess.Popen(["cmd", "/c", "tcp_start.cmd"] + args, creationflags=0x08000000, **kw)
        else:
            subprocess.Popen(["./tcp_start.sh", "--no-browser"] + [a for a in args if a != "--no-browser"], start_new_session=True, **kw)
        for _ in range(30):
            if listening(PORT):
                break
            time.sleep(0.5)
        if not listening(PORT):
            fail(L, f"the panel did not start on port {PORT}. Try it by hand to see the error:  tcp_start.cmd --port {PORT}")
        ok(L, url + ("" if wallet_ready else "   (SAMPLE data: no wallet yet)"))


def main():
    if "--uninstall" in ARGV:
        return uninstall()
    if "--auto" in ARGV:
        if not opt("--address", None):
            print("usage: python setup_onion.py --auto --address YOUR_PUBLIC_ADDRESS")
            print("Live trading stays OFF. Nothing is sent. The key is added later with:  python easy_keytool.py --import")
            sys.exit(2)
        for flag in ("--no-key", "--no-panel", "--no-browser"):
            if flag not in ARGV:
                ARGV.append(flag)
    wallet_ready = True
    print("Trinity Onion Runner setup wizard | folder: " + str(HERE) + "\nLive trading stays OFF. Nothing is sent. Re-running is safe.")
    if "--panel" in ARGV:
        cfg = load_cfg() if (HERE / "config.json").exists() else {}
        wallet_ready = bool(cfg.get("longs")) and valid_address(cfg["longs"][0].get("address"))
        panel_steps(wallet_ready)
        summary()
        return

    L = "Python 3.10 or newer"
    say(1, "Check Python")
    if sys.version_info < (3, 10):
        fail(L, f"this is Python {sys.version.split()[0]}; you need 3.10 or newer. Install it from python.org (tick Add python.exe to PATH).")
    ok(L, "Python " + sys.version.split()[0])

    L = "Verify checksums, write files"
    say(2, "Check the checksum of every file in this installer, then write them")
    res, err = unpack("--force" in ARGV)
    if err:
        fail(L, err)
    ok(L, f"{res[0]} written, {res[1]} already there (kept)")

    L = "Python environment (.venv)"
    say(3, "Create the private Python environment")
    if VPY.exists():
        ok(L, "already exists")
    else:
        rc, out = run([sys.executable, "-m", "venv", ".venv"])
        if rc != 0 or not VPY.exists():
            hint = "\n         On Debian/Ubuntu install it first:  sudo apt install python3-venv" if not WIN else ""
            fail(L, "could not create .venv:\n" + tail(out) + hint)
        ok(L)

    L = "Install packages (pip)"
    say(4, "Install httpx, solders, tzdata and pillow with pip (about a minute)")
    rc, out = run([str(VPY), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", "requirements.txt"])
    if rc != 0:
        fail(L, "pip failed:\n" + tail(out) + "\n         Check your internet connection, then run the wizard again.")
    ok(L)

    L = "Math check"
    say(5, "Run the offline math check")
    rc, out = run([str(VPY), "onion_runner.py", "--math-test"])
    if rc != 0 or "math-test OK" not in out:
        fail(L, "math-test failed:\n" + tail(out))
    ok(L, "math-test OK")

    L = "Wallet key"
    say(6, "Wallet: import your NEW wallet's private key (hidden; saved only on this computer)")
    cfg = load_cfg()
    l1 = cfg["longs"][0]
    cmd_later = str(VPY.relative_to(HERE)) + " onion_runner.py --import-key " + l1["name"]
    given = opt("--address", None)
    if given and not valid_address(l1.get("address")):
        if not valid_address(given):
            fail(L, "--address is not a valid Solana address: " + given)
        l1["address"] = given
        save_cfg(cfg)
    have_key = (HERE / l1["key_file"]).exists()
    if have_key and valid_address(l1.get("address")):
        ok(L, "wallet " + l1["name"] + " already set: " + l1["address"])
    else:
        if "--no-key" in ARGV or not sys.stdin.isatty():
            print("       No key typed (no keyboard here, or --no-key).")
        else:
            print("       Use a brand-new wallet with a few dollars, never your main wallet. Nothing you type is shown.\n"
                  "       Press Enter with nothing typed to skip and import later.")
            for attempt in range(3):
                rc, _ = run_tty([str(VPY), "onion_runner.py", "--import-key", l1["name"], "--allow-empty"])
                if rc == 0:
                    break
                print("       That was not a valid key. Try again (Enter alone skips).")
        l1 = load_cfg()["longs"][0]
        wallet_ready = valid_address(l1.get("address"))
        if (HERE / l1["key_file"]).exists() and wallet_ready:
            ok(L, "key saved in keys/, address in config.json")
        elif wallet_ready:
            skip(L, "WATCH-ONLY: address " + l1["address"] + ", no key. It can only simulate. Add the key later:  " + cmd_later)
        else:
            skip(L, "no wallet yet. Later run:  " + cmd_later + "   (or re-run with --address YOUR_PUBLIC_ADDRESS to simulate first)")
    if wallet_ready:
        cfg = load_cfg()
        keep = [w for i, w in enumerate(cfg["longs"]) if i == 0 or valid_address(w.get("address"))]
        if len(keep) != len(cfg["longs"]):
            cfg["longs"] = keep
            save_cfg(cfg)
            print("       Using one wallet (" + keep[0]["name"] + "). Add more later with:  --import-key L2")

    L = "Config: live OFF"
    say(7, "Check the config defaults")
    cfg = load_cfg()
    if cfg.get("live"):
        ok(L, "NOTE: config.json says live is ON (your choice). Turn it off with: --set-live off")
    else:
        ok(L, "live trading is OFF (dry-run). Timezone " + str(cfg.get("timezone")) + " (edit config.json to change)")

    L = "Dry-run"
    say(8, "Run one dry-run (reads the price and builds the swaps it would make; sends nothing)")
    rc, out = run([str(VPY), "onion_runner.py", "--dry-run"])
    try:
        pk = json.loads((HERE / "packets" / "latest.json").read_text(encoding="utf-8"))
    except Exception:
        pk = {}
    if rc != 0 or pk.get("mode") != "dry-run":
        fail(L, "dry-run failed:\n" + tail(out))
    notes = "; ".join(((pk.get("notes") or []) + (pk.get("errors") or []))[:2])
    extra = "watch-only, no wallet yet. " if not wallet_ready else ""
    ok(L, extra + f"price {pk.get('price')} ({pk.get('price_source')}); wrote packets/latest.json" + (f"\n         note: {notes}" if notes else ""))

    L = "Scheduled every 5 minutes"
    say(9, "Schedule the runner every 5 minutes" + (" (Windows Task Scheduler)" if WIN else " (cron, or a background loop if cron is missing)"))
    if WIN and not wallet_ready:
        skip(L, "needs a wallet. Run this wizard again after importing a key.")
    elif "--no-task" in ARGV:
        skip(L, "--no-task")
    elif WIN:
        rc, out = ps("$a=New-ScheduledTaskAction -Execute ('\"'+$env:ONION_DIR+'\\run_onion.cmd\"') -WorkingDirectory $env:ONION_DIR; "
                     "$t=New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5); "
                     "$s=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 4); "
                     "Register-ScheduledTask -TaskName $env:ONION_TASK -Action $a -Trigger $t -Settings $s -Force | Out-Null; (Get-ScheduledTask -TaskName $env:ONION_TASK).State",
                     ONION_DIR=HERE, ONION_TASK=TASK)
        if rc != 0:
            fail(L, "could not register the task:\n" + tail(out))
        ok(L, f"task {TASK} ({out.splitlines()[-1]}); remove it later with: python setup_onion.py --uninstall")
    else:
        line = f"*/5 * * * * {shlex.quote(str(HERE / 'run_onion.sh'))}"
        if shutil_which("crontab"):
            rc, cur = run(["crontab", "-l"])
            lines = cur.splitlines() if rc == 0 else []
            if any(str(HERE / "run_onion.sh") in x for x in lines):
                ok(L, "Scheduler: cron (line already present)")
            else:
                p = subprocess.run(["crontab", "-"], input="\n".join(lines + [line]) + "\n", text=True, capture_output=True)
                if p.returncode != 0:
                    fail(L, "crontab refused the new line:\n" + tail(p.stderr + p.stdout) + "\n         Add this line by hand:  " + line)
                ok(L, "Scheduler: cron. Added: " + line)
        else:
            (HERE / "state").mkdir(exist_ok=True)
            (HERE / "logs").mkdir(exist_ok=True)
            pid = loop_pid()
            if not pid:
                logf = open(HERE / "logs" / "scheduler.log", "a")
                cmd = "echo $$ > %s; while :; do %s; sleep 300; done" % (shlex.quote(str(HERE / "state" / "loop.pid")), shlex.quote(str(HERE / "run_onion.sh")))
                subprocess.Popen(["bash", "-c", cmd], cwd=str(HERE), stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
                time.sleep(0.4)
                pid = loop_pid()
            if not pid:
                fail(L, "could not start the background loop (cron is not on this computer). Try: nohup bash -c 'while :; do ./run_onion.sh; sleep 300; done' &")
            ok(L, "Scheduler: background loop every 5 minutes (cron is not on this computer), pid %d. It stops if this computer restarts, or with: python setup_onion.py --uninstall" % pid)

    panel_steps(wallet_ready)
    summary()
    addr = load_cfg()["longs"][0].get("address") if wallet_ready else None
    print("\nLIVE TRADING IS OFF. The runner only simulates until you turn live on:")
    print("  * in the Trinity Control Panel: the Live trading switch (asks you to confirm twice), or")
    print("  * " + str(VPY.relative_to(HERE)) + " onion_runner.py --set-live on     (asks you to type LIVE)")
    if addr:
        print("\nTo trade for real, fund your wallet " + addr + " with about 0.03 SOL and a few USDC (start tiny).")
    else:
        print("\nNext: import your NEW wallet's key:  " + str(VPY.relative_to(HERE)) + " onion_runner.py --import-key L1   then run this wizard again.")
    print("Not financial advice. Remove the schedule any time:  python setup_onion.py --uninstall")


def run_tty(cmd):
    """Run with the real keyboard attached (the hidden key prompt lives inside onion_runner.py, not in this wizard)."""
    p = subprocess.run(cmd, cwd=str(HERE))
    return p.returncode, ""


FILES = r'''
@@@ onion_runner.py 0000aa573be935d9
#!/usr/bin/env python3
"""
Onion runner: a local, agent-free, fully on-chain Solana ladder trader (Jupiter swaps).

  python onion_runner.py --math-test    # offline arithmetic check, needs no keys, no network
  python onion_runner.py --status-post  # verify closed trades on-chain, write a share card + post text (packets/status/)
  python onion_runner.py --import-key L1  # save a NEW wallet's private key (hidden prompt) as keys/L1.json
  python onion_runner.py --self-test    # build + cap + simulate a 0.12 USDC buy, never sends
  python onion_runner.py                # DRY-RUN: computes lines, builds + simulates swaps, never sends
  python onion_runner.py --live         # sends ONLY if config.json also has "live": true
  python onion_runner.py --set-live on|off   # on asks you to type LIVE (or add --yes)

Safety gates: dry-run is the default; live needs "live": true in config.json (--set-live on asks you to type LIVE) and the wrapper's --live;
pubkey match before any signing; priority fee capped; every swap is simulated first;
any send error writes state/HALT.json and stops all sends until you delete it;
a landed spend is never retried; key material is never printed or logged.
NOT FINANCIAL ADVICE. Use a fresh wallet with tiny sizes. You can lose everything. MIT license, no warranty.
Wording: "sell to open" / "buy to close" (short), "sell to close" (long take).
"""
import argparse, base64, json, math, os, struct, sys, time, traceback
from datetime import datetime, timezone
from pathlib import Path


BASE = Path(__file__).resolve().parent
STATE, PACKETS, LOGS = BASE / "state", BASE / "packets", BASE / "logs"
CONFIG = BASE / "config.json"
HALT, LOCK = STATE / "HALT.json", STATE / "run.lock"
PAUSE = STATE / "PAUSE.json"          # written by the Trinity Control Panel (tcp/); separate from HALT
LEDGER = "ledger.jsonl"

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
WSOL = "So11111111111111111111111111111111111111112"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
ATA_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
CB_PROGRAM = "ComputeBudget111111111111111111111111111111"
SLIP = 0.001                       # 10 bps, matches the default slippage
WORST_TX_LAMPORTS = 10000          # 5k base + 5k priority cap, used for fee-inclusive lines

# Filled in by configure(); defaults here so --math-test works with no config file.
C = {"sizes": [0.12, 0.18, 0.27, 0.40, 0.61, 0.91, 1.37, 2.05], "gap_mult": 1.25, "starter_trigger": 0.01,
     "slippage_bps": 10, "max_priority": 5000, "min_sol": 0.01, "mint": "", "sym": "TOKEN", "dec": 6,
     "rpc": "https://solana-rpc.publicnode.com", "jup": "https://lite-api.jup.ag", "tz": "UTC",
     "longs": [], "short": {"enabled": False}, "reserve": {}, "auto_open": True, "status": {}}
KEEP_MINTS = {USDC}
http = None


class Halt(Exception):
    pass


def configure(cfg):
    global http, KEEP_MINTS
    import httpx
    tok = cfg.get("token", {})
    C["mint"], C["sym"], C["dec"] = tok.get("mint", ""), tok.get("symbol", "TOKEN"), int(tok.get("decimals", 6))
    lad, fee = cfg.get("ladder", {}), cfg.get("fees", {})
    C["sizes"] = lad.get("sizes_usdc", C["sizes"])
    C["gap_mult"] = float(lad.get("gap_mult", 1.25))
    C["starter_trigger"] = float(lad.get("starter_trigger_pct", 1.0)) / 100
    C["slippage_bps"] = int(fee.get("slippage_bps", 10))
    C["max_priority"] = int(fee.get("max_priority_lamports", 5000))
    C["min_sol"] = float(fee.get("min_sol_per_wallet", 0.01))
    C["rpc"] = os.environ.get("ONION_RPC") or cfg.get("rpc_url") or C["rpc"]
    C["jup"] = cfg.get("jupiter_api", C["jup"]).rstrip("/")
    C["tz"] = cfg.get("timezone", "UTC")
    C["longs"] = cfg.get("longs", [])
    C["short"] = cfg.get("short", {"enabled": False})
    C["reserve"] = cfg.get("reserve", {})
    C["auto_open"] = bool(cfg.get("auto_open_starters", True))
    C["status"] = cfg.get("status", {})
    if not C["longs"] or not C["mint"]:
        raise SystemExit("config.json needs token.mint and at least one entry in longs[]")
    from solders.pubkey import Pubkey
    ready = []
    for w in C["longs"]:
        a = w.get("address") or ""
        if not a:
            continue
        try:
            Pubkey.from_string(a)
        except Exception:
            raise SystemExit(f'config.json: longs[] "{w["name"]}" has no valid address. Run: python onion_runner.py --import-key {w["name"]}')
        ready.append(w)
    C["no_addr"] = not ready
    if ready:
        C["longs"] = ready
    names = [w["name"] for w in C["longs"]]
    if len(set(names)) != len(names):
        raise SystemExit("longs[] names must be unique")
    KEEP_MINTS = {USDC, C["mint"]}
    hdr = {"user-agent": "onion-runner/1"}
    if cfg.get("jupiter_api_key"):      # optional: only if you use a keyed Jupiter endpoint
        hdr["x-api-key"] = cfg["jupiter_api_key"]
    http = httpx.Client(timeout=20.0, headers=hdr)


def wallet(name):
    return next(w for w in C["longs"] if w["name"] == name)


# ---------------------------------------------------------------- utils
def now_local():
    from zoneinfo import ZoneInfo
    return datetime.now(timezone.utc).astimezone(ZoneInfo(C["tz"]))

def stamp(dt=None):
    dt = dt or now_local()
    return dt.strftime("%Y-%m-%d %I:%M %p ") + (dt.tzname() or C["tz"])

def r6(x):
    return None if x is None else round(float(x), 6)

def load_json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default

def save_json(p, obj):
    p = Path(p)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    os.replace(tmp, p)

def append_jsonl(p, obj):
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, separators=(",", ":")) + "\n")

def log(msg):
    LOGS.mkdir(exist_ok=True)
    with open(LOGS / f"{now_local():%Y-%m-%d}.log", "a", encoding="utf-8") as f:
        f.write(f"{now_local():%H:%M:%S} {msg}\n")


# ---------------------------------------------------------------- rpc
def rpc(method, params, retries=3):
    import httpx
    last = None
    for i in range(retries):
        try:
            r = http.post(C["rpc"], json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            if r.status_code == 429:
                last = "HTTP 429"; time.sleep(1.5 * (i + 1)); continue
            d = r.json()
            if "error" in d:
                raise RuntimeError(f"rpc {method} error: {json.dumps(d['error'])[:300]}")
            return d["result"]
        except (httpx.HTTPError, ValueError) as e:
            last = str(e); time.sleep(1.0 * (i + 1))
    raise RuntimeError(f"rpc {method} failed: {last}")

def ata(owner, mint, token_program=TOKEN_PROGRAM):
    from solders.pubkey import Pubkey
    return str(Pubkey.find_program_address(
        [bytes(Pubkey.from_string(owner)), bytes(Pubkey.from_string(token_program)), bytes(Pubkey.from_string(mint))],
        Pubkey.from_string(ATA_PROGRAM))[0])

def read_balances(addrs):
    """addrs: {label: address}. One getMultipleAccounts pass: SOL + USDC ATA + token ATA per wallet."""
    labels = list(addrs)
    keys = []
    for l in labels:
        keys += [addrs[l], ata(addrs[l], USDC), ata(addrs[l], C["mint"])]
    res = []
    for i in range(0, len(keys), 9):   # public RPCs allow at most ~10 per call
        res += rpc("getMultipleAccounts", [keys[i:i + 9], {"encoding": "jsonParsed", "commitment": "confirmed"}])["value"]
    out = {}
    for i, l in enumerate(labels):
        sol_acc, usdc_acc, tok_acc = res[3 * i: 3 * i + 3]
        def tok(acc):
            try:
                return float(acc["data"]["parsed"]["info"]["tokenAmount"]["uiAmountString"])
            except Exception:
                return 0.0
        out[l] = {"sol": r6((sol_acc or {}).get("lamports", 0) / 1e9), "usdc": r6(tok(usdc_acc)), "token": r6(tok(tok_acc))}
    return out


# ---------------------------------------------------------------- prices
def fetch_json(url, method="GET", body=None):
    for attempt in range(3):             # public endpoints rate-limit; back off and retry (read-only calls and swap BUILDS only)
        r = http.request(method, url, json=body) if body is not None else http.request(method, url)
        if r.status_code != 429:
            break
        time.sleep(3 * (attempt + 1))
    try:
        d = json.loads(r.text)
    except ValueError:
        raise RuntimeError(f"non-JSON from {url.split('?')[0]} status {r.status_code}: {r.text[:200]}")
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code} {url.split('?')[0]}: {r.text[:200]}")
    return d

def mark_price():
    errs = []
    try:
        d = fetch_json(f"{C['jup']}/price/v3?ids={C['mint']}")
        p = float(d[C["mint"]]["usdPrice"])
        if p > 0:
            return p, "jupiter price v3", errs
    except Exception as e:
        errs.append("price api: " + str(e)[:160])
    try:
        q = quote("buy", 1_000_000)
        return q["px"], "jupiter quote", errs
    except Exception as e:
        errs.append("quote: " + str(e)[:160])
    raise RuntimeError("no price: " + " | ".join(errs))

def sol_usd():
    try:
        d = fetch_json("https://api.coinbase.com/v2/prices/SOL-USD/spot")
        return float(d["data"]["amount"])
    except Exception:
        d = fetch_json(f"{C['jup']}/price/v3?ids={WSOL}")
        return float(d[WSOL]["usdPrice"])


# ---------------------------------------------------------------- swaps
def quote(side, amount_raw):
    """side buy = USDC->token, sell = token->USDC. Direct routes first, then restricted, then any."""
    inp, outp = (USDC, C["mint"]) if side == "buy" else (C["mint"], USDC)
    errors = []
    for label, extra in (("onlyDirectRoutes", "&onlyDirectRoutes=true"),
                         ("restrictIntermediateTokens", "&restrictIntermediateTokens=true"),
                         ("any-route", "")):
        url = (f"{C['jup']}/swap/v1/quote?inputMint={inp}&outputMint={outp}&amount={int(amount_raw)}"
               f"&slippageBps={C['slippage_bps']}{extra}")
        try:
            q = fetch_json(url)
            if not q.get("outAmount"):
                errors.append(f"{label}: no outAmount"); continue
            out_amt, u = int(q["outAmount"]), 10 ** C["dec"]
            px = (amount_raw / 1e6) / (out_amt / u) if side == "buy" else (out_amt / 1e6) / (amount_raw / u)
            labels = [s.get("swapInfo", {}).get("label") for s in q.get("routePlan", [])]
            return {"quote": q, "side": side, "amount_raw": int(amount_raw), "out_raw": out_amt, "px": px,
                    "route_style": label, "hops": len(labels), "labels": [x for x in labels if x]}
        except Exception as e:
            errors.append(f"{label}: {str(e)[:160]}")
    raise RuntimeError("quote failed after all route styles: " + " | ".join(errors))

def load_alt_addresses(alt_key):
    from solders.pubkey import Pubkey
    info = rpc("getAccountInfo", [alt_key, {"encoding": "base64", "commitment": "confirmed"}])["value"]
    if not info:
        raise RuntimeError("missing address lookup table " + alt_key)
    body = base64.b64decode(info["data"][0])[56:]
    return [str(Pubkey.from_bytes(body[i:i + 32])) for i in range(0, len(body) - len(body) % 32, 32)]

def resolve_keys(msg):
    from solders.message import MessageV0
    keys = [str(k) for k in msg.account_keys]
    if isinstance(msg, MessageV0):
        w, ro = [], []
        for l in msg.address_table_lookups:
            addrs = load_alt_addresses(str(l.account_key))
            w += [addrs[i] for i in bytes(l.writable_indexes)]
            ro += [addrs[i] for i in bytes(l.readonly_indexes)]
        keys += w + ro
    return keys

def cap_and_inspect(msg):
    """Rewrite the compute price so price*limit/1e6 <= cap; reject routes that leave stray token accounts open."""
    from solders.message import Message, MessageV0
    from solders.instruction import CompiledInstruction
    keys = resolve_keys(msg)
    cu_limit, price_idx, cu_price = None, None, 0
    for i, ix in enumerate(msg.instructions):
        if keys[ix.program_id_index] != CB_PROGRAM:
            continue
        d = bytes(ix.data)
        if d[:1] == b"\x02" and len(d) >= 5:
            cu_limit = struct.unpack_from("<I", d, 1)[0]
        elif d[:1] == b"\x03" and len(d) >= 9:
            price_idx, cu_price = i, struct.unpack_from("<Q", d, 1)[0]
    limit = cu_limit or 200_000
    implied = cu_price * limit // 1_000_000
    new_ixs, new_price = list(msg.instructions), cu_price
    if implied > C["max_priority"] and price_idx is not None:
        new_price = C["max_priority"] * 1_000_000 // limit
        old = new_ixs[price_idx]
        new_ixs[price_idx] = CompiledInstruction(old.program_id_index, b"\x03" + struct.pack("<Q", new_price), bytes(old.accounts))
    new_implied = new_price * limit // 1_000_000
    if new_implied > C["max_priority"]:
        raise RuntimeError(f"priority cap failed: implied {new_implied}")
    created, closed = [], set()
    for ix in new_ixs:
        pid = keys[ix.program_id_index]
        acc = [keys[a] for a in bytes(ix.accounts)]
        d = bytes(ix.data)
        if pid == ATA_PROGRAM and len(acc) >= 4:
            created.append({"ata": acc[1], "mint": acc[3]})
        if pid in (TOKEN_PROGRAM, TOKEN_2022) and d[:1] == b"\x09" and acc:
            closed.add(acc[0])
    unclosed = [c for c in created if c["mint"] not in KEEP_MINTS and c["ata"] not in closed]
    if unclosed:
        raise RuntimeError("reject route: creates stray token account(s) not closed in-tx: " +
                           "; ".join(f"{c['mint']} ata {c['ata']}" for c in unclosed))
    if isinstance(msg, MessageV0):
        new_msg = MessageV0(msg.header, list(msg.account_keys), msg.recent_blockhash, new_ixs, list(msg.address_table_lookups))
    else:
        h = msg.header
        new_msg = Message.new_with_compiled_instructions(h.num_required_signatures, h.num_readonly_signed_accounts,
                                                         h.num_readonly_unsigned_accounts, list(msg.account_keys),
                                                         msg.recent_blockhash, new_ixs)
    return new_msg, {"cu_limit": limit, "cu_price_in": cu_price, "priority_in": implied,
                     "cu_price_out": new_price, "priority_out": new_implied}, created

def load_keypair(name):
    """Pubkey match check. Never prints or logs key material."""
    from solders.keypair import Keypair
    w = wallet(name)
    path = (BASE / w["key_file"]).resolve()
    if os.name == "posix" and path.exists() and (path.stat().st_mode & 0o077):
        raise Halt(f"key file for {name} is readable by others; run: chmod 600 {w['key_file']}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    secret = raw if isinstance(raw, list) else (raw.get("secretKey") or raw.get("secret_key"))
    if not isinstance(secret, list) or len(secret) != 64:
        raise Halt(f"key file for {name} is not a 64-number Solana keypair array")
    kp = Keypair.from_bytes(bytes(secret))
    got = str(kp.pubkey())
    del secret, raw
    if got != w["address"]:
        raise Halt(f"key mismatch for {name}: key file is for {got}, config says {w['address']}")
    return kp

def prepare_swap(name, side, amount_raw, limit_px):
    from solders.transaction import VersionedTransaction
    q = quote(side, amount_raw)
    if side == "buy" and limit_px is not None and q["px"] > limit_px:
        raise RuntimeError(f"px above limit: {q['px']:.6f} > {limit_px:.6f}")
    if side == "sell" and limit_px is not None and q["px"] < limit_px:
        raise RuntimeError(f"px below limit: {q['px']:.6f} < {limit_px:.6f}")
    d = fetch_json(f"{C['jup']}/swap/v1/swap", "POST", {"userPublicKey": wallet(name)["address"], "quoteResponse": q["quote"]})
    if not d.get("swapTransaction"):
        raise RuntimeError("swap build: " + json.dumps(d)[:300])
    built = VersionedTransaction.from_bytes(base64.b64decode(d["swapTransaction"]))
    new_msg, cap, created = cap_and_inspect(built.message)
    kp = load_keypair(name)
    tx = VersionedTransaction(new_msg, [kp])
    del kp
    return {"quote": q, "tx": tx, "cap": cap, "created": created}

def simulate(tx):
    b64 = base64.b64encode(bytes(tx)).decode()
    res = rpc("simulateTransaction", [b64, {"encoding": "base64", "commitment": "confirmed", "sigVerify": True}])["value"]
    if res.get("err"):
        logs = "\n".join((res.get("logs") or [])[-12:])
        raise RuntimeError("simulate failed: " + json.dumps(res["err"]) + ("\n" + logs if logs else ""))
    return res.get("unitsConsumed")

def send(tx):
    """Send once. Any failure after this point halts; a landed spend is never retried."""
    b64 = base64.b64encode(bytes(tx)).decode()
    sig = str(tx.signatures[0])
    try:
        rpc("sendTransaction", [b64, {"encoding": "base64", "skipPreflight": False, "maxRetries": 5, "preflightCommitment": "confirmed"}], retries=1)
    except Exception as e:
        raise Halt(f"send error (sig {sig}, check the chain before any retry): {e}")
    for _ in range(60):
        time.sleep(2)
        try:
            v = rpc("getSignatureStatuses", [[sig], {"searchTransactionHistory": True}])["value"][0]
        except Exception:
            continue
        if v and (v.get("err") or v.get("confirmationStatus") in ("confirmed", "finalized")):
            if v.get("err"):
                raise Halt(f"tx landed with err: {json.dumps(v['err'])} sig {sig}")
            return sig
    raise Halt(f"no confirmation after 120s for {sig}; check the chain, do not resend")

def fill_deltas(sig, owner):
    for _ in range(10):
        try:
            t = rpc("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0, "commitment": "confirmed"}])
        except Exception:
            t = None
        if t and t.get("meta"):
            m = t["meta"]
            def bal(lst, mint):
                return sum(float(b["uiTokenAmount"]["uiAmountString"]) for b in (lst or []) if b.get("owner") == owner and b.get("mint") == mint)
            return {"token": bal(m.get("postTokenBalances"), C["mint"]) - bal(m.get("preTokenBalances"), C["mint"]),
                    "usdc": bal(m.get("postTokenBalances"), USDC) - bal(m.get("preTokenBalances"), USDC)}
        time.sleep(2)
    return None

def signed_tx(kp, ixs):
    from solders.hash import Hash
    from solders.transaction import Transaction
    bh = Hash.from_string(rpc("getLatestBlockhash", [{"commitment": "confirmed"}])["value"]["blockhash"])
    return Transaction.new_signed_with_payer(ixs, kp.pubkey(), [kp], bh)

def close_leftovers(name, created, dry):
    """Close only EMPTY stray token accounts a route created. Rent goes back to the same wallet."""
    from solders.pubkey import Pubkey
    from solders.instruction import Instruction, AccountMeta
    out, owner = [], wallet(name)["address"]
    for c in created:
        if c["mint"] in KEEP_MINTS:
            continue
        info = rpc("getAccountInfo", [c["ata"], {"encoding": "jsonParsed", "commitment": "confirmed"}])["value"]
        if not info:
            continue
        try:
            pi = info["data"]["parsed"]["info"]
            if pi["owner"] != owner or pi["tokenAmount"]["amount"] != "0":
                out.append({"ata": c["ata"], "skipped": "nonzero_or_owner"}); continue
        except Exception:
            out.append({"ata": c["ata"], "skipped": "unparsed"}); continue
        kp = load_keypair(name)
        tx = signed_tx(kp, [Instruction(Pubkey.from_string(CB_PROGRAM), b"\x02" + struct.pack("<I", 40_000), []),
                            Instruction(Pubkey.from_string(info["owner"]), b"\x09", [
                                AccountMeta(Pubkey.from_string(c["ata"]), False, True),
                                AccountMeta(kp.pubkey(), False, True),
                                AccountMeta(kp.pubkey(), True, False)])])
        del kp
        simulate(tx)
        out.append({"ata": c["ata"], "dry": True} if dry else {"ata": c["ata"], "sig": send(tx)})
    return out

def usdc_transfer(src_name, usd, dry):
    """Rule-based profit forward only: USDC transferChecked to the reserve's EXISTING USDC account."""
    from solders.pubkey import Pubkey
    from solders.instruction import Instruction, AccountMeta
    src = wallet(src_name)["address"]
    dst = C["reserve"]["address"]
    src_ata, dst_ata = ata(src, USDC), ata(dst, USDC)
    if not rpc("getAccountInfo", [dst_ata, {"encoding": "base64"}])["value"]:
        raise RuntimeError("reserve USDC account missing; the runner never creates one")
    amount = int(round(usd * 1e6))
    if dry and not (BASE / wallet(src_name)["key_file"]).exists():
        return None
    kp = load_keypair(src_name)
    tx = signed_tx(kp, [Instruction(Pubkey.from_string(CB_PROGRAM), b"\x02" + struct.pack("<I", 30_000), []),
                        Instruction(Pubkey.from_string(TOKEN_PROGRAM), b"\x0c" + struct.pack("<Q", amount) + bytes([6]), [
                            AccountMeta(Pubkey.from_string(src_ata), False, True),
                            AccountMeta(Pubkey.from_string(USDC), False, False),
                            AccountMeta(Pubkey.from_string(dst_ata), False, True),
                            AccountMeta(kp.pubkey(), True, False)])])
    del kp
    simulate(tx)
    return None if dry else send(tx)


# ---------------------------------------------------------------- strategy math (pure, no network)
def gap_for(base_gap, n_open):
    """Gap to add layer n_open+1, measured from the last fill. Layer 2 uses the base gap, each next x gap_mult."""
    return base_gap * (C["gap_mult"] ** (n_open - 1))

def round_trip_usd(n_hops, sol_px):
    return n_hops * WORST_TX_LAMPORTS * sol_px / 1e9

def long_take_formula(avg, held, target, n_layers, sol_px):
    """take = avg*(1+target+slip) + 2*round_trip_fees_usd/held  (fees: each filled layer + the take + one forward)."""
    return avg * (1 + target + SLIP) + 2 * round_trip_usd(n_layers + 2, sol_px) / held

def short_buyback_formula(avg, sold, target, n_layers, sol_px):
    """buy-to-close line = avg*(1-target-slip) - 2*round_trip_fees_usd/sold."""
    return avg * (1 - target - SLIP) - 2 * round_trip_usd(n_layers + 1, sol_px) / sold

def active_onion(book):
    for o in reversed(book.get("onions", [])):
        if o.get("status") in ("taken", "closed"):
            continue
        if any(l.get("status") == "open" for l in o.get("layers", [])):
            return o
    return None

def long_view(w, book, sol_px):
    o = active_onion(book)
    if not o:
        return {"wallet": w["name"], "flat": True}
    layers = [l for l in o["layers"] if l.get("status") == "open"]
    committed = sum(float(l["spent"]) for l in layers)
    held = sum(float(l["token"]) for l in layers)
    avg, n = committed / held, len(layers)
    last_fill = float(layers[-1].get("fill_price") or (float(layers[-1]["spent"]) / float(layers[-1]["token"])))
    next_add = last_fill * (1 - gap_for(w["base_gap_pct"] / 100, n)) if n < len(C["sizes"]) else None
    formula = long_take_formula(avg, held, w["take_pct"] / 100, n, sol_px)
    take = float(book["take_line"]) if book.get("take_line") else formula   # stored line: set on each fill, never lowered
    return {"wallet": w["name"], "flat": False, "onion": o["id"], "layers": n, "committed": r6(committed), "held": r6(held),
            "avg": r6(avg), "take": r6(take), "next_add": r6(next_add),
            "next_size": C["sizes"][n] if n < len(C["sizes"]) else None, "last_fill": r6(last_fill)}

def short_view(sh, sol_px):
    s = C["short"]
    open_layers = [l for l in sh.get("layers", []) if l.get("status") == "open"] if sh.get("status") != "closed" else []
    if not open_layers:
        return {"flat": True, "sell_to_open": s.get("sell_to_open_price"), "next_size": C["sizes"][0]}   # no price line set = open a starter at market
    sold = sum(float(l["token"]) for l in open_layers)
    usdc = sum(float(l["usdc"]) for l in open_layers)
    avg, n = usdc / sold, len(open_layers)
    last = float(open_layers[-1]["fill_price"])
    nxt = last * (1 + gap_for(s.get("base_gap_pct", 3) / 100, n)) if n < len(C["sizes"]) else None
    return {"flat": False, "layers": n, "sold": r6(sold), "usdc_received": r6(usdc), "avg": r6(avg),
            "buy_to_close": r6(short_buyback_formula(avg, sold, s.get("take_pct", 1) / 100, n, sol_px)),
            "sell_to_open_next": r6(nxt), "next_size": C["sizes"][n] if n < len(C["sizes"]) else None}

def short_starter(sv, price, free, funds, cap):
    """Flat short -> (limit, why_not). A price line you set wins; otherwise a fresh starter at market (also after a close)."""
    line = sv["sell_to_open"]
    if (line and price < line) or (not line and not C["auto_open"]):
        return None, None
    if not funds or sv["next_size"] / funds >= cap:
        return None, "33% cap reached or balances unknown"
    if free + 1e-9 < sv["next_size"] / price:
        return None, "not enough free inventory (tokens not held by the long book)"
    return line or price * 0.997, None

def ledger_pending(entries):
    """Pending reserve forwards by source wallet = long take splits + short take splits (reserve third) minus forwards."""
    pend = {}
    for e in entries:
        if e.get("kind") in ("take_split", "short_split") and e.get("to_reserve_pending") and e.get("from"):
            pend[e["from"]] = pend.get(e["from"], 0) + float(e["to_reserve_pending"])
        if e.get("kind") == "forward_reserve":
            pend[e["from"]] = pend.get(e["from"], 0) - float(e["usdc"])
    return {k: r6(v) for k, v in pend.items() if abs(v) > 1e-9}

def short_take_split(net, reserve_on=True):
    """Short take (buy to close) in thirds: 1/3 longs, 1/3 reserve (batched forward; stays if no reserve), 1/3 stays."""
    third = r6(net / 3)
    return {"to_longs_earmarked": third, "to_reserve_pending": third if reserve_on else 0, "to_short_kept": r6(net - (2 if reserve_on else 1) * third)}
def long_take_split(net, reserve_on=True):
    """Long take (sell to close) in thirds, the mirror of the short: 1/3 short side, 1/3 reserve (batched forward;
    stays if no reserve), 1/3 stays on the long as cash for its next adds."""
    third = r6(net / 3)
    return {"to_short_kept": third, "to_reserve_pending": third if reserve_on else 0, "to_long_kept": r6(net - (2 if reserve_on else 1) * third)}
def read_ledger():
    p = STATE / LEDGER
    out = []
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out

def closed_pl(entries):
    tot, n = 0.0, 0
    for e in entries:
        if e.get("kind") in ("long_sell_to_close", "short_buy_to_close"):
            tot += float(e.get("net_profit_usdc") or 0); n += 1
    return {"net_usdc": r6(tot), "closes": n}


# ---------------------------------------------------------------- switches (Trinity Control Panel)
def read_switches():
    """config.json is read fresh every run (each run is a new process). Missing keys = everything on,
    except the short, which is on only when short.enabled is true. state/PAUSE.json present = paused."""
    paused = None
    if PAUSE.exists():
        try:
            paused = load_json(PAUSE, {}) or {"at": "?"}
        except ValueError:
            paused = {"at": "?", "note": "unreadable PAUSE.json still counts as paused"}
    return {"short_enabled": bool(C["short"].get("enabled")), "auto_open_starters": C["auto_open"],
            "wallets_enabled": {w["name"]: bool(w.get("enabled", True)) for w in C["longs"]}, "paused": paused}

def switch_filter(actions, sw, pkt):
    """Drop actions the switches turn off. Only removes actions; never adds or changes one."""
    keep = []
    for a in actions:
        k, l, why = a["kind"], a["wallet"], None
        if k == "self_test_buy":
            pass
        elif sw["paused"]:
            why = "paused"
        elif k == "short_sell_to_open" and not sw["short_enabled"]:
            why = "short side off"          # an already-open short may still buy to close at its profit line
        elif not k.startswith("short_") and not sw["wallets_enabled"].get(l, True):
            why = f"{l} off"
        if why:
            pkt["notes"].append(f"skipped {k} on {l}: {why}")
        else:
            keep.append(a)
    return keep


# ---------------------------------------------------------------- run
def book_path(w):
    return STATE / f"book-{w['name']}.json"

def preview_fail(e):
    t = str(e)
    return "HTTP 429" in t or "/swap/" in t or "swap build" in t

def run(mode_live, self_test=False):

    t0 = now_local()
    first = C["longs"][0]["name"]
    pkt = {"ts_local": stamp(t0), "ts_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "mode": "self-test" if self_test else ("live" if mode_live else "dry-run"), "fills": [], "sims": [], "errors": [], "notes": []}
    if load_json(HALT):
        pkt["halted"] = load_json(HALT)
        mode_live, pkt["mode"] = False, "halted(dry-run)"
    sw = read_switches()
    pkt["switches"] = {k: (bool(v) if k == "paused" else v) for k, v in sw.items()}
    if sw["paused"] and not pkt.get("halted") and not self_test:
        pkt["paused"] = sw["paused"]
        pkt["mode"] = "paused(" + ("live" if mode_live else "dry-run") + ")"
    price, src, perr = mark_price()
    pkt["price"], pkt["price_source"] = r6(price), src
    if perr:
        pkt["notes"].append("price fallback: " + perr[0])
    sol_px = sol_usd()
    pkt["sol_usd"] = round(sol_px, 2)
    if C.get("no_addr"):
        pkt["notes"].append("no wallet address yet; this dry-run only reads the price")
        pkt["short"] = {"flat": True, "disabled": True}
        write_packets(pkt)
        return pkt

    names = [w["name"] for w in C["longs"]]
    books = {w["name"]: load_json(book_path(w), {"onions": []}) for w in C["longs"]}
    s_cfg = C["short"]
    short = load_json(STATE / "short.json", {"status": "closed", "layers": []})
    views = {w["name"]: long_view(w, books[w["name"]], sol_px) for w in C["longs"]}
    sv = short_view(short, sol_px)

    addrs = {w["name"]: w["address"] for w in C["longs"]}
    if C["reserve"].get("address"):
        addrs["reserve"] = C["reserve"]["address"]
    try:
        bal = read_balances(addrs)
    except Exception as e:
        bal = None
        pkt["errors"].append("balances: " + str(e)[:200])
    pkt["balances"] = bal

    # ---- decide actions (one swap per wallet per run)
    actions = []
    if self_test:
        actions.append({"kind": "self_test_buy", "wallet": first, "side": "buy", "usd": C["sizes"][0], "limit": price * 1.01})
    else:
        for i, w in enumerate(C["longs"]):
            v = views[w["name"]]
            if v["flat"]:
                if i == 0 and C["auto_open"]:
                    actions.append({"kind": "long_starter", "wallet": w["name"], "side": "buy", "usd": C["sizes"][0], "limit": price * 1.003})
                elif i > 0:
                    ahead = views[names[i - 1]]
                    if not ahead["flat"]:
                        trig = ahead["avg"] * (1 - C["starter_trigger"])
                        v["starter_trigger"] = r6(trig)
                        if price <= trig:
                            actions.append({"kind": "long_starter", "wallet": w["name"], "side": "buy", "usd": C["sizes"][0], "limit": trig})
                continue
            if price >= v["take"]:
                actions.append({"kind": "long_sell_to_close", "wallet": w["name"], "side": "sell", "token": v["held"], "limit": v["take"]})
            elif v["next_add"] and price <= v["next_add"]:
                actions.append({"kind": "long_add", "wallet": w["name"], "side": "buy", "usd": v["next_size"], "limit": v["next_add"]})
        if s_cfg.get("enabled") or not sv["flat"]:     # an open short keeps its buy to close even when switched off
            sw_w = s_cfg.get("wallet", first)
            total_funds = sum(b["usdc"] + b["token"] * price for k, b in bal.items() if k != "reserve") if bal else None
            if sv["flat"]:
                lh = float(views[sw_w]["held"]) if sw_w in views and not views[sw_w]["flat"] else 0.0
                lim, why = short_starter(sv, price, (bal or {}).get(sw_w, {}).get("token", 0.0) - lh, total_funds, s_cfg.get("cap_pct_of_funds", 33) / 100)
                if why:
                    pkt["notes"].append("short starter skipped: " + why)
                elif lim:
                    actions.append({"kind": "short_sell_to_open", "wallet": sw_w, "side": "sell", "token": sv["next_size"] / price, "limit": lim, "short": True})
            else:
                share = (sv["sold"] * price / total_funds) if total_funds else None
                sv["share"], sv["at_cap"] = r6(share), bool(share is not None and share >= s_cfg.get("cap_pct_of_funds", 33) / 100)
                if price <= sv["buy_to_close"]:
                    actions.append({"kind": "short_buy_to_close", "wallet": sw_w, "side": "buy", "usd": sv["sold"] * price * 1.003, "limit": sv["buy_to_close"], "need": sv["sold"]})
                elif sv["sell_to_open_next"] and price >= sv["sell_to_open_next"] and not sv["at_cap"]:
                    actions.append({"kind": "short_sell_to_open", "wallet": sw_w, "side": "sell", "token": sv["next_size"] / price, "limit": sv["sell_to_open_next"], "short": True})
    actions = switch_filter(actions, sw, pkt)
    seen, acts = set(), []
    for a in actions:
        if a["wallet"] in seen:
            pkt["notes"].append(f"deferred {a['kind']} on {a['wallet']} to next run")
            continue
        seen.add(a["wallet"]); acts.append(a)

    # ---- execute (dry-run: prepare + simulate only)
    for a in acts:
        l = a["wallet"]
        try:
            if bal:
                b = bal[l]
                if b["sol"] < C["min_sol"] + 0.00002:
                    raise RuntimeError(f"{l} SOL {b['sol']} is below the {C['min_sol']} floor; not trading")
                if a["side"] == "buy" and b["usdc"] < a["usd"]:
                    raise RuntimeError(f"{l} USDC {b['usdc']} < {a['usd']:.6f} needed")
                if a["side"] == "sell" and b["token"] + 1e-9 < a["token"]:
                    raise RuntimeError(f"{l} {C['sym']} {b['token']} < {a['token']:.6f} needed")
                if a.get("short"):   # a short may only sell tokens that are NOT held by the long book
                    longheld = float(views[l]["held"]) if l in views and not views[l]["flat"] else 0.0
                    if b["token"] - longheld + 1e-9 < a["token"]:
                        raise RuntimeError(f"short sell to open needs {a['token']:.6f} {C['sym']} of free inventory; only {b['token'] - longheld:.6f} is not held by the long book")
            amount_raw = int(math.floor(a["usd"] * 1e6)) if a["side"] == "buy" else int(math.floor(a["token"] * 10 ** C["dec"]))
            if not mode_live and not self_test and not (BASE / wallet(l)["key_file"]).exists():
                q = quote(a["side"], amount_raw)
                if a["limit"] is not None and ((a["side"] == "buy" and q["px"] > a["limit"]) or (a["side"] == "sell" and q["px"] < a["limit"])):
                    raise RuntimeError(f"px off limit: {q['px']:.6f} vs {a['limit']:.6f}")
                if a.get("need") and q["out_raw"] < int(a["need"] * 10 ** C["dec"]):
                    raise RuntimeError(f"buy to close quote short of {a['need']}")
                pkt["sims"].append({"kind": a["kind"], "wallet": l, "px": r6(q["px"]), "limit": r6(a["limit"]),
                                    "route": q["route_style"], "hops": q["hops"], "sent": False})
                n = "watch-only, no key: quote shown, nothing signed."
                if n not in pkt["notes"]:
                    pkt["notes"].append(n)
                continue
            try:
                prep = prepare_swap(l, a["side"], amount_raw, a["limit"])
            except Exception as e:
                if mode_live or self_test or not preview_fail(e):
                    raise
                time.sleep(3)
                prep = prepare_swap(l, a["side"], amount_raw, a["limit"])
            if a.get("need") and prep["quote"]["out_raw"] < int(a["need"] * 10 ** C["dec"]):
                raise RuntimeError(f"buy to close quote {prep['quote']['out_raw'] / 10 ** C['dec']} {C['sym']} < owed {a['need']}")
            units = simulate(prep["tx"])
            rec = {"kind": a["kind"], "wallet": l, "px": r6(prep["quote"]["px"]), "limit": r6(a["limit"]),
                   "route": prep["quote"]["route_style"], "hops": prep["quote"]["hops"],
                   "priority_lamports": prep["cap"]["priority_out"], "sim_units": units}
            if not mode_live or a["kind"] == "self_test_buy":
                rec["sent"] = False
                pkt["sims"].append(rec)
                continue
            sig = send(prep["tx"])
            rec["sig"] = sig
            d = fill_deltas(sig, wallet(l)["address"]) or {}
            rec["token_delta"], rec["usdc_delta"] = r6(d.get("token")), r6(d.get("usdc"))
            rec["cleanup"] = close_leftovers(l, prep["created"], dry=False)
            pkt["fills"].append(rec)
            apply_fill(a, rec, books, short, sol_px, pkt)
        except Halt as e:
            msg = f"{a['kind']} {l}: {e}"
            pkt["errors"].append(msg)
            save_json(HALT, {"at": stamp(), "error": msg})
            log("HALT " + msg)
            break
        except Exception as e:
            msg = f"{a['kind']} {l}: {e}"
            if not mode_live and not self_test and preview_fail(e):
                kind = "rate-limited (429)" if "429" in str(e) else "failed"
                pkt["notes"].append("Jupiter swap preview " + kind + ", harmless in dry-run; price still read. Will retry next run.")
                log("NOTE " + msg[:300])
            else:
                pkt["errors"].append(msg[:600])
                log("ERR " + msg)
                if mode_live:
                    break   # stop at the first error in live mode

    # ---- profit forwards to the reserve (rule-based, batched)
    pend = ledger_pending(read_ledger())
    pend_total = sum(v for v in pend.values() if v > 0)
    batch = float(C["reserve"].get("forward_batch_usd", 0.25))
    pkt["pending"] = {"to_reserve_by_wallet": pend, "to_reserve_total": r6(pend_total), "batch_at": batch}
    if C["reserve"].get("address") and pend_total >= batch and not pkt["errors"] and not sw["paused"]:
        for w, amt in pend.items():
            if amt <= 0:
                continue
            try:
                sig = usdc_transfer(w, amt, dry=not mode_live)
                if sig:
                    e = {"ts": pkt["ts_utc"], "kind": "forward_reserve", "from": w, "usdc": r6(amt), "sig": sig}
                    append_jsonl(STATE / LEDGER, e); pkt["fills"].append(e)
                else:
                    pkt["sims"].append({"kind": "forward_reserve", "from": w, "usdc": r6(amt), "sent": False})
            except Halt as e:
                pkt["errors"].append(f"forward {w}: {e}"); save_json(HALT, {"at": stamp(), "error": str(e)}); break
            except Exception as e:
                pkt["errors"].append(f"forward {w}: {str(e)[:300]}"); break

    # ---- packet (the small JSON an AI agent or a human can read instead of re-deriving everything)
    pkt["longs"] = {w["name"]: long_view(w, books[w["name"]], sol_px) | ({"starter_trigger": views[w["name"]]["starter_trigger"]} if views[w["name"]].get("starter_trigger") else {}) for w in C["longs"]}
    sv2 = short_view(short, sol_px)
    sv2.update({k: sv[k] for k in ("share", "at_cap") if k in sv})
    pkt["short"] = sv2 if (s_cfg.get("enabled") or not sv2["flat"]) else {"flat": True, "disabled": True}
    pkt["closed_pl"] = closed_pl(read_ledger())
    if bal and "reserve" in bal:
        res_usd = bal["reserve"]["usdc"] + bal["reserve"]["token"] * price
        pkt["reserve_usd"] = r6(res_usd)
        pkt["reserve_over_alert"] = res_usd > float(C["reserve"].get("alert_usd", 1.0))
    if bal:
        low = [w["name"] for w in C["longs"] if bal[w["name"]]["sol"] < C["min_sol"] + 0.002]
        if low:
            pkt["notes"].append("low SOL: " + ",".join(low))
    pkt["elapsed_s"] = round((now_local() - t0).total_seconds(), 1)
    write_packets(pkt)
    return pkt

def apply_fill(a, rec, books, short, sol_px, pkt):
    """Live only: update books + ledger after a landed swap."""
    l, kind = a["wallet"], a["kind"]
    w = wallet(l)
    ts, tse = pkt["ts_utc"], pkt["ts_local"]
    td, ud = abs(rec.get("token_delta") or 0), abs(rec.get("usdc_delta") or 0)
    reserve_on = bool(C["reserve"].get("address"))
    if kind in ("long_starter", "long_add"):
        b = books[l]
        if kind == "long_starter":
            b.setdefault("onions", []).append({"id": max([o["id"] for o in b.get("onions", [])] or [0]) + 1, "deposited": 0, "layers": [], "status": "open"})
        o = active_onion(b) if kind == "long_add" else b["onions"][-1]
        spent = ud or a["usd"]
        o["layers"].append({"n": len(o["layers"]) + 1, "spent": r6(spent), "status": "open", "token": r6(td),
                            "fill_price": r6(spent / td) if td else rec["px"], "sig": rec["sig"], "filled_at": tse})
        o["deposited"] = r6(float(o.get("deposited") or 0) + spent)
        v = long_view(w, {**b, "take_line": None}, sol_px)
        b["take_line"] = v["take"]          # fee-inclusive; recomputed on every fill
        save_json(book_path(w), b)
    elif kind == "long_sell_to_close":
        b = books[l]
        o = active_onion(b)
        open_l = [x for x in o["layers"] if x.get("status") == "open"]
        cost = sum(float(x["spent"]) for x in open_l)
        for x in open_l:
            x["status"] = "closed"
        gross = ud - cost
        net = gross - (len(open_l) + 1) * WORST_TX_LAMPORTS * sol_px / 1e9
        o["status"] = "taken"
        o["take"] = {"sold": r6(td), "usdc": r6(ud), "sig": rec["sig"], "at": tse, "gross_profit_usdc": r6(gross), "net_profit_usdc": r6(net)}
        b["take_line"] = None
        save_json(book_path(w), b)
        append_jsonl(STATE / LEDGER, {"ts": ts, "kind": "long_sell_to_close", "wallet": l, "onion": o["id"], "sold": r6(td),
                                      "usdc_received": r6(ud), "committed_usdc": r6(cost), "net_profit_usdc": r6(net), "sig": rec["sig"]})
        if net > 0:   # long take split, thirds (mirror of the short): 1/3 short side, 1/3 reserve (batched forward), 1/3 stays on the long
            append_jsonl(STATE / LEDGER, {"ts": ts, "kind": "take_split", "from": l, "net_total_usdc": r6(net), **long_take_split(net, reserve_on)})
    elif kind == "short_sell_to_open":
        sh = short
        if sh.get("status") == "closed":
            sh["layers"], sh["status"], sh["closed"] = [], "open", None
        sh["layers"].append({"n": len(sh["layers"]) + 1, "size_usd": C["sizes"][len(sh["layers"])], "token": r6(td), "usdc": r6(ud),
                             "fill_price": r6(ud / td) if td else rec["px"], "status": "open", "sig": rec["sig"], "at": tse})
        sh["status"] = "open"
        save_json(STATE / "short.json", sh)
    elif kind == "short_buy_to_close":
        sh = short
        open_l = [x for x in sh["layers"] if x.get("status") == "open"]
        rec_usdc = sum(float(x["usdc"]) for x in open_l)
        owed = sum(float(x["token"]) for x in open_l)
        for x in open_l:
            x["status"] = "closed"
        net = rec_usdc - ud + (td - owed) * rec["px"] - (len(open_l) + 1) * WORST_TX_LAMPORTS * sol_px / 1e9
        sh["status"] = "closed"
        sh["closed"] = {"at": tse, "sig": rec["sig"], "bought": r6(td), "spent_usdc": r6(ud), "net_profit_usdc": r6(net)}
        sh.setdefault("history", []).append({"layers": [dict(x) for x in open_l], "close": sh["closed"]})   # kept for --status-post
        save_json(STATE / "short.json", sh)
        append_jsonl(STATE / LEDGER, {"ts": ts, "kind": "short_buy_to_close", "wallet": a["wallet"], "net_profit_usdc": r6(net), "sig": rec["sig"]})
        if net > 0:   # short take split, thirds: 1/3 earmarked for the longs, 1/3 to the reserve (batched forward), 1/3 stays
            append_jsonl(STATE / LEDGER, {"ts": ts, "kind": "short_split", "from": a["wallet"], "net_total_usdc": r6(net), **short_take_split(net, reserve_on)})

def compact_line(p):
    line = {"ts": p["ts_local"], "mode": p["mode"], "px": p.get("price"),
            "L": {k: ([v["avg"], v["layers"], v["take"], v["next_add"]] if not v["flat"] else "flat") for k, v in p.get("longs", {}).items()}}
    s = p.get("short") or {}
    line["S"] = "off" if s.get("disabled") or not s else (("flat@" + str(s.get("sell_to_open") or "market")) if s.get("flat") else [s["avg"], s["buy_to_close"], s["sell_to_open_next"]])
    for k in ("fills", "sims", "errors"):
        if p.get(k):
            line[k] = p[k]
    if p.get("halted"):
        line["halted"] = True
    if p.get("paused"):
        line["paused"] = True
    return line

def write_packets(p):
    PACKETS.mkdir(exist_ok=True)
    append_jsonl(PACKETS / f"{now_local():%Y-%m-%d}.jsonl", compact_line(p))
    save_json(PACKETS / "latest.json", p)     # full snapshot
    # packets/YYYY-MM-DD.jsonl = one compact line per run; feed these (not raw chain data) to an AI for posts.


# ---------------------------------------------------------------- status post (verified on-chain)
VERIFY_RPCS = ["https://api.mainnet-beta.solana.com", "https://solana-mainnet.gateway.tatum.io"]

def chain_tx(sig):
    """getTransaction from your RPC first, then public fallbacks (free nodes prune old history)."""
    urls = [C["rpc"]] + [u for u in C["status"].get("verify_rpcs", VERIFY_RPCS) if u != C["rpc"]]
    for url in urls:
        for i in range(5):
            try:
                r = http.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "getTransaction",
                                         "params": [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0, "commitment": "confirmed"}]})
                if r.status_code == 429:
                    time.sleep(2 * (i + 1)); continue
                t = r.json().get("result")
                if t:
                    return t
                break
            except Exception:
                time.sleep(1)
        time.sleep(0.5)
    return None

def verify_sig(sig, owner, cache):
    """Re-read one logged signature from the chain: did it succeed, and what were this wallet's token/USDC deltas?"""
    if sig in cache and cache[sig].get("owner") == owner:
        return cache[sig]
    t = chain_tx(sig)
    if not t:
        return {"state": "not_found"}
    m = t["meta"]
    if m.get("err"):
        return {"state": "failed_on_chain", "err": json.dumps(m["err"])[:120]}
    def bal(lst, mint):
        return sum(float(b["uiTokenAmount"]["uiAmountString"]) for b in (lst or []) if b.get("owner") == owner and b.get("mint") == mint)
    res = {"state": "ok", "owner": owner, "fee": m.get("fee", 0), "time": t.get("blockTime"),
           "token": r6(bal(m.get("postTokenBalances"), C["mint"]) - bal(m.get("preTokenBalances"), C["mint"])),
           "usdc": r6(bal(m.get("postTokenBalances"), USDC) - bal(m.get("preTokenBalances"), USDC))}
    cache[sig] = res
    time.sleep(0.4)
    return res

def cycles_from_state():
    """Every closed long onion and closed short cycle, with the signatures the runner logged for it."""
    out = []
    for w in C["longs"]:
        for o in load_json(book_path(w), {"onions": []}).get("onions", []):
            tk = o.get("take") or {}
            if o.get("status") == "taken" and tk.get("sig"):
                out.append({"side": "long", "wallet": w["name"], "id": o["id"],
                            "opens": [("buy", l.get("sig"), l["token"], l["spent"]) for l in o["layers"]],
                            "close": ("sell to close", tk["sig"], tk.get("sold"), tk.get("usdc"))})
    sh = load_json(STATE / "short.json", {})
    hist = list(sh.get("history", []))
    if sh.get("status") == "closed" and sh.get("closed") and not any(h["close"].get("sig") == sh["closed"].get("sig") for h in hist):
        hist.append({"layers": sh.get("layers", []), "close": sh["closed"]})
    for n, h in enumerate(hist, 1):
        c = h["close"]
        out.append({"side": "short", "wallet": C["short"].get("wallet", C["longs"][0]["name"]), "id": n,
                    "opens": [("sell to open", l.get("sig"), l["token"], l["usdc"]) for l in h["layers"]],
                    "close": ("buy to close", c.get("sig"), c.get("bought"), c.get("spent_usdc"))})
    return out

def close_enough(logged, chain):
    return logged is not None and abs(abs(chain) - abs(float(logged))) <= max(2e-6, 0.005 * abs(float(logged)))

def verify_cycle(c, cache, sol_px):
    owner = wallet(c["wallet"])["address"]
    rows, deltas, fees, times = [], [], 0, []
    for what, sig, lt, lu in c["opens"] + [c["close"]]:
        row = {"what": what, "sig": sig, "state": "no_signature_logged"}
        if sig:
            v = verify_sig(sig, owner, cache)
            row["state"] = v["state"]
            if v["state"] == "ok":
                row.update(token=v["token"], usdc=v["usdc"])
                if not (close_enough(lt, v["token"]) and close_enough(lu, v["usdc"])):
                    row["state"] = "mismatch"
                    row["logged"] = {"token": lt, "usdc": lu}
                else:
                    deltas.append((what, v)); fees += v["fee"]; times.append(v["time"])
            elif v.get("err"):
                row["err"] = v["err"]
        rows.append(row)
    ok = all(r["state"] == "ok" for r in rows)
    net = None
    if ok:
        gross = sum(v["usdc"] for _, v in deltas)
        if c["side"] == "short":       # unused token bought back above what was sold is valued at the close price
            sold = sum(abs(v["token"]) for w, v in deltas if w == "sell to open")
            cv = deltas[-1][1]
            gross += (abs(cv["token"]) - sold) * (abs(cv["usdc"]) / abs(cv["token"]))
        net = gross - fees * sol_px / 1e9
    return {"side": c["side"], "wallet": c["wallet"], "id": c["id"], "verified": ok, "close_ok": rows[-1]["state"] == "ok", "net_usdc": r6(net),
            "close_sig": c["close"][1], "close_time": deltas[-1][1]["time"] if ok else None,
            "first_time": min(times) if ok and times else None, "rows": rows}

def short_addr(a):
    return a[:4] + ".." + a[-4:]

def status_report():
    cache = load_json(STATE / "verify-cache.json", {})
    sol_px = sol_usd()
    cycles = [verify_cycle(c, cache, sol_px) for c in cycles_from_state()]
    ledger = [e for e in read_ledger() if e.get("kind") in ("long_sell_to_close", "short_buy_to_close")]
    by_sig = {c["close_sig"]: c for c in cycles}
    flags, confirmed = [], sum(1 for c in cycles if c["close_ok"])
    for e in ledger:
        c = by_sig.get(e.get("sig"))
        row = {"sig": e.get("sig"), "ledger_net": e.get("net_profit_usdc")}
        if c is None:      # no cycle in the books: at least check that the closing transaction itself is real
            w = next((x for x in C["longs"] if x["name"] == e.get("wallet")), None)
            v = verify_sig(e["sig"], w["address"], cache) if (w and e.get("sig")) else {"state": "no_signature_logged"}
            if v["state"] == "ok":
                confirmed += 1
            flags.append({**row, "kind": "unverified", "why": f"no closed cycle with buy signatures in the books (closing tx: {v['state']})"})
        elif not c["verified"]:
            bad = [r for r in c["rows"] if r["state"] != "ok"]
            mm = any(r["state"] in ("mismatch", "failed_on_chain") for r in bad)
            flags.append({**row, "kind": "MISMATCH" if mm else "unverified", "why": "not fully confirmed on-chain: " + "; ".join(f"{r['what']} {r['state']}" for r in bad)})
        elif e.get("net_profit_usdc") is not None and abs(float(e["net_profit_usdc"]) - c["net_usdc"]) > 0.01:
            flags.append({**row, "kind": "MISMATCH", "chain_net": c["net_usdc"], "why": "ledger P/L differs from chain by more than $0.01"})
    STATE.mkdir(exist_ok=True)
    save_json(STATE / "verify-cache.json", cache)       # only confirmed successes are cached
    good = sorted([c for c in cycles if c["verified"]], key=lambda c: c["close_time"] or 0)
    latest = load_json(PACKETS / "latest.json", {}) or {}
    show = bool(C["status"].get("show_address"))
    px, open_pl, coils = latest.get("price"), 0.0, []
    for w in C["longs"]:
        v = (latest.get("longs") or {}).get(w["name"]) or {"flat": True}
        ch = 0.0
        if not v.get("flat") and px:
            open_pl += v["held"] * px - v["committed"]
            ch = max(0.0, min(1.0, (px - v["avg"]) / (v["take"] - v["avg"]))) if px > v["avg"] else 0.0
        coils.append({"name": w["name"], "addr": short_addr(w["address"]), "address": w["address"] if show else None, "layers": 0 if v.get("flat") else v["layers"], "charge": ch, "short": False})
    s = latest.get("short") or {"flat": True}
    sch = 0.0
    if not s.get("flat") and px:
        open_pl += s["usdc_received"] - s["sold"] * px
        sch = max(0.0, min(1.0, (s["avg"] - px) / (s["avg"] - s["buy_to_close"]))) if px < s["avg"] else 0.0
    if C["short"].get("enabled") or not s.get("flat"):
        sa = wallet(C["short"].get("wallet", C["longs"][0]["name"]))["address"]
        coils.append({"name": "SHORT", "addr": short_addr(sa), "address": sa if show else None, "layers": 0 if s.get("flat") else s["layers"], "charge": sch, "short": True})
    first = min([c["first_time"] for c in good if c["first_time"]] or [0])
    nrows = sum(len(c["rows"]) for c in cycles)
    return {"ts": stamp(), "verified_trades": len(good), "wins": sum(1 for c in good if c["net_usdc"] > 0),
            "closed_pl_verified": r6(sum(c["net_usdc"] for c in good)), "open_pl_at_mark": r6(open_pl), "price": px,
            "days_running": (int((time.time() - first) // 86400) + 1) if first else 0,
            "fills_verified": sum(1 for c in cycles for r in c["rows"] if r["state"] == "ok"), "fills_checked": nrows,
            "closes_confirmed": confirmed, "ledger_rows": len(ledger), "ledger_net_total": r6(sum(float(e.get("net_profit_usdc") or 0) for e in ledger)),
            "flags": flags, "coils": coils, "latest_takes": [c["close_sig"] for c in good][::-1][:6],
            "cycles": cycles, "sol_usd": round(sol_px, 2)}

def status_post_text(rep):
    n, show = rep["verified_trades"], bool(C["status"].get("show_address"))
    if n:
        head = (f"Trinity Onion Coil: {n} trade{'s' * (n != 1)} verified on-chain, {rep['wins']} win{'s' * (rep['wins'] != 1)}, "
                f"closed P/L {rep['closed_pl_verified']:+.4f} USDC (verified), day {rep['days_running']}. #TrinityOnionCoil")
    else:
        head = f"Trinity Onion Coil: 0 verified trades yet. Local, on-chain, no AI agent. Day {max(rep['days_running'], 1)}. #TrinityOnionCoil"
    if show:
        head += " " + rep["coils"][0]["address"]
    text = head
    for sig in rep["latest_takes"][:3]:
        if len(text) + 1 + 14 + len(sig) < 280:
            text += "\n" + "solscan.io/tx/" + sig
    return text

def status_card(rep, path):
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
    W, H = 1200, 675
    def font(sz, bold=False):
        for f in (("arialbd.ttf" if bold else "arial.ttf"), ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")):
            try:
                return ImageFont.truetype(f, sz)
            except OSError:
                pass
        return ImageFont.load_default(sz)
    img = Image.new("RGB", (W, H), (5, 7, 18))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    g, d = ImageDraw.Draw(glow), ImageDraw.Draw(img)
    for y in range(H):
        d.line([(0, y), (W, y)], fill=(5 + y // 40, 7 + y // 50, 18 + y // 22))
    cols = [(46, 242, 255), (155, 123, 255), (255, 61, 242), (61, 255, 154), (255, 201, 77)]
    coils = rep["coils"][:5]
    cw = 150
    for i, c in enumerate(coils):
        col = (255, 77, 109) if c["short"] else cols[i % len(cols)]
        x0, base = 50 + i * (cw + 14), 450
        d.rounded_rectangle([x0 + 20, base + 6, x0 + cw - 20, base + 16], 3, fill=(24, 32, 66))
        for k in range(8):
            y = base - k * 21
            on = k < c["layers"]
            d.arc([x0 + 38, y - 14, x0 + cw - 38, y + 6], 0, 180, fill=col if on else (38, 48, 88), width=4 if on else 2)
            if on:
                g.arc([x0 + 38, y - 14, x0 + cw - 38, y + 6], 0, 180, fill=col, width=7)
        ty, th = base - 8 * 21 - 12, 2 + int(c["charge"] * 4)
        d.ellipse([x0 + 8, ty - 14, x0 + cw - 8, ty + 14], outline=col, width=th)
        g.ellipse([x0 + 8, ty - 14, x0 + cw - 8, ty + 14], outline=tuple(int(v * (0.3 + 0.7 * c["charge"])) for v in col), width=th + 5)
        d.text((x0 + cw // 2, base + 32), f"{c['name']}  {int(c['charge'] * 100)}%", fill=col, font=font(17, True), anchor="mt")
        d.text((x0 + cw // 2, base + 56), f"{c['layers']}/8 layers" if c["layers"] else "flat", fill=(123, 136, 184), font=font(14), anchor="mt")
        d.text((x0 + cw // 2, base + 76), c["addr"], fill=(90, 100, 140), font=font(13), anchor="mt")
    img = ImageChops.add(img, glow.filter(ImageFilter.GaussianBlur(9)))
    d = ImageDraw.Draw(img)
    d.text((50, 34), "TRINITY ONION COIL", fill=(46, 242, 255), font=font(40, True))
    d.text((52, 86), "local script | no AI agent | all on-chain", fill=(123, 136, 184), font=font(18))
    n = rep["verified_trades"]
    badge = f"VERIFIED ON-CHAIN: {n} TRADE{'S' * (n != 1)}" if n else "0 VERIFIED TRADES"
    bc = (61, 255, 154) if n else (255, 201, 77)
    d.rounded_rectangle([W - 470, 36, W - 50, 88], 26, outline=bc, width=3)
    d.text((W - 260, 62), badge, fill=bc, font=font(22, True), anchor="mm")
    px0 = 50 + len(coils) * (cw + 14) + 20
    def stat(y, label, val, col=(217, 227, 255)):
        d.text((px0, y), label, fill=(123, 136, 184), font=font(17))
        d.text((W - 50, y - 4), val, fill=col, font=font(28, True), anchor="ra")
    pl, op = rep["closed_pl_verified"], rep["open_pl_at_mark"]
    pc = lambda v: (61, 255, 154) if v > 0 else ((255, 77, 109) if v < 0 else (217, 227, 255))
    stat(150, "Closed P/L (verified)", f"{pl:+.4f} USDC", pc(pl))
    stat(205, "Open P/L at mark", f"{op:+.4f} USDC", pc(op))
    stat(260, "Verified trades / wins", f"{n} / {rep['wins']}")
    stat(315, "Days running", str(rep["days_running"]))
    stat(370, "Fills confirmed on-chain", f"{rep['fills_verified']} of {rep['fills_checked']}")
    if rep["flags"]:
        d.text((px0, 428), f"{len(rep['flags'])} of {rep['ledger_rows']} ledger rows not fully verified", fill=(255, 201, 77), font=font(16))
    d.text((px0, 470), "Latest verified takes (solscan.io/tx/...)", fill=(123, 136, 184), font=font(15))
    for i, sig in enumerate(rep["latest_takes"][:3]):
        d.text((px0, 496 + i * 22), sig[:10] + ".." + sig[-8:], fill=(46, 242, 255), font=font(15))
    if not rep["latest_takes"]:
        d.text((px0, 496), "none yet", fill=(90, 100, 140), font=font(15))
    d.line([(50, 612), (W - 50, 612)], fill=(28, 37, 71), width=2)
    d.text((50, 630), "#TrinityOnionCoil   |   not financial advice   |   not a forecast", fill=(123, 136, 184), font=font(16))
    if C["status"].get("show_address"):       # opt-in only: status.show_address true in config.json
        d.text((W - 50, 630), rep["coils"][0]["address"], fill=(90, 100, 140), font=font(13), anchor="ra")
    img.save(path)

def status_post():
    rep = status_report()
    out = PACKETS / "status"
    out.mkdir(parents=True, exist_ok=True)
    post = status_post_text(rep)
    save_json(out / "latest.json", rep)
    (out / "post.txt").write_text(post + "\n", encoding="utf-8")
    links = [f"{c['wallet']} {c['side']} close {c['net_usdc']:+.4f} https://solscan.io/tx/{c['close_sig']}" for c in rep["cycles"] if c["verified"]]
    (out / "links.txt").write_text("\n".join(links) + ("\n" if links else ""), encoding="utf-8")
    png = out / "latest.png"
    try:
        status_card(rep, png)
        status_card(rep, out / f"{now_local():%Y-%m-%d-%H%M}.png")
    except ImportError:
        png = None
        print("Pillow is not installed, so no PNG card. Run: pip install pillow  (the post text was still written)")
    print(f"verified trades {rep['verified_trades']} | wins {rep['wins']} | closed P/L (verified) {rep['closed_pl_verified']:+.6f} USDC | "
          f"open P/L at mark {rep['open_pl_at_mark']:+.6f} | fills confirmed {rep['fills_verified']}/{rep['fills_checked']} | flagged ledger rows {len(rep['flags'])}")
    for f in rep["flags"]:
        print("  FLAG", f["kind"], (f.get("sig") or "")[:10], f["why"])
    print(f"post ({len(post)} chars) -> {out / 'post.txt'}" + (f"\ncard -> {png}" if png else ""))
    print("---\n" + post)
    return rep


# ---------------------------------------------------------------- offline tests + entry point
def math_test():
    """Offline arithmetic check. No keys, no network."""
    C["gap_mult"] = 1.25
    assert abs(gap_for(0.03, 1) - 0.03) < 1e-12 and abs(gap_for(0.03, 2) - 0.0375) < 1e-12 and abs(gap_for(0.03, 3) - 0.046875) < 1e-12
    sizes = C["sizes"]
    assert sizes == [0.12, 0.18, 0.27, 0.40, 0.61, 0.91, 1.37, 2.05] and abs(sum(sizes) - 5.91) < 1e-9
    take = long_take_formula(0.25, 1.0, 0.01, 1, 80.0)          # 0.25*(1.011) + 2*3*10000*80/1e9
    assert abs(take - (0.25 * 1.011 + 2 * 3 * 10000 * 80 / 1e9)) < 1e-12 and take > 0.25 * 1.011
    btc = short_buyback_formula(0.25, 1.0, 0.01, 1, 80.0)
    assert btc < 0.25 * (1 - 0.01 - SLIP) + 1e-12
    pend = ledger_pending([{"kind": "take_split", "from": "L1", "to_reserve_pending": 0.2}, {"kind": "forward_reserve", "from": "L1", "usdc": 0.05}])
    assert pend == {"L1": 0.15}
    s3 = short_take_split(0.3)
    assert s3 == {"to_longs_earmarked": 0.1, "to_reserve_pending": 0.1, "to_short_kept": 0.1} and ledger_pending([{"kind": "short_split", "from": "L1", **s3}]) == {"L1": 0.1}
    l3 = long_take_split(0.3)
    assert l3 == {"to_short_kept": 0.1, "to_reserve_pending": 0.1, "to_long_kept": 0.1} and ledger_pending([{"kind": "take_split", "from": "L2", **l3}]) == {"L2": 0.1}
    assert long_take_split(0.3, reserve_on=False)["to_long_kept"] == 0.2 and abs(sum(long_take_split(0.07).values()) - 0.07) < 1e-12
    book = {"onions": [{"id": 1, "status": "open", "layers": [{"status": "open", "spent": 0.12, "token": 0.5, "fill_price": 0.24}]}]}
    v = long_view({"name": "L1", "take_pct": 1.0, "base_gap_pct": 3.0}, book, 80.0)
    assert v["layers"] == 1 and abs(v["next_add"] - 0.24 * 0.97) < 1e-9 and v["take"] > v["avg"]
    closed = {"status": "closed", "layers": [{"status": "open", "token": 1, "usdc": 0.25, "fill_price": 0.25}]}
    sv = short_view(closed, 80.0)          # a closed short reopens a 0.12 starter at market (not at an old add line)
    assert sv["flat"] and sv["next_size"] == 0.12 and not sv["sell_to_open"]
    keep, C["auto_open"] = C["auto_open"], True
    lim, why = short_starter(sv, 0.22, 5.0, 20.0, 0.33)
    assert why is None and abs(lim - 0.22 * 0.997) < 1e-12
    assert short_starter({**sv, "sell_to_open": 0.30}, 0.22, 5.0, 20.0, 0.33) == (None, None)       # a price line you set still wins
    assert short_starter(sv, 0.22, 5.0, 0.30, 0.33)[1] and short_starter(sv, 0.22, 0.1, 20.0, 0.33)[1]   # 33% cap, free inventory
    C["auto_open"] = False
    assert short_starter(sv, 0.22, 5.0, 20.0, 0.33) == (None, None)
    C["auto_open"] = keep
    print("math-test OK: ladder sizes, x1.25 gaps, fee-inclusive take and buy-to-close lines, profit-forward ledger, long and short take thirds, closed short reopens at market")

DEFAULT_WALLETS = {"L1": (1.0, 3.0), "L2": (1.5, 4.0), "L3": (2.0, 5.0)}

def save_key(name, text):
    """Validate a base58 private key for NEW wallet <name> and save it as keys/<name>.json (never overwrites).
    Writes only the public address into config.json and returns it. The key is never printed or logged."""
    from solders.keypair import Keypair
    cfg = load_json(CONFIG)
    if cfg is None:
        raise SystemExit("config.json not found")
    w = next((w for w in cfg.get("longs", []) if w["name"] == name), None)
    if w is None:
        if name not in DEFAULT_WALLETS:
            raise SystemExit(f"no wallet named {name} in config.json longs[] (L1, L2 and L3 are added for you)")
        tp, gp = DEFAULT_WALLETS[name]
        w = {"name": name, "address": "", "key_file": f"keys/{name}.json", "take_pct": tp, "base_gap_pct": gp, "enabled": True}
        cfg.setdefault("longs", []).append(w)
    path = BASE / w["key_file"]
    if path.exists():
        raise SystemExit(f"{w['key_file']} already exists; refusing to overwrite it")
    try:
        kp = Keypair.from_base58_string((text or "").strip())
    except Exception:
        raise SystemExit("that is not a valid base58 private key") from None
    path.parent.mkdir(exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(list(bytes(kp)), f)
    w["address"] = str(kp.pubkey())
    save_json(CONFIG, cfg)
    return w["address"], w["key_file"]

def import_key(name, allow_empty=False):
    """Hidden prompt for the base58 private key of a NEW wallet, then save_key()."""
    from getpass import getpass
    text = getpass("Paste the private key (hidden, nothing shows), then press Enter (Enter alone skips): " if allow_empty else
                   "Paste the private key (hidden, nothing shows), then press Enter: ")
    if allow_empty and not text.strip():
        print("no key entered, nothing saved")
        return
    addr, kf = save_key(name, text)
    print(f"saved {kf} and wrote the address into config.json: {addr}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--math-test", action="store_true")
    ap.add_argument("--set-live", choices=["on", "off"])
    ap.add_argument("--allow-empty", action="store_true", help="with --import-key: pressing Enter alone skips instead of failing")
    ap.add_argument("--yes", action="store_true", help="skip the typed LIVE confirmation for --set-live on")
    ap.add_argument("--import-key", metavar="NAME")
    ap.add_argument("--status-post", action="store_true")
    args = ap.parse_args()
    if args.math_test:
        math_test(); return
    if args.import_key:
        import_key(args.import_key, args.allow_empty); return
    cfg = load_json(CONFIG)
    if cfg is None:
        raise SystemExit("config.json not found: create it from the article first")
    if args.set_live:
        if args.set_live == "on" and not args.yes:
            if not sys.stdin.isatty() or input('Live trading sends real swaps from your wallet. Type LIVE to confirm: ').strip() != "LIVE":
                raise SystemExit("not confirmed: live stays OFF (type LIVE at the prompt, or add --yes)")
        cfg["live"] = args.set_live == "on"
        save_json(CONFIG, cfg)
        print(json.dumps({"live": cfg["live"]})); return
    configure(cfg)
    if args.status_post:
        status_post(); return
    live = args.live and bool(cfg.get("live")) and not args.dry_run and not args.self_test
    if args.live and not cfg.get("live"):
        print('live is OFF in config.json (turn it on with --set-live on): running as a dry-run.')
    if live and (C.get("no_addr") or not all((BASE / w["key_file"]).exists() for w in C["longs"] if w.get("enabled", True))):
        print("live trading needs a key file: running as a dry-run.")
        live = False
    STATE.mkdir(exist_ok=True)
    if LOCK.exists() and time.time() - LOCK.stat().st_mtime < 600:
        print("another run in progress"); return
    LOCK.write_text(stamp())
    try:
        p = run(live, self_test=args.self_test)
        print(json.dumps(compact_line(p), separators=(",", ":")))
    except Exception as e:
        err = {"ts": stamp(), "mode": "error", "errors": [f"{type(e).__name__}: {str(e)[:500]}"]}
        PACKETS.mkdir(exist_ok=True)
        append_jsonl(PACKETS / f"{now_local():%Y-%m-%d}.jsonl", err)
        log("FATAL " + traceback.format_exc()[-1500:])
        print(json.dumps(err))
        sys.exit(1)
    finally:
        try:
            LOCK.unlink()
        except FileNotFoundError:
            pass

if __name__ == "__main__":
    main()

@@@ config.json 346e31d8392ed5c1
{
  "live": false,
  "timezone": "America/New_York",
  "rpc_url": "https://solana-rpc.publicnode.com",
  "jupiter_api": "https://lite-api.jup.ag",
  "token": {"symbol": "JUP", "mint": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", "decimals": 6},
  "ladder": {"sizes_usdc": [0.12, 0.18, 0.27, 0.40, 0.61, 0.91, 1.37, 2.05], "gap_mult": 1.25, "starter_trigger_pct": 1.0},
  "fees": {"slippage_bps": 10, "max_priority_lamports": 5000, "min_sol_per_wallet": 0.01},
  "auto_open_starters": true,
  "status": {"show_address": false},
  "longs": [
    {"name": "L1", "address": "", "key_file": "keys/L1.json", "take_pct": 1.0, "base_gap_pct": 3.0, "enabled": true},
    {"name": "L2", "address": "", "key_file": "keys/L2.json", "take_pct": 1.5, "base_gap_pct": 4.0, "enabled": true},
    {"name": "L3", "address": "", "key_file": "keys/L3.json", "take_pct": 2.0, "base_gap_pct": 5.0, "enabled": true}
  ],
  "reserve": {"address": "", "forward_batch_usd": 0.25, "alert_usd": 1.0},
  "short": {"enabled": false, "wallet": "L1", "sell_to_open_price": null, "take_pct": 1.0, "base_gap_pct": 3.0, "cap_pct_of_funds": 33}
}

@@@ requirements.txt 769d463e5463f296
httpx>=0.27
solders>=0.21
tzdata>=2024.1
pillow>=10.0

@@@ run_onion.cmd ca25d31ca86adf3a
@echo off
REM Task Scheduler wrapper. It trades live ONLY if config.json says "live": true (control panel switch or --set-live on). Otherwise it is a dry-run.
cd /d "%~dp0"
if not exist logs mkdir logs
".venv\Scripts\python.exe" onion_runner.py --live >> logs\scheduler.log 2>&1

@@@ run_onion.sh ef1a3399b372a832
#!/usr/bin/env bash
# cron wrapper (every 5 min: */5 * * * * /full/path/run_onion.sh). Trades live ONLY if config.json says "live": true (--set-live on); otherwise a dry-run.
cd "$(dirname "$0")" || exit 1
mkdir -p logs
./.venv/bin/python onion_runner.py --live >> logs/scheduler.log 2>&1

@@@ LICENSE d9e4b9c3684760b8
MIT License. Copyright (c) 2026 Onion Runner contributors.
Permission is hereby granted, free of charge, to any person obtaining a copy of this software, to use, copy, modify, merge, publish, distribute, sublicense, and/or sell it, provided this notice is included.
THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND. IN NO EVENT SHALL THE AUTHORS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY ARISING FROM THE USE OF THE SOFTWARE. NOT FINANCIAL ADVICE.
'''


main()
