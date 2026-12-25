# Changelog

## v2.3.0 (2026-12-25)

- Simulator & Lab: regimes, volatility, backtest, walk-forward, live step/play, equity and price charts, nested-coil counter, +100% projection.
- Strategy Control Center: Trinity Default vs custom take/span/multipliers/nested/fees/STRCx/capital, side-by-side compare, save to local config with dry-run ON.
- Optimize on Recent Days: ATR scan proposes span and take-profit, previews vs Trinity Default, and enforces anti-add-loop floors (step ≥ 1.5%, span ≥ 8%, take ≥ max(0.75%, 3× fee), 1-day cooldown).
- **Simulated / Example Data — Not financial advice.**

## v2.2.0 (2026-12-25)

- Local wallet generator and key-ownership panel: generate 3 or 30 wallets, import public addresses, masked reveal/copy of Phantom Base58 keys, local backup download, backup checkbox before Deploy Fleet.
- SOL gas guard at 0.005 SOL and custom RPC with public fallback + exponential backoff.
- **Not financial advice.**

## v2.1.0 (2026-12-25)

- Fund → Deploy → Auto-Allocate onboarding in the Command Center, CLI (`--onboard`, `--deploy`), and Captain's Manual.
- Two launch paths: recommended ~$20 3-Ship Vanguard, or direct ~$90 30-Ship Armada. After +1% Vanguard realized profit, the UI recommends the Armada.
- Horizontal scaling preferred (Fleet #2, #3, …). Deposits above the path baseline scale every ship and geometric layer proportionally.
- Dry-run stays ON. **Not financial advice.**

## v2.0.0 (2026-12-25)

Solana Sailors Fleet Kit.

- Per-mint SPL decimals: never hardcode 9. JUP/USDC = 6, SOL = 9, STRCx = 8. Registry + on-chain `getTokenSupply` / mint-account gate. Cost/slippage guard. Unit tests prove 6 vs 9 decimal sizing cannot drift by 1,000×.
- Two-sided ships: every wallet runs a Long coil (`sell to close` at +1.25% gross / ~+1.0% net) and a `short_v2` coil (`sell to open` / `buy to close`) together. 50/50 funding (~$3 USDC + ~$3 spot + SOL gas). Geometric ladder `0.5x → 1x → 2x → 4x → 8x` inside a 15% span.
- Phase 1: 3-Ship Vanguard (~$18). Phase 2: 30-Ship Armada scaffold with a mint/decimal verification gate.
- Unlevered STRCx Tier-2 yield reserve beside liquid USDC, with dry-run accounting.
- Nested self-healing onion coils `#2`–`#9`, CLI inspect/spawn/pause, unit tests.
- Local Command Center at `http://127.0.0.1:8787` (CSP-clean, tabbed coils, trade tape, Captain's Manual link). Laptop Standalone Mode and Cloud Agent Mode.
- Desktop launchers and Trinity sailboat logo (SVG/PNG/ICO/ICNS).
- Illustrated `docs/Captains_Manual.pdf` plus deterministic generator.
- Classic v1 `onion_runner.py` workflow remains. Dry-run stays ON; fleet `--live` refuses unless unlocked and confirmed.
- **Not financial advice.**

## v1.0.2 (2026-11-26)

- **Long take split mirrored to thirds.** A long **sell to close** now splits 1/3 to the short side, 1/3 to the reserve and 1/3 stays on the long as cash for its next adds (was 1/3 to the short, 2/3 to the reserve). Same loop on both sides: the short take is already thirds since v1.0.1. The reserve third uses the same batched $0.25 forward; with no reserve address it stays on the long. Old ledger rows are not re-split. (`onion_runner.py`: new `long_take_split()`, `--math-test` covers it; same change inside `article/setup_onion.py` and `easy/src/setup_onion.py`, embedded checksum updated.)
- `tests/e2e_neutral.py` runs offline from a fresh clone in a temp folder, like `tests/e2e_yield.py`. 71/71 pass.
- `dist/` rebuilt; the Online launcher downloads the zip from the v1.0.2 GitHub release. `site/onion/easy/` (the website copy) stays v1.0.0.

## v1.0.1 (2026-11-26)

- **Short take split now thirds with reserve share.** A short **buy to close** now splits 1/3 to the longs, 1/3 to the reserve and 1/3 stays on the short (was 2/3 to the longs, 1/3 stays). The reserve third uses the same path as the long take reserve share: it is forwarded from the short's wallet in $0.25 batches when `reserve.address` is set; with no reserve address it stays on the short. Long take split is unchanged (1/3 to the short, 2/3 to the reserve). Old ledger rows are not re-split, so nothing is sent retroactively. (`onion_runner.py`: new `short_take_split()`, `ledger_pending()` counts short reserve thirds; `--math-test` covers it. Same change inside `article/setup_onion.py` and `easy/src/setup_onion.py`, embedded checksum updated.)
- `tests/e2e_yield.py` runs offline from a fresh clone: it copies the modules from the repo root into a temp folder and writes state/, logs/, packets/, keys/ and config.json only there (`ONION_TEST_DIR`, `KEEP_TEST_DIR=1` optional). 56/56 pass.
- `easy/build.py` and `easy/build_neutral.py` use repo-relative paths (they had machine-specific absolute paths); `easy/EASY_SETUP.md.in` added so `python easy/build.py` works from a clone. `--base-url` sets where the Online launcher and EASY_SETUP.md download from. Rebuilding v1.0.0's sources reproduces v1.0.0's files byte for byte.
- `dist/` rebuilt. The Online launcher downloads the zip from this GitHub release. `site/onion/easy/` (the website copy) stays v1.0.0 until v1.0.1 proves good.

## v1.0.0 (2026-11-26)

First public release.
