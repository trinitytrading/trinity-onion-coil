#!/usr/bin/env python3
"""
Trinity Neutral yield: the reserve third earns interest in Kamino Lend (main market, USDC reserve).

Your OWN trading wallet deposits USDC into Kamino's USDC reserve and receives Kamino's receipt token
(kUSDC, the reserve "collateral" token). The receipt token sits in that same wallet. Its USDC value grows
as borrowers pay interest, so the reserve earns yield without any borrow, loan or obligation.
Withdraw any time: the receipt token is redeemed back to USDC in the same wallet.

  deposit  = RefreshReserve + DepositReserveLiquidity  (USDC -> kUSDC, same wallet)
  withdraw = RefreshReserve + RedeemReserveCollateral  (kUSDC -> USDC, same wallet)

No borrow, no obligation, no swap, no JUP. Signing uses onion_runner.load_keypair (pubkey match first,
the key is never printed). Every transaction is simulated first; a dry run simulates WITHOUT any key
(unsigned, signature check off) so you can test with live OFF. Priority fee: none (compute price 0).
Stops at the first error and prints its exact text. Never retries a spend that already landed.
"""
import base64, json, math, struct, time

import onion_runner as R

KLEND = "KLend2g3cP87fffoy8q1mQqGKjrxjC8boSyAYavgmjD"
MARKET = "7u3HeHxYDLhnCoErrtycNokbQYbWGzLs6JSDqGAv5PfF"      # Kamino main market
RESERVE = "D6q6wuQSrifJKZYpR1M8R4YawnLDtDsMmWM1NbBmgJ59"     # its USDC reserve
SYSVAR_IX = "Sysvar1nstructions1111111111111111111111111"
SYSTEM = "11111111111111111111111111111111"
API = "https://api.kamino.finance"
VENUE = "Kamino Lend main market USDC"
DISC = {"refresh": bytes.fromhex("02da8aeb4fc91966"), "deposit": bytes.fromhex("a9c91e7e06cd6644"),
        "redeem": bytes.fromhex("ea75b57db98edc1d")}          # Anchor: sha256("global:<name>")[:8]
ATA_RENT = 0.00203928                                         # SOL, refunded when the receipt account is closed
CU_LIMIT = 200_000                                            # compute price is 0, so the priority fee is 0
F60 = 2 ** 60


# ------------------------------------------------------------------ pure (no network)
def pk(b):
    from solders.pubkey import Pubkey
    return str(Pubkey.from_bytes(bytes(b)))

def parse_reserve(data, market=MARKET):
    """Read the fields we need from a klend Reserve account and check the layout before trusting it."""
    d = bytes(data)
    if len(d) < 5256:
        raise RuntimeError(f"Kamino reserve account is {len(d)} bytes; layout not recognised, nothing was sent")
    u64 = lambda o: struct.unpack_from("<Q", d, o)[0]
    u128 = lambda o: int.from_bytes(d[o:o + 16], "little")
    r = {"lending_market": pk(d[32:64]), "liq_mint": pk(d[128:160]), "liq_supply": pk(d[160:192]),
         "available": u64(224), "borrowed_sf": u128(232), "decimals": u64(272),
         "fees_sf": u128(344) + u128(360) + u128(376), "liq_token_program": pk(d[408:440]),
         "c_mint": pk(d[2560:2592]), "c_supply": u64(2592), "last_slot": u64(16),
         "scope": pk(d[5112:5144]), "sb_price": pk(d[5160:5192]), "sb_twap": pk(d[5192:5224]), "pyth": pk(d[5224:5256])}
    bad = []
    if r["lending_market"] != market:
        bad.append("market")
    if r["liq_mint"] != R.USDC:
        bad.append("mint")
    if r["liq_token_program"] != R.TOKEN_PROGRAM:
        bad.append("token program")
    if r["decimals"] != 6:
        bad.append("decimals")
    if bad:
        raise RuntimeError("Kamino reserve layout check failed (" + ", ".join(bad) + "); nothing was sent. The program may have changed.")
    return r

