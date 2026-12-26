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

## The Harbor (100-Fleet Navy & 10% Shipyard Fund)

The Harbor is the public Solana onion multi-fleet navy. Capacity is **100 fleets**. Day-one occupancy is **1 At Sea · 1 Docked · 98 Open Berths**. Each fleet is a set of Solana wallets running the same two-sided onion: Long coils **sell to close**, `short_v2` coils **sell to open** and **buy to close**. Berths **#91–#100** are bear-market armor: those last 10 fleets sit in Harbor compounding reserve yield through extreme drawdowns.

**10% Shipyard Fund.** 10% of ALL net winnings — closed trading profits and reserve yield — flows off the top into the Shipyard Fund. Default deployment is **$3 Ship-by-Ship**: each hull is `$3` of trading inventory plus a `$0.35` one-time Solana ATA rent buffer. A completed fleet is still **33 hulls** (`$110` fleet unit). Legacy `batch_fleet` waits until `$110` accrues. The coordinator tracks `founder_funded_fleets: 2` separately from `self_built_fleets`. When the navy reaches 100 fleets, that 10% switches to `scale_fleet_size` and grows existing fleets instead of opening a 101st berth.

**Remaining 90% splits 30% / 30% / 30%** (`1/3 · 1/3 · 1/3` of the remaining 90%):

- self strategy / bucket
- deepest lead-fleet rescue
- stable reserves on a **50/50 STRCx / jlUSDC** Shannon's Demon cycle (`15% STRCx` + `15% jlUSDC`)

The lead-fleet baton goes to whichever active fleet has the deepest `open_pnl_pct` drawdown. That fleet receives reserve tailwind and profit rescue. Handoffs wait for `cooldown_minutes=15` and a `min_drawdown_margin_pct=0.25` deeper print.

**Staged launch + band compression.** 3 Scouts (`$20`) launch on either winning momentum or drawdown at the scout band. 30 Main Vessels (`$90`) stay reserved strictly for main drag and never launch on positive gains. Bands compress as more fleets are funded:

| Funded fleets | Scout band | Main drag |
|---|---|---|
| 2–10 | ±5.0% | −10.0% |
| 20 | ±2.5% | −5.0% |
| 50–100 | ±1.0% | −2.0% |

Shannon's Demon keeps the reserve book at 50% `STRCx` (`Xs78JED6PFZxWc2wCEPspZW9kL3Se5J7L5TChKgsidH`) / 50% Jupiter Lend `jlUSDC` (`9BEcn9aPEmhSPbPQeFGjidRiEKki46fVQDyPpSQXPA2D`). Below `$95`, `jlUSDC` yield (`>= $1.50`) and excess stables buy `STRCx`. From `$95` to `$99` the book holds, and idle USDC parks in `jlUSDC`. Above `$99`, only excess `STRCx` above 50% sells back into `jlUSDC`.

The coordinator is dry-run by default (`execute_swaps: false`). It refuses to read any filename containing `keypair`, `secret`, `private`, or `.env`. Copy `fleet-coordinator/coordinator_config.example.json` and fill public addresses only.

```bash
python fleet-coordinator/fleet_coordinator.py --self-test
python fleet-coordinator/fleet_coordinator.py --once
python fleet-coordinator/fleet_coordinator.py --once --config fleet-coordinator/coordinator_config.example.json
python fleet-coordinator/compare_ship_by_ship_vs_batch.py --self-test
python fleet-coordinator/compare_ship_by_ship_vs_batch.py --markdown
```

**Not financial advice.**

## $3 Ship-by-Ship Shipyard Upgrade (Default Mode)

The Shipyard default is now `deployment_mode: "ship_by_ship"`. Each new hull launches at **$3** as soon as the Shipyard Fund covers `$3.00` inventory plus the **$0.35** one-time Solana ATA rent buffer (`0.00204 SOL` per mint). Waiting for a full **$110** / 33-hull batch leaves that cash idle. Launching `$3` hulls one-by-one puts inventory to work inside the fleet immediately and removes that dead-capital drag.

After the original 3 founding scouts (`F1–F3`), each fleet uses **1 consolidated Solana wallet**. `sell to open` / `buy to close` run off **100% pre-purchased spot inventory** already owned in the Solana wallet (zero margin, zero perps, zero liquidation, zero funding fees). Long coils still **sell to close**.

Hulls `1..33` fill the current fleet. Hull 33 rolls the navy into the next fleet, up to `navy_cap_fleets: 100`. After 100 fleets, leftover Shipyard capital scales fleet size. Idle Shipyard cash of **$1.50** or more parks in `jlUSDC` until the next `$3` hull can launch; smaller leftovers accrue on the ledger. Set `deployment_mode: "batch_fleet"` to keep the legacy Wait-for-33 path.

The table below is the exact Markdown produced by `python3 fleet-coordinator/compare_ship_by_ship_vs_batch.py --markdown`. It models daily compounding under the **10% Shipyard / 30% self / 30% deepest lead rescue / 30% Harbor 50/50 STRCx+jlUSDC** flow.

| Day | Ship-by-Ship navy | Wait-for-33 navy | SBS deployed | Batch deployed | SBS hulls | Batch hulls | SBS ATA rent | Navy advantage |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 7 | $212.11 | $212.11 | $206.47 | $206.47 | 0 | 0 | $0.00 | $0.00 |
| 30 | $262.92 | $262.87 | $240.16 | $236.92 | 1 | 0 | $0.35 | $0.05 |
| 90 | $439.58 | $433.37 | $365.42 | $339.22 | 7 | 0 | $2.45 | $6.21 |
| 180 | $887.93 | $836.61 | $676.16 | $581.17 | 20 | 0 | $7.00 | $51.32 |
| 365 | $3380.72 | $2981.43 | $2412.58 | $2079.26 | 95 | 66 | $33.25 | $399.29 |

Simulated / Example Data — 1.00% daily net on deployed hull capital, starting from 2 founder fleets (66 × $3 hulls). Profit flow: 10% Shipyard / 30% self / 30% deepest lead rescue / 30% Harbor 50/50 STRCx+jlUSDC. Ship-by-Ship pays $0.35 one-time Solana ATA rent per new hull. Not financial advice.

**Not financial advice.**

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
python fleet-coordinator/fleet_coordinator.py --self-test
python fleet-coordinator/compare_ship_by_ship_vs_batch.py --self-test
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
