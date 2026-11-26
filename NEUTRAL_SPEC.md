# NEUTRAL RESERVE + "STORE PROFITS"

> **Current default (v2, 2026-11-26, owner t478u "it should be a yield mechanism such as holding usdc and getting a yield"): the neutral third is a Kamino Lend main-market USDC supply position held by the trading wallet itself (option C below, cToken path, no obligation).** The address-transfer reserve (option A) is kept as an optional mode. See "BUILT v2" at the end. Sections 1-10 are the original 11-25 design, kept for history; where they disagree with "BUILT v2", "BUILT v2" wins.
Written Wed 2026-11-25, ET. Owner ask t458u: a neutral yield mechanism so readers can click "Store profits", which splits profit using the HOOD agent's math, giving a full Trinity (long + short + neutral reserve).
Status: DESIGN. Prototype math + tests in `neutral-proto/` (not in the public package; articles NOT rebuilt). No keys, no transactions, no agent messages.

## 1. The split rule (sources)
**Primary: HOOD agent (id d0490262-a507-4172-824b-750df8724ab7), Tue 2026-11-17, ~12:05-12:10 PM ET, coil rules the owner dictated and HOOD saved as standing rules (also in E:\HOOD_Trading_Notes\COIL_RULEBOOK.md on the laptop, not on the box).**
Owner's words: "Profits always have the 3rd system 1 third to the other side 1 third to self keep capital growing that leg and 1 third to the neutral side which has its 3 splits into STRC SGOv and cash liquid to feed back to the other systems" ... then: "cash to grow the yield which the yield has its 3 way output of keep 1 third 1 third to long and 1 third to short".
HOOD's confirmation: "Every profit splits three ways: a third feeds the other side, a third stays with the winning leg, and a third goes to the neutral side." and "Whatever STRC and SGOV pay out gets split three ways: a third stays in neutral and is reinvested, a third funds the long side ..., and a third funds the short side ...".
Applied in practice (box `/workspace/hood_backtest/trade_journal.md`, 2026-11-18 to 11-20): "Split thirds $0.0073 each: pair_feed[SPXL], self_capital[SPXU], neutral". Neutral under $1 is held pending and not deployed (STRC/SGOV/cash buy at $1 minimum).
=> **Rule R1 (profit): realized profit P splits P/3 other side, P/3 self, P/3 neutral.**
=> **Rule R2 (neutral yield): yield earned by the neutral reserve splits 1/3 stays neutral (compounds), 1/3 long, 1/3 short.**

Ambiguity / other candidates (not used, listed so the owner can overrule):
| Candidate | Source | Rule | Why not the pick |
|---|---|---|---|
| Options-profit split | HOOD, Tue 11-17 ~12:15 PM ET (`DAILY_RESULTS_INDEX.md`, "Options-profit split") | 1/3 yield (STRC/SGOV), 1/3 growth cash, 1/3 set aside to withdraw | Options-only, includes a withdrawal third; Robinhood-specific |
| Onion v1 takes | Strategy dogma, owner-approved 2026-11-15 | Mirrored thirds (owner-approved 2026-11-26). Long take (v1.0.2): 1/3 short, 1/3 reserve (F9), 1/3 kept on the long (was 1/3 short, 2/3 reserve). Short take (v1.0.1): 1/3 longs, 1/3 reserve, 1/3 kept (was 2/3 longs, 1/3 kept) | Already in the runner. HOOD thirds is a refinement of it (see section 2) |
| Neutral skim | FF doctrine, owner 2026-09-14 (`ff-wallets/neutral-yield-skim.json`) | 10% of closed profits to Neutral | Older Sept doctrine, superseded by thirds and by the onion |
| Neutral venue (not a split) | Dogma "Neutral side (live)", 2026-11-15 12:56 PM ET | F5 Kamino main-market USDC supply only, no borrow | This is the venue the owner already runs, see section 3 |
The owner said "see hood agent", so R1/R2 are the picks. Not ambiguous on the rule itself; the only judgment call is how it meets v1 (next section).