def total_liquidity(r):
    """USDC (raw units) the reserve owes all depositors: available + borrowed - protocol and referrer fees."""
    return r["available"] + (r["borrowed_sf"] - r["fees_sf"]) / F60

def ctoken_to_usdc_raw(c_raw, r):
    if r["c_supply"] == 0:
        return int(c_raw)
    return int(math.floor(int(c_raw) * total_liquidity(r) / r["c_supply"]))

def usdc_to_ctoken_raw(u_raw, r, up=False):
    if r["c_supply"] == 0:
        return int(u_raw)
    x = int(u_raw) * r["c_supply"] / total_liquidity(r)
    return int(math.ceil(x) if up else math.floor(x))

def token_amount(acct_b64):
    """SPL token account amount (raw) from base64 account data; 0 if missing."""
    if not acct_b64:
        return 0
    d = base64.b64decode(acct_b64[0] if isinstance(acct_b64, list) else acct_b64)
    return struct.unpack_from("<Q", d, 64)[0] if len(d) >= 72 else 0

def deltas(tx, owner, c_mint):
    """(usdc_delta, ctoken_delta) for owner in a getTransaction(jsonParsed) result. None if missing or failed."""
    m = (tx or {}).get("meta")
    if not m or m.get("err"):
        return None
    def bal(lst, mint):
        return sum(float(b["uiTokenAmount"]["uiAmountString"]) for b in (lst or []) if b.get("owner") == owner and b.get("mint") == mint)
    return (round(bal(m.get("postTokenBalances"), R.USDC) - bal(m.get("preTokenBalances"), R.USDC), 6),
            round(bal(m.get("postTokenBalances"), c_mint) - bal(m.get("preTokenBalances"), c_mint), 6))

def verify_deposit(tx, owner, c_mint, amount):
    d = deltas(tx, owner, c_mint)
    ok = d is not None and abs(d[0] + amount) < 1e-6 and d[1] > 0
    return ok, d

def verify_withdraw(tx, owner, c_mint, c_ui):
    d = deltas(tx, owner, c_mint)
    ok = d is not None and abs(d[1] + c_ui) < 1e-6 and d[0] > 0
    return ok, d


# ------------------------------------------------------------------ instructions
def _ix(program, data, metas):
    from solders.pubkey import Pubkey
    from solders.instruction import Instruction, AccountMeta
    return Instruction(Pubkey.from_string(program), bytes(data), [AccountMeta(Pubkey.from_string(a), s, w) for a, s, w in metas])

def lma(market=MARKET):
    from solders.pubkey import Pubkey
    return str(Pubkey.find_program_address([b"lma", bytes(Pubkey.from_string(market))], Pubkey.from_string(KLEND))[0])

def opt(a):
    return KLEND if a == SYSTEM else a          # klend reads its own program id as "no oracle"

def refresh_ix(r, reserve=RESERVE, market=MARKET):
    return _ix(KLEND, DISC["refresh"], [(reserve, False, True), (market, False, False), (opt(r["pyth"]), False, False),
                                        (opt(r["sb_price"]), False, False), (opt(r["sb_twap"]), False, False), (opt(r["scope"]), False, False)])

def cu_ix():
    return _ix(R.CB_PROGRAM, b"\x02" + struct.pack("<I", CU_LIMIT), [])

def deposit_ixs(owner, usdc_raw, r, reserve=RESERVE, market=MARKET):
    usdc_ata, c_ata = R.ata(owner, R.USDC), R.ata(owner, r["c_mint"])
    return [cu_ix(),
            _ix(R.ATA_PROGRAM, b"\x01", [(owner, True, True), (c_ata, False, True), (owner, False, False), (r["c_mint"], False, False),
                                        (SYSTEM, False, False), (R.TOKEN_PROGRAM, False, False)]),   # create-if-missing, idempotent
            refresh_ix(r, reserve, market),
            _ix(KLEND, DISC["deposit"] + struct.pack("<Q", int(usdc_raw)), [
                (owner, True, False), (reserve, False, True), (market, False, False), (lma(market), False, False),
                (R.USDC, False, False), (r["liq_supply"], False, True), (r["c_mint"], False, True),
                (usdc_ata, False, True), (c_ata, False, True), (R.TOKEN_PROGRAM, False, False), (R.TOKEN_PROGRAM, False, False),
                (SYSVAR_IX, False, False)])]

