# Solana Sailors Fleet Kit

Practice-first, open-source Solana onion fleet from [TrinityTrading.xyz](https://trinitytrading.xyz). Hobby software, MIT license, **not financial advice**.

This repository is the complete **Solana Sailors Fleet Kit**. Clone it, or paste [BLUEPRINT.md](BLUEPRINT.md) into Muse, Grok Bot, or a desktop LLM. The classic v1 onion runner (`onion_runner.py`) is still here and still dry-run by default.

## What a ship does

Each ship is a Solana wallet. Every ship runs **both**:

- a **Long** coil that takes profit with **sell to close** at **+1.25% gross** (~**+1.0% net**)
- a **short_v2** coil that enters with **sell to open** on rips and exits with **buy to close** on dips

Fund each ship **50/50**: about **$3 USDC** for Long layers **plus** about **$3 spot token** so `short_v2` can `sell to open` immediately. USDC alone cannot `sell to open`. Keep a small SOL gas reserve.

## Fund → Deploy → Auto-Allocate

When setup completes, the Command Center (`http://127.0.0.1:8787`) and `python fleet_runner.py --onboard` show each ship’s **public funding address**, the **target amount**, and a **live/observed balance check**. Fund the wallets, then click **Deploy Fleet** (or run `python fleet_runner.py --deploy --deposited 20`). Deploy allocates the exact strategy ratios — 50/50 USDC + spot per ship, SOL gas, optional STRCx Tier-2 — and activates the coils. Dry-run stays ON; live still needs `--live`, `--unlock-live`, and a typed `LIVE`.

Two launch paths:

- **Recommended starter (`~$20` 3-Ship Vanguard).** Default. After the fleet reaches **+1% realized profit**, the Command Center shows a banner recommending the **30-Ship Armada (`~$90`)** whenever you are ready.
- **Direct Armada (`~$90`).** Choose this path and fund `~$90` to deploy 30 ships immediately.

**Capital scaling:** additional capital should **spawn additional fleets** (Fleet #2, Fleet #3, …) rather than crowding more into one fleet. If you deposit more than the baseline (`>$20` into the 3-ship or `>$90` into the 30-ship), the allocator **scales every ship and geometric layer proportionally** so the ratios stay exact.

Phase 1 trading capital is ~$18 inside the ~$20 starter (the rest is gas/STRCx buffer). Phase 2 is a 30-ship fleet on verified mints only. Unverified mints are never invented.

## Per-mint decimals (never hardcode 9)

| Token | Mint | Decimals |
|---|---|---|
| JUP | `JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN` | 6 |
| USDC | `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` | 6 |
| SOL | native / WSOL | 9 |
| STRCx | `Xs78JED6PFZxWc2wCEPspZW9kL3Se5J7L5TChKgsidH` | 8 |

Sizing a 6-decimal mint as if it had 9 decimals drifts by **1,000×**. The kit queries `getTokenSupply` or the mint account and refuses a mismatch. A cost/slippage guard rejects quotes that walk too far from the mark.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp config.example.json config.json                 # classic v1 runner
cp config.fleet.example.json config.fleet.json     # fleet kit
python fleet_runner.py --math-test
python fleet_runner.py --verify-mints
python fleet_runner.py --plan
python fleet_runner.py --generate-wallets --path vanguard
python fleet_runner.py --onboard
python fleet_runner.py --deploy --path vanguard --deposited 20 --confirm-backup
python onion_runner.py --math-test
```

## Your Keys, Your Control

```bash
python fleet_runner.py --generate-wallets --path vanguard   # 3 ships; use --path armada for 30
```

Or open the Command Center and click **Generate Fresh Wallets** / **Use Existing Public Addresses**. Keypairs are created on this computer. Each secret is saved as `keys/<ship>.json` with owner-only `0600` permissions. Only public addresses are written to `config.fleet.json` and state. Private keys are never logged, never written to trade ledgers, and never sent off `127.0.0.1`.

In the Command Center you can reveal/copy a Phantom/Solflare Base58 private key (auto-hides after 30 seconds), download a local backup bundle, and you must check **I have backed up my wallet keys offline** before **Deploy Fleet** unlocks.

Day-one guards: if a ship drops below **0.005 SOL**, new coil layers pause and a banner names the ship. Settings accepts a custom Helius/QuickNode RPC URL, with public Solana RPC fallback and exponential backoff.

Live trading is **OFF**. `python fleet_runner.py --live` **refuses** unless you pass `--unlock-live` and type `LIVE`. Private keys stay in `keys/` on your computer and are never printed or logged.

## Command Center

```bash
python command_center/server.py
# open http://127.0.0.1:8787
```

- **Laptop Standalone Mode:** buttons run local Python. No AI agent in between.
- **Cloud Linux Agent Mode:** the same labeled buttons and status cards.
- Tab across active ships and nested coils `#1`–`#9`.
- **+ Spawn Nested Onion** when a coil is parked.
- Closed trade tape: `$SYMBOL`, side (`sell to close` / `buy to close`), profit, fees, Solscan link (`dry-run — no tx` in dry-run).
- Header link opens [docs/Captains_Manual.pdf](docs/Captains_Manual.pdf).
- **Fund → Deploy:** funding addresses, target, live balance check, **Deploy Fleet**, +1% Armada banner, horizontal Fleet #2 spawn.

Desktop installers (custom Trinity sailboat icon):

- Windows: `desktop\install_windows.cmd`
- macOS: `desktop/install_macos.command`
- Linux: `desktop/install_linux.sh`

Double-click **Trinity Fleet Command** to start the local server and open the dashboard.

## Nested self-healing onions

When an outer coil parks, spawn inner coils `#2` through `#9` in the same wallet and symbol. Inner coils harvest volatility and feed realized profit back to heal the outer position.

```bash
python fleet_runner.py --inspect
python fleet_runner.py --spawn-nested S1 --side long
python fleet_runner.py --pause-nested S1 --side long --coil 2
```

## STRCx Tier-2 reserve

Unlevered `STRCx` sits beside the liquid USDC reserve. No borrow. Dry-run accounting:

```bash
python fleet_runner.py --plan-strcx
```

## How to Use the Simulator, Walk-Forward & Backtest Lab

Open the Command Center **Simulator & Lab** tab, or:

```bash
python fleet_runner.py --simulate --regime sideways --days 90
python fleet_runner.py --backtest --regime crash_heal --vol 2 --days 90
python fleet_runner.py --walk-forward --path vanguard
python fleet_runner.py --compare --take-pct 2.0 --span-pct 12
python fleet_runner.py --optimize-recent --regime sideways --days 90
```

Pick Bull, Bear, Sideways Chop, or Crash & Self-Heal, volatility 1×/2×/3×, and $20 Vanguard / $90 Armada / custom capital. **Strategy Control Center** lets you keep Trinity Default (1.25% take, 15% span, 0.5/1/2/4/8, 9 nested layers, 25 bps) or edit those variables, compare side by side on the same dates, and save validated settings to local `config.json`. **Optimize on Recent Days** scans recent ATR and previews a candidate span and take-profit against Trinity Default; it never auto-applies. Hard anti-add-loop floors stay visible: add step ≥ 1.5%, span ≥ 8%, take ≥ max(0.75%, 3× fee), plus a 1-day cooldown and 1.5% price-separation guard. Manual or optimized inputs that violate those floors are rejected or clamped. Every number is **Simulated / Example Data — Not financial advice.** Simulated rows never invent a real transaction signature.

## Captain's Manual

```bash
python scripts/generate_captains_manual.py
```

The generated PDF is committed at `docs/Captains_Manual.pdf`. **Not financial advice.**

## Classic v1 onion runner (unchanged workflow)

The original 3-long + optional short runner, yield reserve, Easy installer, and Trinity Control Panel remain:

- `onion_runner.py`, `neutral.py`, `neutral_yield.py`
- `tcp/` Trinity Control Panel on port 8765
- `easy/` Windows installer sources
- `tests/e2e_yield.py`, `tests/e2e_neutral.py`

See [EASY_SETUP.md](EASY_SETUP.md) and [CHANGELOG.md](CHANGELOG.md).

## Tests

```bash
python tests/test_fleet_kit.py
python tests/e2e_yield.py
python tests/e2e_neutral.py
python fleet_runner.py --dry-run
python fleet_runner.py --backtest --days 30
python scripts/generate_captains_manual.py
```

## Safety

- Dry-run is the default.
- Use a fresh wallet and tiny amounts. You can lose everything.
- Never share a private key with anyone.
- **Not financial advice.**

## License

MIT. See [LICENSE](LICENSE).