## 2. How thirds fit with the onion's v1 takes (key insight)
- Long take, v1.0.2: 1/3 short, 1/3 reserve, 1/3 kept on the long (v1.0.0/v1.0.1 was 1/3 short, 2/3 reserve). HOOD thirds: 1/3 short (other side), 1/3 long (self), 1/3 neutral. **Now identical: the runner's reserve third is the neutral third.**
- Short take, v1.0.1: 1/3 longs, 1/3 reserve, 1/3 kept (v1.0.0 was 2/3 longs, 1/3 kept). HOOD thirds: 1/3 longs (other side), 1/3 short kept (self), 1/3 neutral. **Now identical: the runner's reserve third is the neutral third.**
So "Trinity thirds" = v1 with the non-short/non-kept part split half to re-investing, half to Neutral. Only the neutral third ever moves on-chain; the other thirds stay in the trading wallet(s) as bookkeeping, exactly like v1's "kept" parts.
Mode switch: `neutral.enabled=false` leaves v1 untouched. `true` = thirds. The owner's live F1-F9 system is not touched either way.

## 3. Neutral vehicle options (honest comparison)
| | A. Ring-fenced USDC, no yield (optional mode since v2) | B. Jupiter Lend Earn (USDC, jlUSDC) | C. Kamino main-market USDC supply (DEFAULT since v2) |
|---|---|---|---|
| What | USDC sits in a reserve address you own; ledger tracks it; runner can never trade it | Deposit USDC, get jlUSDC that grows in value | Deposit USDC, get cUSDC (cToken) |
| Yield | 0% | ~4.57% APY on 2026-11-25 (yield.ly; DefiLlama 30d avg 5.27%); floats with utilization | 3.44% APY at the owner's 2026-11-15 deposit; ~3.4% read 11-17/18 |
| Extra program | None | Jupiter Lend program + JL token account | Kamino lend program + cToken account |
| Fees | One USDC transfer: base 5,000 + <=5,000 priority lamports (~$0.001-0.002). Keep neutral third >= $0.25 so fee <1% | Transfer + deposit tx, ATA rent ~0.002 SOL (one time), withdraw tx | Owner paid 0.00149344 SOL rent for the cToken ATA (supply only; the obligation path was ~0.0298 SOL, avoid) |
| Risks | Issuer/depeg risk on USDC only. No smart-contract risk | Smart-contract, oracle ("single manipulable source", yield.ly), utilization: withdrawals have dynamic limits; yield can drop | Smart-contract, utilization (withdrawal can be capped), rate varies; Kamino had borrow limit 0 in Sept (supply unaffected) |
| Code cost in the article | ~0 beyond the split (reuses `usdc_transfer`) | Large: hand-built instructions or a JS SDK; breaks "stdlib + copy-paste" | Same as B |
| Key handling | Runner holds NO key for the reserve: structurally cannot trade/withdraw it | Deposit/withdraw need the reserve key or user does it in the web app | Same as B |
| Verdict | Ship first | Opt-in later, done by the reader in the Jupiter web UI against their own reserve wallet; runner only READS the jlUSDC balance | Works (owner runs it), but heavier and the owner's path; not for strangers |
Also considered and rejected: tokenized T-bills / yield stables (issuer, KYC/geo limits, swap slippage, extra mints); any borrow or pot (barred by the rules). Rates above are point-in-time and unverified as promises; articles must say "variable, not guaranteed".
**v2 decision (owner t478u): C is the default, built into the package (deposit and withdraw signed by the trading wallet itself; see BUILT v2). Original 11-25 recommendation, superseded: A as the default (reserve stays USDC, counted separately, never traded). Yield is phase 2 and manual/opt-in: the reader deposits their reserve in Jupiter Lend or Kamino themselves; the runner only reads the balance and the panel shows "yield = balance - stored". R2 (yield thirds) is bookkeeping unless the owner approves moving yield back (needs the reserve key).**