def redeem_ixs(owner, c_raw, r, close_after=False, reserve=RESERVE, market=MARKET):
    usdc_ata, c_ata = R.ata(owner, R.USDC), R.ata(owner, r["c_mint"])
    ixs = [cu_ix(), refresh_ix(r, reserve, market),
           _ix(KLEND, DISC["redeem"] + struct.pack("<Q", int(c_raw)), [
               (owner, True, False), (market, False, False), (reserve, False, True), (lma(market), False, False),
               (R.USDC, False, False), (r["c_mint"], False, True), (r["liq_supply"], False, True),
               (c_ata, False, True), (usdc_ata, False, True), (R.TOKEN_PROGRAM, False, False), (R.TOKEN_PROGRAM, False, False),
               (SYSVAR_IX, False, False)])]
    if close_after:   # empty receipt account: close it so its rent comes back to the same wallet
        ixs.append(_ix(R.TOKEN_PROGRAM, b"\x09", [(c_ata, False, True), (owner, False, True), (owner, True, False)]))
    return ixs


# ------------------------------------------------------------------ chain reads
def read_reserve(reserve=RESERVE, market=MARKET):
    v = R.rpc("getAccountInfo", [reserve, {"encoding": "base64", "commitment": "confirmed"}])["value"]
    if not v or v.get("owner") != KLEND:
        raise RuntimeError("Kamino USDC reserve account not found or not owned by klend; nothing was sent")
    return parse_reserve(base64.b64decode(v["data"][0]), market)

def supply_apy(reserve=RESERVE, market=MARKET):
    """Current supply APY from Kamino's public API (display only). None if unreachable."""
    try:
        rows = R.fetch_json(f"{API}/kamino-market/{market}/reserves/metrics")
        row = next((x for x in rows if x.get("reserve") == reserve), None)
        return round(float(row["supplyApy"]), 6) if row else None
    except Exception:
        return None

def positions(addrs, r=None):
    """addrs: {label: wallet}. Receipt-token balance and its USDC value now, per wallet. One RPC pass."""
    r = r or read_reserve()
    labels = list(addrs)
    keys = [R.ata(addrs[l], r["c_mint"]) for l in labels]
    vals = []
    for i in range(0, len(keys), 9):
        vals += R.rpc("getMultipleAccounts", [keys[i:i + 9], {"encoding": "base64", "commitment": "confirmed"}])["value"]
    out = {}
    for l, k, v in zip(labels, keys, vals):
        c = token_amount(v["data"]) if v else 0
        out[l] = {"receipt_account": k, "exists": bool(v), "ctoken": c / 1e6, "usdc_value": ctoken_to_usdc_raw(c, r) / 1e6}
    return out


# ------------------------------------------------------------------ simulate / send
def simulate_unsigned(owner, ixs, watch=()):
    """Dry run with NO key: unsigned transaction, signature check off, fresh blockhash from the node.
    Returns units, the last log lines and post-simulation raw token amounts for `watch` accounts."""
    from solders.hash import Hash
    from solders.message import Message
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    tx = Transaction.new_unsigned(Message.new_with_blockhash(ixs, Pubkey.from_string(owner), Hash.default()))
    opts = {"encoding": "base64", "sigVerify": False, "replaceRecentBlockhash": True, "commitment": "confirmed"}
    if watch:
        opts["accounts"] = {"encoding": "base64", "addresses": list(watch)}
    res = R.rpc("simulateTransaction", [base64.b64encode(bytes(tx)).decode(), opts])["value"]
    logs = res.get("logs") or []
    if res.get("err"):
        raise RuntimeError("simulate failed: " + json.dumps(res["err"]) + ("\n" + "\n".join(logs[-12:]) if logs else ""))
    after = [token_amount(a["data"]) if a else 0 for a in (res.get("accounts") or [])]
    return {"units": res.get("unitsConsumed"), "logs": logs, "after": after, "size": len(bytes(tx))}

