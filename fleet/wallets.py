"""Local Solana wallet generation, import, and key ownership helpers.

Private keys are written only to gitignored keys/<ship>.json with 0600 permissions
on POSIX. Public addresses alone go into config/state. This module never prints,
logs, or transmits secret key material.
"""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

from fleet.allocator import path_spec, ship_name

B58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


class WalletError(ValueError):
    pass


def _b58encode(data: bytes) -> str:
    n = int.from_bytes(data, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = ALPHABET[r] + out
    pad = 0
    for b in data:
        if b == 0:
            pad += 1
        else:
            break
    return "1" * pad + (out or "1")


def _b58decode(text: str) -> bytes:
    n = 0
    for ch in text:
        n = n * 58 + ALPHABET.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = 0
    for ch in text:
        if ch == "1":
            pad += 1
        else:
            break
    return b"\x00" * pad + raw


def generate_keypair():
    """Return (pubkey, secret64, base58_secret). Prefers solders, then PyNaCl, then a local fallback."""
    try:
        from solders.keypair import Keypair
        kp = Keypair()
        secret = bytes(kp)
        return str(kp.pubkey()), secret, str(kp)
    except ImportError:
        pass
    try:
        from nacl.signing import SigningKey
        sk = SigningKey.generate()
        secret = bytes(sk) + bytes(sk.verify_key)
        return _b58encode(bytes(sk.verify_key)), secret, _b58encode(secret)
    except ImportError:
        pass
    raise WalletError("install solders (pip install -r requirements.txt) to generate Solana wallets")


def keypair_from_base58(secret_b58: str):
    text = (secret_b58 or "").strip()
    try:
        from solders.keypair import Keypair
        kp = Keypair.from_base58_string(text)
        return str(kp.pubkey()), bytes(kp), str(kp)
    except ImportError:
        try:
            from nacl.signing import SigningKey
            raw = _b58decode(text)
            if len(raw) == 64:
                sk = SigningKey(raw[:32])
                return _b58encode(bytes(sk.verify_key)), raw[:32] + bytes(sk.verify_key), text
            if len(raw) == 32:
                sk = SigningKey(raw)
                secret = raw + bytes(sk.verify_key)
                return _b58encode(bytes(sk.verify_key)), secret, _b58encode(secret)
        except ImportError:
            pass
        raise WalletError("install solders to import a base58 private key")
    except Exception as e:
        raise WalletError("that is not a valid base58 private key") from e


def valid_pubkey(address: str) -> bool:
    if not address or not B58.match(address):
        return False
    try:
        from solders.pubkey import Pubkey
        Pubkey.from_string(address)
        return True
    except ImportError:
        return True
    except Exception:
        return False


def keys_dir(base: Path) -> Path:
    d = Path(base) / "keys"
    d.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(d, 0o700)
    return d


def key_path(base: Path, ship: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", ship or ""):
        raise WalletError("invalid ship name")
    return keys_dir(base) / f"{ship}.json"


def write_key_file(base: Path, ship: str, secret64: bytes) -> Path:
    if len(secret64) != 64:
        raise WalletError("secret key must be 64 bytes")
    path = key_path(base, ship)
    if path.exists():
        raise WalletError(f"keys/{ship}.json already exists; refusing to overwrite")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(list(secret64), f)
    if os.name == "posix":
        os.chmod(path, 0o600)
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & 0o077:
            raise WalletError(f"keys/{ship}.json is readable by others")
    return path


def read_secret64(base: Path, ship: str) -> bytes:
    path = key_path(base, ship)
    if not path.exists():
        raise WalletError(f"no local key file for {ship}")
    if os.name == "posix" and (path.stat().st_mode & 0o077):
        raise WalletError(f"key file for {ship} is readable by others")
    raw = json.loads(path.read_text(encoding="utf-8"))
    secret = raw if isinstance(raw, list) else (raw.get("secretKey") or raw.get("secret_key"))
    if not isinstance(secret, list) or len(secret) != 64:
        raise WalletError(f"key file for {ship} is not a 64-number keypair")
    return bytes(secret)


def secret_base58(base: Path, ship: str) -> str:
    secret = read_secret64(base, ship)
    try:
        from solders.keypair import Keypair
        return str(Keypair.from_bytes(secret))
    except ImportError:
        return _b58encode(secret)


def ship_names(path: str) -> list:
    spec = path_spec(path)
    return [ship_name(spec["id"], i) for i in range(1, spec["ships"] + 1)]


def load_fleet_config(base: Path) -> dict:
    p = Path(base) / "config.fleet.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    example = Path(base) / "config.fleet.example.json"
    if example.exists():
        return json.loads(example.read_text(encoding="utf-8"))
    return {"live": False, "ships": [], "rpc_url": "https://api.mainnet-beta.solana.com"}


def save_fleet_config(base: Path, cfg: dict) -> None:
    p = Path(base) / "config.fleet.json"
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def public_wallet_rows(base: Path, path: str = "vanguard") -> list:
    cfg = load_fleet_config(base)
    by_name = {s.get("name"): s for s in (cfg.get("ships") or [])}
    rows = []
    for name in ship_names(path):
        row = by_name.get(name) or {}
        kf = Path(base) / "keys" / f"{name}.json"
        rows.append({
            "ship": name,
            "address": row.get("address") or "",
            "has_local_key": kf.exists(),
            "masked_key": "••••••••••••••••" if kf.exists() else "no local key",
        })
    return rows


def write_public_addresses(base: Path, path: str, addresses: dict) -> dict:
    """Write ONLY public addresses into config.fleet.json and config.json if present."""
    cfg = load_fleet_config(base)
    ships = []
    for name in ship_names(path):
        addr = (addresses.get(name) or "").strip()
        if addr and not valid_pubkey(addr):
            raise WalletError(f"{name} public address is not a valid Solana address")
        ships.append({
            "name": name,
            "symbol": "JUP",
            "mint": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
            "decimals": 6,
            "address": addr,
            "key_file": f"keys/{name}.json",
            "enabled": True,
            "long": True,
            "short_v2": True,
        })
    cfg["ships"] = ships
    cfg["phase"] = path_spec(path)["phase"]
    save_fleet_config(base, cfg)
    classic = Path(base) / "config.json"
    if classic.exists():
        c = json.loads(classic.read_text(encoding="utf-8"))
        # Keep classic longs[] public addresses in sync when names overlap; never write secrets.
        longs = {w.get("name"): w for w in (c.get("longs") or [])}
        for name, addr in addresses.items():
            if name in longs and addr:
                longs[name]["address"] = addr
        c["longs"] = list(longs.values()) if longs else c.get("longs")
        classic.write_text(json.dumps(c, indent=2) + "\n", encoding="utf-8")
    return {"ships": [{"name": s["name"], "address": s["address"]} for s in ships]}


def generate_fleet_wallets(base: Path, path: str = "vanguard") -> dict:
    """Generate fresh local keypairs. Returns public addresses only."""
    base = Path(base)
    created = []
    addresses = {}
    for name in ship_names(path):
        pub, secret, _b58 = generate_keypair()
        write_key_file(base, name, secret)
        addresses[name] = pub
        created.append({"ship": name, "address": pub, "key_file": f"keys/{name}.json"})
        del secret, _b58
    write_public_addresses(base, path, addresses)
    return {
        "ok": True,
        "path": path_spec(path)["id"],
        "count": len(created),
        "ships": created,
        "note": "Fresh wallets generated locally. Back up keys offline. Private keys were not logged.",
    }


def import_public_addresses(base: Path, path: str, addresses: dict) -> dict:
    cleaned = {}
    for name in ship_names(path):
        addr = (addresses.get(name) or "").strip()
        if not addr:
            raise WalletError(f"missing public address for {name}")
        if not valid_pubkey(addr):
            raise WalletError(f"{name} is not a valid Solana public address")
        cleaned[name] = addr
    write_public_addresses(base, path, cleaned)
    return {
        "ok": True,
        "path": path_spec(path)["id"],
        "ships": [{"ship": n, "address": a} for n, a in cleaned.items()],
        "note": "Public addresses saved. No private keys were imported.",
    }


def backup_bundle(base: Path, path: str = "vanguard") -> dict:
    """Local backup payload. Caller must only serve this on 127.0.0.1 with the fleet token."""
    ships = []
    for name in ship_names(path):
        kf = Path(base) / "keys" / f"{name}.json"
        if not kf.exists():
            continue
        ships.append({
            "ship": name,
            "address": _pubkey_from_secret(read_secret64(base, name)),
            "secret_base58": secret_base58(base, name),
            "phantom_solflare": "Import this Base58 private key into Phantom or Solflare.",
        })
    if not ships:
        raise WalletError("no local key files to back up")
    return {
        "warning": "OFFLINE STORAGE ONLY. Anyone with these keys controls the wallets. Never paste them into chat, email, or a website.",
        "format": "phantom-solflare-base58",
        "ships": ships,
    }


def public_backup_manifest(base: Path, path: str = "vanguard") -> dict:
    rows = public_wallet_rows(base, path)
    return {
        "ships": [{"ship": r["ship"], "address": r["address"], "has_local_key": r["has_local_key"]} for r in rows],
        "backed_up_required": True,
    }


def assert_no_secrets_in_obj(obj, label="object") -> None:
    blob = json.dumps(obj, default=str).lower()
    for needle in ("secret_base58", "secretkey", "private_key", "privkey"):
        if needle in blob:
            raise WalletError(f"{label} contains secret-looking field {needle}")


def _pubkey_from_secret(secret64: bytes) -> str:
    try:
        from solders.keypair import Keypair
        return str(Keypair.from_bytes(secret64).pubkey())
    except ImportError:
        return _b58encode(secret64[32:])