## 4. Math (R1 on closed, verified profit)
- Inputs: ledger rows kind in {long_sell_to_close, short_buy_to_close} with net_profit_usdc > 0 (already net of fees) and not yet in any `store_profits.sigs`.
- Per close: a = round(P/3, 6); other_side = a; self = a; neutral = P - 2a (remainder to neutral so thirds sum exactly).
- Neutral movement per source wallet = sum of neutral thirds of that wallet's closes (+ earlier carry); amount actually sent = min(due, that wallet's USDC). It never touches JUP inventory and never touches non-profit principal beyond the wallet's own profit; shortfall stays in `carry_by_wallet` and is retried.
- Minimum move: total >= forward_batch_usd (0.25). Below it the profit keeps accruing ("neutral third $x is under the $0.25 minimum").
- Idempotent: every close is consumed once (sig list); a second click does nothing.
**Worked example, +$1.00 long take (net, after fees):**
| Bucket | Trinity thirds | v1 (for comparison) |
|---|---|---|
| Short fund (other side), earmark, stays in wallet | 0.333333 | 0.333333 |
| Long reinvest (self), earmark, stays in wallet | 0.333333 | in reserve share |
| Neutral reserve, USDC transferred to reserve address | 0.333334 | reserve 0.666667 incl. self |
Network cost of the one transfer ~ $0.001-0.002 (<=10,000 lamports), paid from the wallet's SOL, not from the split. Same +$1.00 as a short close: 0.333333 longs / 0.333333 short kept / 0.333334 neutral.
Neutral yield example (phase 2): reserve earns +$0.03 -> $0.01 stays, $0.01 long earmark, $0.01 short earmark.
Reserve gauge: on-chain reserve USDC vs ledger "stored" total; |gap| > $0.01 = "tracks ledger: NO" (deposit or withdrawal made outside the runner), shown as info, never auto-corrected.

## 5. State (no new mutable file; derived from the append-only `state/ledger.jsonl`)
```
config.json  "neutral": {"enabled": false, "address": "", "mode": "usdc", "auto_store": false,
                         "min_move_usd": 0.25, "require_verified": true, "alert_usd": 1.0}
ledger row   {"ts","kind":"store_profits","basis_usdc","thirds":{"long","short","neutral"},"neutral_moved",
              "carry_by_wallet":{"L1":0.0},"by_wallet":{"L1":0.33},"sigs":[<close sigs consumed>],"tx":[<transfer sigs>]}
ledger row   {"kind":"neutral_yield_swept","usdc":...}            (phase 2 only)
derived      {stored_usdc, carry_by_wallet, long_cash_earmark, short_fund_earmark, yield_usdc, stores}
packet       latest.json -> "neutral": {unstored_basis, preview_thirds, stored_usdc, reserve_onchain, gap, auto_store}
```
`require_verified`: only closes the status-post verifier (state/verify-cache.json) confirmed on-chain count. A fresh install logs every tx so closes verify; the owner's old history (2 of 10 verify) would mostly not.

## 6. Where it lives (article length impact)
**Part 1 stays byte-identical (it is full, ~95K).** Neutral ships as one new file `neutral.py` that imports `onion_runner` (configure, read_ledger, append_jsonl, usdc_transfer, LOCK, HALT, PAUSE) and has its own CLI: `--preview`, `--store`, `--auto`, `--set-auto on|off`. For neutral mode the reader leaves `reserve.address` empty (so v1 auto-forward writes `to_reserve_pending: 0`) and sets `neutral.address`; neutral.py points the transfer at that address in-process. Caveat: with `reserve.address` empty the existing panel reserve card reads "not set"; the new Neutral card replaces it.
Estimated added size (chars):
| Piece | Part | Est. |
|---|---|---|
| neutral.py (math ~3.7K stripped, 4.7K as prototyped + CLI/transfer/verify gate ~3K) | 2 | ~8K |
| tcp_server.py endpoints `/api/neutral` (GET preview) and `/api/store` (POST, confirm=STORE) + state fields | 2 | ~2.5K |
| index.html: Neutral card (gauge, preview, button, auto switch) | 2 | ~3.5K |
| setup_panel.py: optional 5-min `neutral.py --auto` scheduled task / cron / loop | 2 | ~1.5K |
| Article prose (what it is, risks, yield opt-in) | 2 | ~1.5K |
| Total | | **~16-17K** |
Part 2 is ~86.7K, so +16-17K = **~103K: probably over the limit** (Part 1 at ~95K is "full"). Choices: (a) **Part 3 "Neutral reserve add-on"** (cleanest, ~17K, Parts 1-2 untouched and still tested) <- recommended; (b) trim ~8K from Part 2 prose (the strategy write-up moved there) and fit; (c) ship neutral.py CLI only (~10K) without the panel card, and paste the card later. Any change to Part 2's panel files changes its checksums and needs the full laptop retest again.