def has_key(w):
    """True if this wallet's key file exists on this computer (the file is not opened here)."""
    return (R.BASE / w["key_file"]).exists()

def _run(name, ixs, dry, watch):
    owner = R.wallet(name)["address"]
    if dry:
        return None, simulate_unsigned(owner, ixs, watch)
    kp = R.load_keypair(name)
    tx = R.signed_tx(kp, ixs)
    del kp
    units = R.simulate(tx)
    return R.send(tx), {"units": units}

def deposit(name, usd, dry):
    """USDC -> Kamino USDC reserve, from and to the same wallet. Returns (signature or None, info)."""
    owner = R.wallet(name)["address"]
    raw = int(round(float(usd) * 1e6))
    if raw <= 0:
        raise RuntimeError("deposit amount must be positive")
    r = read_reserve()
    ixs = deposit_ixs(owner, raw, r)
    usdc_ata, c_ata = R.ata(owner, R.USDC), R.ata(owner, r["c_mint"])
    pre = R.rpc("getMultipleAccounts", [[usdc_ata, c_ata], {"encoding": "base64", "commitment": "confirmed"}])["value"]
    before = [token_amount(a["data"]) if a else 0 for a in pre]
    sig, info = _run(name, ixs, dry, (usdc_ata, c_ata))
    info.update({"venue": VENUE, "usdc": raw / 1e6, "expected_ctoken": usdc_to_ctoken_raw(raw, r) / 1e6, "c_mint": r["c_mint"],
                 "receipt_account": c_ata, "creates_receipt_account": not bool(pre[1]), "before": before})
    if dry and info.get("after"):
        info["usdc_change"] = (info["after"][0] - before[0]) / 1e6
        info["ctoken_change"] = (info["after"][1] - before[1]) / 1e6
    return sig, info

def withdraw(name, usd, dry):
    """Kamino USDC reserve -> USDC, same wallet. usd = an amount or 'all'. Returns (signature or None, info)."""
    owner = R.wallet(name)["address"]
    r = read_reserve()
    c_ata = R.ata(owner, r["c_mint"])
    v = R.rpc("getAccountInfo", [c_ata, {"encoding": "base64", "commitment": "confirmed"}])["value"]
    have = token_amount(v["data"]) if v else 0
    if have <= 0:
        raise RuntimeError(f"{name} has no Kamino USDC position to withdraw")
    if str(usd).lower() == "all":
        c_raw, close = have, True
    else:
        want = int(round(float(usd) * 1e6))
        if want <= 0:
            raise RuntimeError("withdraw amount must be positive")
        c_raw = usdc_to_ctoken_raw(want, r, up=True)
        if c_raw > have:
            raise RuntimeError(f"{name} position is worth ${ctoken_to_usdc_raw(have, r) / 1e6:.6f}; asked for ${want / 1e6:.6f}")
        close = c_raw == have
    usdc_ata = R.ata(owner, R.USDC)
    sig, info = _run(name, redeem_ixs(owner, c_raw, r, close), dry, (usdc_ata,))
    info.update({"venue": VENUE, "ctoken": c_raw / 1e6, "expected_usdc": ctoken_to_usdc_raw(c_raw, r) / 1e6, "c_mint": r["c_mint"],
                 "closes_receipt_account": close})
    return sig, info

def read_back(sig):
    for _ in range(10):
        try:
            t = R.rpc("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0, "commitment": "confirmed"}])
        except Exception:
            t = None
        if t and t.get("meta"):
            return t
        time.sleep(2)
    return None
