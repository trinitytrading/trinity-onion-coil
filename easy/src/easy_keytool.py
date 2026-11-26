#!/usr/bin/env python3
"""
Trinity Onion Easy: key saver. Run by easy_gui.py or as command 3 of the 3-command setup. Read it before you trust it.

  easy_keytool.py --import          hidden prompt for the key, then offers Go live (type LIVE; Enter leaves it OFF)
  easy_keytool.py --stdin           reads ONE private key (base58 text) from standard input (no live prompt)
  easy_keytool.py --file PATH       reads an existing Solana keypair JSON file (a list of 64 numbers)

It saves the key exactly as `onion_runner.py --import-key L1` does: it calls the runner's own save_key(), which writes
keys/L1.json on THIS computer (never overwriting one) and puts only the PUBLIC address in config.json.
Extra safety here: if config.json already has an address for L1, the key must match it or nothing is saved.
It prints only the public address or a short plain-English error. It never prints, logs or sends a key or seed,
never makes a key, and never touches the network. Live trading stays OFF unless you type LIVE after a successful save.
"""
import json, os, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
NAME = "L1"


def fail(msg):
    print("ERROR: " + msg)
    sys.exit(1)


def read_key(args):
    if args[:1] == ["--import"]:
        from getpass import getpass
        try:
            text = getpass("Paste the private key (hidden, nothing shows), then press Enter: ")
        except (EOFError, KeyboardInterrupt):
            fail("no key was given; nothing was saved and live stays OFF")
        return (text or "").strip(), True
    if args[:1] == ["--stdin"]:
        return (sys.stdin.readline() or "").strip(), False
    if args[:1] == ["--file"] and len(args) == 2:
        try:
            raw = json.loads(Path(args[1]).read_text(encoding="utf-8"))
            secret = raw if isinstance(raw, list) else (raw.get("secretKey") or raw.get("secret_key"))
            if not (isinstance(secret, list) and len(secret) == 64 and all(isinstance(x, int) and 0 <= x < 256 for x in secret)):
                raise ValueError
            from solders.keypair import Keypair
            text = str(Keypair.from_bytes(bytes(secret)))      # base58 form, what save_key() accepts
            del secret, raw
            return text, False
        except Exception:
            fail("that file is not a Solana keypair file (it should hold a list of 64 numbers)")
    fail("usage: easy_keytool.py --import  |  --stdin  |  --file PATH")


def save(text):
    if not text:
        fail("no key was given")
    try:
        from solders.keypair import Keypair
        pub = str(Keypair.from_base58_string(text).pubkey())
    except Exception:
        fail("that is not a valid private key")
    try:
        cfg = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    except Exception:
        fail("run the setup first (--auto --address YOUR_PUBLIC_ADDRESS), then add your key")
    w = next((w for w in cfg.get("longs", []) if w.get("name") == NAME), None)
    if w and w.get("address") and w["address"] != pub:
        fail("this key belongs to a DIFFERENT wallet than the address already saved. Nothing was saved. "
             "Use the key of the wallet whose address is in config.json, or run setup again with that wallet's address")
    try:
        import onion_runner as R
        addr, kf = R.save_key(NAME, text)
    except SystemExit as e:
        msg = str(e.code) if isinstance(e.code, str) else ""
        fail("a key for this wallet is already saved here; nothing was changed" if "already exists" in msg else "could not save the key")
    except Exception:
        fail("could not save the key")
    print("SAVED " + addr)
    return addr


def offer_live():
    """Live stays OFF unless the user types the exact word LIVE. Enter, EOF or anything else leaves it off."""
    print("Live trading is OFF (practice only). It will not send anything unless you turn it on.")
    print("To turn live on now, type LIVE and press Enter. Press Enter alone to stay in practice mode.")
    try:
        typed = input("Go live? ").strip() if sys.stdin.isatty() else ""
    except (EOFError, KeyboardInterrupt):
        typed = ""
    if typed != "LIVE":
        print("Live stays OFF.")
        return False
    py = sys.executable
    p = subprocess.run([py, str(HERE / "onion_runner.py"), "--set-live", "on", "--yes"],
                       cwd=str(HERE), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        fail("could not turn live on: " + ((p.stdout or "") + (p.stderr or "")).strip()[-200:])
    print("Live is ON. You can turn it off any time:  python onion_runner.py --set-live off")
    return True


def main():
    text, prompt_live = read_key(sys.argv[1:])
    save(text)
    if prompt_live:
        offer_live()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        print("ERROR: could not read the key")
        sys.exit(1)
