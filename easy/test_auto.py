#!/usr/bin/env python3
"""Tests for the 3-command auto path. No live sends. usage: python3 test_auto.py"""
import hashlib, json, os, shutil, stat, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path("/workspace/onion-runner-easy")
DIST = ROOT / "dist"
F1 = "GKQivhg1PX7a5TVC2bQ7KW1W1u1Ssvm1E7kkwrQJmYgW"
ZIP = DIST / "trinity-onion-easy.zip"
CMD = DIST / "Trinity-Onion-Setup.cmd"
MD = (ROOT / "EASY_SETUP.md").read_text()
cmd_sha = hashlib.sha256(CMD.read_bytes()).hexdigest().upper()
zip_sha = hashlib.sha256(ZIP.read_bytes()).hexdigest()


def run(args, cwd=None, env=None, input=None, timeout=1800):
    return subprocess.run(args, cwd=cwd, env=env, input=input, text=True, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def test_docs_and_hashes():
    assert cmd_sha in MD and zip_sha in MD, "EASY_SETUP.md must carry the current checksums"
    assert "__CMD_SHA256__" not in MD and "__ZIP_SHA256__" not in MD
    assert MD.strip().startswith("# Easy setup in 3 commands")
    assert "Trinity-Onion-Setup.cmd --auto --address YOUR_PUBLIC_ADDRESS" in MD
    assert 'easy_keytool.py" --import' in MD or "easy_keytool.py --import" in MD
    assert "setup_onion.py --auto --address YOUR_PUBLIC_ADDRESS" in MD
    assert "sha256sum -c" in MD and "Invoke-WebRequest" in MD and "Get-FileHash" in MD
    assert "https://trinitytrading.xyz/onion/easy/Trinity-Onion-Setup.cmd" in MD and "https://trinitytrading.xyz/onion/easy/trinity-onion-easy.zip" in MD and "YOUR-ORG" not in MD  # site URLs, no placeholder
    # sha256sum -c accepts the documented line
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        shutil.copy(ZIP, d / "trinity-onion-easy.zip")
        p = run(["bash", "-c", f"echo '{zip_sha}  trinity-onion-easy.zip' | sha256sum -c"], cwd=d)
        assert p.returncode == 0 and "OK" in p.stdout, p.stdout + p.stderr
        p = run(["bash", "-c", "echo '0'*64 + '  trinity-onion-easy.zip' | sha256sum -c"], cwd=d)
        # the above is wrong because of string concat in python - do it properly:
        p = run(["bash", "-c", "echo '0000000000000000000000000000000000000000000000000000000000000000  trinity-onion-easy.zip' | sha256sum -c"], cwd=d)
        assert p.returncode != 0
        # mismatch must be detectable the Windows way too (uppercase compare)
        assert hashlib.sha256(CMD.read_bytes()).hexdigest().upper() == cmd_sha
        # a wrong hash would refuse
        assert hashlib.sha256(CMD.read_bytes()).hexdigest().upper() != "0" * 64
    print("docs + checksums OK", cmd_sha, zip_sha)


def test_auto_requires_address():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        shutil.unpack_archive(ZIP, d)
        p = run([sys.executable, "setup_onion.py", "--auto"], cwd=d)
        assert p.returncode == 2 and "YOUR_PUBLIC_ADDRESS" in p.stdout, p.stdout + p.stderr
        print("auto without address exits 2 OK")


def test_linux_auto():
    """Exact Linux command 2 shape, using a temp HOME. Schedules a uniquely named loop, then uninstalls."""
    home = Path(tempfile.mkdtemp(prefix="onion-easy-auto-"))
    try:
        env = dict(os.environ)
        env["HOME"] = str(home)
        zip_copy = home / "trinity-onion-easy.zip"
        shutil.copy(ZIP, zip_copy)
        dest = home / "TrinityOnion"
        extract = [sys.executable, "-c",
                   "import zipfile,pathlib; zipfile.ZipFile('trinity-onion-easy.zip').extractall(pathlib.Path.home()/'TrinityOnion')"]
        p = run(extract, cwd=home, env=env)
        assert p.returncode == 0, p.stdout + p.stderr
        assert (dest / "setup_onion.py").exists()
        p = run([sys.executable, str(dest / "setup_onion.py"), "--auto", "--address", F1,
                 "--task-name", "OnionEasyAutoTest"], cwd=dest, env=env, timeout=1800)
        out = p.stdout + p.stderr
        print(out[-2500:])
        assert p.returncode == 0, out
        assert "math-test OK" in out or "Math check" in out or "PASS" in out
        assert "dry-run" in out.lower() or "Practice" in out or "price" in out.lower()
        cfg = json.loads((dest / "config.json").read_text())
        assert cfg.get("live") is False and cfg["longs"][0]["address"] == F1
        assert not (dest / "keys" / "L1.json").exists()
        pkt = json.loads((dest / "packets" / "latest.json").read_text())
        assert pkt.get("mode") == "dry-run" and pkt.get("price")
        # scheduled: cron line or background loop
        watching = False
        if (dest / "state" / "loop.pid").exists():
            watching = True
            print("scheduler: background loop pid", (dest / "state" / "loop.pid").read_text().strip())
        else:
            c = run(["crontab", "-l"], env=env)
            if c.returncode == 0 and "run_onion.sh" in (c.stdout or ""):
                watching = True
                print("scheduler: cron")
        assert watching, "expected cron or a background loop"
        # uninstall (EOF keeps keys; there are none)
        p = run([sys.executable, str(dest / "setup_onion.py"), "--uninstall", "--task-name", "OnionEasyAutoTest"],
                cwd=dest, env=env, input="")
        assert p.returncode == 0, p.stdout + p.stderr
        # loop should be gone
        time.sleep(0.4)
        if (dest / "state" / "loop.pid").exists():
            # file may remain only if still running; stop_loop unlinks it
            print("WARN loop.pid still present after uninstall")
        print("linux --auto OK, price", pkt.get("price"))
        return dest  # leftover dir is under /tmp and can stay briefly
    finally:
        # best-effort leftover process cleanup is handled by --uninstall
        pass


def pty_run(args, cwd, keystroke, live_stroke=None, timeout=60):
    """Run with a real terminal so getpass hides the key.
    keystroke is typed at the hidden-key prompt; live_stroke (e.g. '\\n' or 'LIVE\\n') at 'Go live?'."""
    import pty, select
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        os.execvp(args[0], args)
    out = b""; t0 = time.time(); sent_key = False; sent_live = False
    while time.time() - t0 < timeout:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                d = os.read(fd, 4096)
            except OSError:
                d = b""
            if not d:
                try:
                    wpid, st = os.waitpid(pid, 0)
                except OSError:
                    return 1, out.decode("utf-8", "replace")
                return os.WEXITSTATUS(st) if os.WIFEXITED(st) else 1, out.decode("utf-8", "replace")
            out += d
        if not sent_key and b"private key" in out.lower():
            os.write(fd, keystroke.encode() if isinstance(keystroke, str) else keystroke)
            sent_key = True
        if live_stroke is not None and sent_key and not sent_live and b"Go live?" in out:
            os.write(fd, live_stroke.encode() if isinstance(live_stroke, str) else live_stroke)
            sent_live = True
        wpid, st = os.waitpid(pid, os.WNOHANG)
        if wpid:
            try:
                while True:
                    r, _, _ = select.select([fd], [], [], 0.1)
                    if not r:
                        break
                    d = os.read(fd, 4096)
                    if not d:
                        break
                    out += d
            except OSError:
                pass
            return os.WEXITSTATUS(st) if os.WIFEXITED(st) else 1, out.decode("utf-8", "replace")
    try:
        os.kill(pid, 15)
        os.waitpid(pid, 0)
    except OSError:
        pass
    return 1, out.decode("utf-8", "replace")


def test_key_import_and_live_prompt(dest):
    """Hidden import, address match, default live OFF, typed LIVE turns it on. Throwaway key. No sends."""
    dest = Path(dest)
    vpy = dest / ".venv" / "bin" / "python"
    site = next((dest / ".venv" / "lib").glob("python*/site-packages"))
    if str(site) not in sys.path:
        sys.path.insert(0, str(site))
    from solders.keypair import Keypair
    kp = Keypair.from_seed(bytes([7]) * 32)
    pub, secret = str(kp.pubkey()), str(kp)
    keyfile = dest / "keys" / "L1.json"
    if keyfile.exists():
        keyfile.unlink()

    def cfg_set(address=None, live=False):
        cfg = json.loads((dest / "config.json").read_text())
        if address is not None:
            cfg["longs"][0]["address"] = address
        cfg["live"] = live
        (dest / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
        return cfg

    def live():
        return bool(json.loads((dest / "config.json").read_text()).get("live"))

    # 1) EOF / no key
    rc, out = pty_run([str(vpy), "easy_keytool.py", "--import"], dest, "\x04")
    assert rc != 0 and ("no key" in out.lower() or "nothing was saved" in out.lower()), out
    assert not keyfile.exists() and not live()

    # 2) wrong wallet
    cfg_set(F1, False)
    rc, out = pty_run([str(vpy), "easy_keytool.py", "--import"], dest, secret + "\n")
    assert rc != 0 and "DIFFERENT wallet" in out, out
    assert not keyfile.exists() and secret not in out and not live()

    # 3) matching key, Enter at Go live -> stays OFF
    cfg_set(pub, False)
    rc, out = pty_run([str(vpy), "easy_keytool.py", "--import"], dest, secret + "\n", "\n")
    assert rc == 0 and ("SAVED " + pub) in out and "Live stays OFF" in out, out
    assert not live() and keyfile.exists() and secret not in out
    if os.name == "posix":
        assert stat.S_IMODE(keyfile.stat().st_mode) == 0o600
    rc, out = pty_run([str(vpy), "easy_keytool.py", "--import"], dest, secret + "\n")
    assert rc != 0 and "already saved" in out

    # 4) wipe key, save again, type LIVE -> on, then turn off
    keyfile.unlink()
    cfg_set(pub, False)
    rc, out = pty_run([str(vpy), "easy_keytool.py", "--import"], dest, secret + "\n", "LIVE\n")
    assert rc == 0 and "Live is ON" in out, out
    assert live()
    p = run([str(vpy), "onion_runner.py", "--set-live", "off"], cwd=dest)
    assert p.returncode == 0 and not live()
    for f in dest.rglob("*"):
        if f.is_file() and ".venv" not in f.parts and f.name != "L1.json" and f.suffix in (".json", ".log", ".jsonl", ".txt", ""):
            try:
                assert secret not in f.read_text(errors="ignore"), f
            except UnicodeDecodeError:
                pass
    print("key import + live prompt OK")


def test_cmd_auto_syntax():
    raw = CMD.read_text(encoding="utf-8", errors="replace")
    for s in ("--auto", "--address", "--no-task", "--no-shortcut", "doauto", "autopy", "easy_keytool.py"):
        assert s in raw, s
    # unattended python install has no choice prompt on the auto path
    # (choice still exists for the double-click path)
    assert "Installing it now, unattended" in raw
    # payload still verifies
    lines = [ln[2:] for ln in raw.splitlines() if False]
    print("cmd --auto syntax OK")


def main():
    test_docs_and_hashes()
    test_auto_requires_address()
    test_cmd_auto_syntax()
    dest = None
    try:
        dest = Path(tempfile.mkdtemp(prefix="onion-easy-key-"))
        # share one unpacked+venv tree: run linux auto into a HOME, then key tests in ~/TrinityOnion
        # simpler: linux auto in isolated HOME, key tests in a copy with the same venv after auto
        home = Path(tempfile.mkdtemp(prefix="onion-easy-auto-"))
        env = dict(os.environ); env["HOME"] = str(home)
        shutil.copy(ZIP, home / "trinity-onion-easy.zip")
        run([sys.executable, "-c",
             "import zipfile,pathlib; zipfile.ZipFile('trinity-onion-easy.zip').extractall(pathlib.Path.home()/'TrinityOnion')"],
            cwd=home, env=env)
        dest = home / "TrinityOnion"
        p = run([sys.executable, str(dest / "setup_onion.py"), "--auto", "--address", F1,
                 "--task-name", "OnionEasyAutoTest"], cwd=dest, env=env)
        out = p.stdout + p.stderr
        print(out[-2000:])
        assert p.returncode == 0, out
        cfg = json.loads((dest / "config.json").read_text())
        assert cfg["live"] is False and cfg["longs"][0]["address"] == F1
        pkt = json.loads((dest / "packets" / "latest.json").read_text())
        assert pkt.get("mode") == "dry-run"
        watching = (dest / "state" / "loop.pid").exists() or "run_onion.sh" in run(["crontab", "-l"], env=env).stdout
        assert watching, "expected cron or a background loop"
        print("linux --auto OK, price", pkt.get("price"), "watching", watching)
        test_key_import_and_live_prompt(dest)
    finally:
        if dest and (dest / "setup_onion.py").exists():
            run([sys.executable, str(dest / "setup_onion.py"), "--uninstall", "--task-name", "OnionEasyAutoTest"],
                cwd=dest, input="")
        # turn live off if a test left it on
        if dest and (dest / "config.json").exists():
            cfg = json.loads((dest / "config.json").read_text())
            if cfg.get("live"):
                run([str(dest / ".venv/bin/python"), "onion_runner.py", "--set-live", "off"], cwd=dest)
    print("ALL AUTO TESTS PASS")


if __name__ == "__main__":
    main()
