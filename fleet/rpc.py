"""RPC helper with custom URL, public fallback, and exponential backoff."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

PUBLIC_RPC = "https://api.mainnet-beta.solana.com"
GAS_FLOOR_SOL = 0.005


def rpc_endpoints(custom_url: str | None) -> list:
    urls = []
    custom = (custom_url or "").strip()
    if custom:
        urls.append(custom)
    if PUBLIC_RPC not in urls:
        urls.append(PUBLIC_RPC)
    return urls


def mask_rpc_url(url: str) -> str:
    if not url:
        return ""
    if "api-key=" in url.lower() or "apikey=" in url.lower():
        return url.split("?")[0] + "?api-key=••••"
    return url


def rpc_call(method: str, params, custom_url: str | None = None, retries: int = 4, timeout: float = 12.0):
    last = None
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for url in rpc_endpoints(custom_url):
        for i in range(retries):
            try:
                req = urllib.request.Request(url, data=payload, headers={
                    "content-type": "application/json",
                    "user-agent": "sailors-fleet/2",
                })
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode())
                if data.get("error"):
                    last = data["error"]
                    time.sleep(min(8.0, 0.4 * (2 ** i)))
                    continue
                return data.get("result"), url
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError) as e:
                last = e
                code = getattr(e, "code", None)
                time.sleep(min(8.0, 0.4 * (2 ** i) * (2 if code == 429 else 1)))
    raise RuntimeError(f"rpc {method} failed after fallback: {last}")


def get_sol_balance(address: str, custom_url: str | None = None) -> float:
    result, _url = rpc_call("getBalance", [address, {"commitment": "confirmed"}], custom_url=custom_url)
    lamports = (result or {}).get("value") if isinstance(result, dict) else result
    return float(lamports or 0) / 1e9


def gas_guard(balances: dict, floor: float = GAS_FLOOR_SOL) -> dict:
    """Flag ships whose SOL is below the day-one gas floor."""
    low = []
    for name, row in (balances or {}).items():
        sol = row.get("sol")
        if sol is None:
            continue
        if float(sol) + 1e-12 < floor:
            low.append({"ship": name, "sol": float(sol), "floor": floor})
    banner = None
    if low:
        names = ", ".join(f"{r['ship']} ({r['sol']:.4f} SOL)" for r in low)
        banner = f"SOL gas guard: {names} below {floor} SOL. New coil layers are paused until those ships are topped up."
    return {"ok": not low, "floor": floor, "low": low, "banner": banner, "pause_new_layers": bool(low)}
