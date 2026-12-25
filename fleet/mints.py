"""Per-mint SPL decimals. Never hardcode 9 (or any other default) for an arbitrary token.

Verified mainnet values (getTokenSupply, 2026-12-25):
  JUP   JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN  = 6
  USDC  EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v  = 6
  SOL / WSOL So11111111111111111111111111111111111111112 = 9
  STRCx Xs78JED6PFZxWc2wCEPspZW9kL3Se5J7L5TChKgsidH  = 8  (Token-2022; raw decimals, not scaled UI)
"""
from __future__ import annotations

import base64
import json
import struct
from typing import Callable, Optional

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
WSOL = "So11111111111111111111111111111111111111112"
JUP = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
STRCX = "Xs78JED6PFZxWc2wCEPspZW9kL3Se5J7L5TChKgsidH"

# Offline registry used when RPC is unavailable. Live / fleet paths still query the chain
# and refuse a mismatch. Unknown mints are never invented here.
KNOWN_MINTS = {
    USDC: {"symbol": "USDC", "decimals": 6, "program": "spl-token"},
    WSOL: {"symbol": "SOL", "decimals": 9, "program": "spl-token"},
    JUP: {"symbol": "JUP", "decimals": 6, "program": "spl-token"},
    STRCX: {"symbol": "STRCx", "decimals": 8, "program": "token-2022"},
}

# SPL Token mint account: decimals is a u8 at byte offset 44.
MINT_DECIMALS_OFFSET = 44


class MintError(ValueError):
    """Raised when a mint cannot be verified or decimals disagree."""


def known_decimals(mint: str) -> Optional[int]:
    row = KNOWN_MINTS.get(mint)
    return None if row is None else int(row["decimals"])


def parse_mint_decimals_from_account_data(data: bytes) -> int:
    """Read decimals from a raw SPL / Token-2022 mint account (decimals at offset 44)."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < MINT_DECIMALS_OFFSET + 1:
        raise MintError("mint account data is too short to contain decimals")
    dec = data[MINT_DECIMALS_OFFSET]
    if dec > 18:
        raise MintError(f"mint decimals {dec} is outside the SPL range 0..18")
    return int(dec)


def parse_mint_decimals_from_rpc_account(account: dict) -> int:
    """Parse getAccountInfo jsonParsed or base64 mint account."""
    if not account:
        raise MintError("mint account is missing on-chain")
    data = account.get("data")
    if isinstance(data, dict) and data.get("parsed"):
        info = (data.get("parsed") or {}).get("info") or {}
        if "decimals" not in info:
            raise MintError("parsed mint account has no decimals field")
        return int(info["decimals"])
    raw = None
    if isinstance(data, list) and data:
        raw = base64.b64decode(data[0])
    elif isinstance(data, str):
        raw = base64.b64decode(data)
    if raw is None:
        raise MintError("mint account encoding is not jsonParsed or base64")
    return parse_mint_decimals_from_account_data(raw)


def decimals_from_token_supply(result: dict) -> int:
    """Read decimals from a getTokenSupply RPC result."""
    value = (result or {}).get("value") if isinstance(result, dict) else None
    if not value or "decimals" not in value:
        raise MintError("getTokenSupply returned no decimals")
    return int(value["decimals"])


def fetch_mint_decimals(mint: str, rpc: Callable) -> int:
    """Query the chain: getTokenSupply first, then the mint account. Never guesses."""
    if not mint:
        raise MintError("mint address is empty")
    errors = []
    try:
        supply = rpc("getTokenSupply", [mint])
        return decimals_from_token_supply(supply)
    except Exception as e:
        errors.append(f"getTokenSupply: {e}")
    try:
        info = rpc("getAccountInfo", [mint, {"encoding": "jsonParsed", "commitment": "confirmed"}])
        value = (info or {}).get("value") if isinstance(info, dict) else None
        return parse_mint_decimals_from_rpc_account(value)
    except Exception as e:
        errors.append(f"getAccountInfo: {e}")
    raise MintError("could not read on-chain decimals for " + mint + " (" + " | ".join(errors) + ")")


def resolve_decimals(mint: str, configured=None, rpc: Optional[Callable] = None, require_verified: bool = False) -> dict:
    """Return {mint, decimals, source, verified}.

    Rules:
      - Never default an unknown mint to 9 (or 6).
      - Known mints must match the registry when config supplies decimals.
      - If rpc is given, on-chain decimals win and a config mismatch is refused.
      - require_verified=True refuses unknown mints that were not read from chain.
    """
    if not mint:
        raise MintError("mint address is empty")
    cfg = None if configured is None or configured == "" else int(configured)
    known = known_decimals(mint)
    chain = None
    source = None
    if rpc is not None:
        chain = fetch_mint_decimals(mint, rpc)
        source = "chain"
        if known is not None and chain != known:
            raise MintError(f"on-chain decimals {chain} for {mint} disagree with the verified registry {known}")
        if cfg is not None and cfg != chain:
            raise MintError(f"config decimals {cfg} for {mint} disagree with on-chain decimals {chain}")
        return {"mint": mint, "decimals": chain, "source": source, "verified": True, "known": known}
    if known is not None:
        if cfg is not None and cfg != known:
            raise MintError(f"config decimals {cfg} for {mint} disagree with verified registry decimals {known}")
        return {"mint": mint, "decimals": known, "source": "registry", "verified": True, "known": known}
    if require_verified:
        raise MintError(f"mint {mint} is not in the verified registry and was not read from chain; refusing to invent decimals")
    if cfg is None:
        raise MintError(f"mint {mint} has no decimals in config and is not a verified mint; query the chain or set token.decimals after verifying")
    if cfg < 0 or cfg > 18:
        raise MintError(f"config decimals {cfg} is outside 0..18")
    return {"mint": mint, "decimals": cfg, "source": "config-unverified", "verified": False, "known": None}


def assert_not_hardcoded_nine(mint: str, decimals: int) -> None:
    """Guard used by tests: a 6-decimal mint must never be treated as 9."""
    known = known_decimals(mint)
    if known is not None and known != 9 and int(decimals) == 9:
        raise MintError(f"refusing hardcoded 9 decimals for {mint} (verified {known})")
    if known is not None and int(decimals) != known:
        raise MintError(f"decimals {decimals} != verified {known} for {mint}")


def mint_account_bytes(decimals: int, supply: int = 0) -> bytes:
    """Build a minimal 82-byte SPL mint account (for offline tests)."""
    buf = bytearray(82)
    struct.pack_into("<Q", buf, 36, int(supply))
    buf[44] = int(decimals) & 0xFF
    buf[45] = 1
    return bytes(buf)


def rpc_fixture(mint_decimals: dict):
    """Return a fake rpc(method, params) that serves getTokenSupply from a dict."""
    def rpc(method, params, retries=3):
        mint = params[0]
        if mint not in mint_decimals:
            raise RuntimeError("unknown mint " + mint)
        if method == "getTokenSupply":
            d = int(mint_decimals[mint])
            return {"value": {"amount": "0", "decimals": d, "uiAmount": 0.0, "uiAmountString": "0"}}
        if method == "getAccountInfo":
            raw = mint_account_bytes(int(mint_decimals[mint]))
            return {"value": {"data": [base64.b64encode(raw).decode(), "base64"]}}
        raise RuntimeError("unexpected method " + method)
    return rpc