## 7. Panel UI (Neutral card, right of "P/L & reserve")
- Header: "NEUTRAL RESERVE" with a gauge bar: reserve USDC as % of total funds + "$0.34 stored | on-chain $0.34 | tracks ledger: yes". Color: green <= alert, amber over $1.00 (the existing "tell the owner past $1" cue).
- Split preview (live, from GET /api/neutral): "Unstored profit $1.00 across 2 closes -> Long reinvest $0.33 | Short fund $0.33 | Neutral $0.33 (moves on-chain from L1)". Greyed reason if disabled: "neutral third under $0.25 minimum, keeps accruing", "closes not yet verified: 1 skipped", "no neutral address set", "runner HALT/PAUSE present".
- Button **Store profits** (disabled unless preview.can_store). Click -> modal: shows exact amounts per wallet, the destination (shortened, first/last 4), fee estimate, "Simulates first. Sends only USDC profit to your own reserve address. Type STORE to confirm." -> POST /api/store {confirm:"STORE"} -> runner-side simulate then send -> result toast with Solscan link, ledger row, first error text verbatim.
- Switch **Auto-store** (default OFF): stores whenever neutral third >= min_move; one-line logged in the switch log like the other switches. Live must be ON for any real transfer; in dry-run the button runs "simulate only" and says so.
- Reserve-address field is read-only in the panel (set in config.json); the panel never accepts keys.

## 8. Safety gates (all must pass, else nothing is sent)
1. neutral.enabled and a valid, existing reserve USDC token account that is NOT any trading wallet (runner never creates it: reuse `usdc_transfer`'s existing-account check).
2. (A, address mode) Reserve address has no key in the package; runner cannot sign for it. (C, yield default) the reserve is the trading wallet's own kUSDC receipt; the same wallet signs deposit and withdraw via onion_runner.load_keypair (pubkey match first); withdraw needs a typed WITHDRAW and live ON.
3. Live switch ON and no state/HALT.json and no state/PAUSE.json; shares run.lock with the runner (no overlap).
4. Only USDC; amount <= closed, verified profit still unstored; <= source wallet USDC; never JUP inventory; wallet keeps >= 0.01 SOL.
5. Simulate first; stop at the first error and report its exact text; a send error writes HALT.json like v1; never retry a landed spend (ledger row written immediately after send, sig-consumed idempotency).
6. Fees: priority <= 5,000 lamports; minimum move $0.25.
7. No borrow, no pots, no JUP card, no claim/crank, no delegation. Yield deposit/withdraw is never done by the runner.
8. Button needs typed STORE; auto-store is a separate switch and defaults OFF. Public package ships with `neutral.enabled=false`.

## 9. Tests (prototype passes, `python3 neutral-proto/run_tests.py`)
$1.00 thirds sum exactly; zero/loss yields nothing; idempotent second click; minimum accrues; unverified closes skipped; wallet short of USDC carries the shortfall and retries it; gauge flags outside deposits. Still to write at ship time: a mocked `usdc_transfer` integration test, HALT/PAUSE/lock gates, panel endpoint test in demo mode, and the laptop throwaway-folder run (dry-run only; a live transfer needs the owner's OK and an owner-named reserve address).

## 10. Open decisions for the owner
1. Rule fit: use HOOD thirds for the public onion's neutral mode (recommended), or keep v1 and add Neutral as a 10% skim?
2. Long/short thirds: bookkeeping only (recommended, like v1's "kept") vs actually moving cash between wallets.
3. ~~Default vehicle A (USDC, no yield) now, yield opt-in later~~ DECIDED 2026-11-25 (t478u): Kamino USDC yield built in as the default; A kept as optional address mode.
4. Where to publish: Part 3 add-on (recommended) vs trim Part 2.
5. Allow auto-store switch at launch, or button-only first?
6. Apply to the owner's own F1-F9 onion? Not in scope; it already has F9 + F5 Kamino. Any change there needs his OK.
7. Verified-only (strict, recommended) vs trust ledger for the "Store profits" basis.

---
## BUILT (2026-11-25) - deviations from this spec
- Thirds per HOOD: P/3 re-invested (long/short, bookkeeping only), P/3 other side (bookkeeping), P/3 neutral (the ONLY on-chain move: USDC transfer to reader-owned reserve address). Neutral takes the rounding remainder.
- Store events are per wallet (`store_profits` rows, one per wallet) with a per-wallet carry; a wallet moves at most the USDC it holds; per-wallet minimum $0.25 (below it a close keeps accruing).
- Separate panel server (`neutral.py --panel`, 127.0.0.1:8766, own token/Host/Origin/CSP checks) instead of editing Part 2, so Part 1/2 checksums stay byte-identical.
- `reserve.address` (v1 auto-forward) must be empty in Neutral mode; `--setup --replace-reserve` clears it. Config key `parked_elsewhere_usd` added for yield parked by hand.
- `auto_store` (default OFF) additionally requires live trading ON; Store profits needs a typed STORE, auto-store a typed AUTO.
- Verified closes only (fully confirmed on chain, ledger P/L within $0.01 of chain). No key code in neutral.py (tested).
- Not applied to the owner's F1-F9 onion.

---
## BUILT v2 (2026-11-25/26) - yield is the default
- **Venue:** Kamino Lend main market `7u3HeHxYDLhnCoErrtycNokbQYbWGzLs6JSDqGAv5PfF`, USDC reserve `D6q6wuQSrifJKZYpR1M8R4YawnLDtDsMmWM1NbBmgJ59`, receipt mint (kUSDC / cToken) `B8V6WVjPxW1UGwVDfxH2d2r8SyT4cqn7dQRK6XneVa7D`. Supply APY about 4.1-4.2% (Kamino API, 2026-11-25/26), variable.
- **Path:** cToken supply, the same as the F5 carrier on 11-15. Deposit = ComputeBudget limit (price 0, so priority fee 0) + ATA CreateIdempotent (receipt account) + `refresh_reserve` + `deposit_reserve_liquidity`. Withdraw = `refresh_reserve` + `redeem_reserve_collateral` (+ CloseAccount on a full withdraw, so the rent comes back). No obligation, no borrow, no swap, no farm. Kamino's `/ktx/klend/deposit` builder was rejected: it opens an obligation, user metadata and lookup table (~0.03 SOL rent), and its withdraw needs the obligation.
- **Code:** new `neutral_yield.py` (instructions built locally from the on-chain reserve account; layout guard on market, mint, token program and decimals; dry runs simulate unsigned with sigVerify off, so no key is needed; live runs sign through `onion_runner.load_keypair`, simulate with sigVerify, send once). `neutral.py` has no key code (tested).
- **Config:** `"neutral": {"mode": "yield" | "address", ...}`. `--setup` gives yield; `--setup --address X` gives the address mode. Old configs with an address and no mode stay in address mode.
- **CLI:** `--store` deposits each wallet's verified neutral third (ledger `store_profits` row gains `"to": "kamino_usdc"`). `--test-store 0.001-0.10 --confirm STORE` (native now; logs `state/reserve_tests.jsonl` with `counted_as_profit:false`, never the ledger). `--withdraw AMOUNT|all [--wallet NAME] --confirm WITHDRAW` (live gate; logs `state/reserve_withdrawals.jsonl`). `--yield-status`. `--preview` and the panel show deposited (stores + verified tests - verified withdrawals), value now, earned, supply APY.
- **Gates added:** before a wallet's first deposit, SOL must cover the 0.01 floor plus the receipt rent (on-chain cost seen: 0.00149344 SOL incl. fee).
- **Tests:** `tests/e2e_yield.py` 56/56; `tests/e2e_neutral.py` 71/71 (both suites run from a fresh clone in a temp folder); `verify3.py` adds real-chain yield checks.
- **Live proof (dev wallet `HcT7..RUmF`, 2026-11-26 08:45 AM ET):** `--test-store 0.01` deposited exactly 0.010000 USDC and received 0.008251 kUSDC. Sig `3oBT4Xkm...LbxNjkamq` (full signature in the private proof file onion-live-test-proof/SUMMARY.md). Fee 5,000 lamports, priority 0. Logged as a TEST; ledger untouched. Withdraw not yet run live (needs a separate OK).

