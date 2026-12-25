# 1-Prompt Blueprint — Solana Sailors Fleet Kit

Paste this into Muse, Grok Bot, or a desktop LLM after cloning `trinitytrading/trinity-onion-coil`.

---

You are helping me run the open-source **Solana Sailors Fleet Kit** from this repository. Follow the repo; do not invent mints, decimals, or live trades.

**Hard rules**
- Public Solana onion strategy only.
- Dry-run stays ON. Never send a live swap unless I type `LIVE` and unlock it.
- Never print, log, or ask me to paste a private key or seed into chat.
- Never hardcode 9 decimals for an SPL token. Query `getTokenSupply` or the mint account.
- Verified decimals: JUP `JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN` = 6, USDC `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` = 6, SOL = 9, STRCx `Xs78JED6PFZxWc2wCEPspZW9kL3Se5J7L5TChKgsidH` = 8.
- Terminology: Solana wallets; `sell to open` (short entry), `buy to close` (short exit), `sell to close` (long take).
- Not financial advice.

**What to set up**
1. Create a venv, `pip install -r requirements.txt`.
2. Copy `config.fleet.example.json` to `config.fleet.json`. Generate wallets with `python fleet_runner.py --generate-wallets --path vanguard` or the Command Center. Never ask me to paste a private key into chat. Tell me to back up keys offline before Deploy Fleet.
3. Run `python fleet_runner.py --math-test` and `python fleet_runner.py --verify-mints`.
4. Run `python fleet_runner.py --onboard` and show me the funding addresses, ~$20 Vanguard target, and balance check. Default path is the recommended ~$20 3-Ship Vanguard. I may instead choose the ~$90 30-Ship Armada.
5. Each ship is funded 50/50: USDC for Long layers + spot token so `short_v2` can `sell to open` + small SOL gas. USDC alone cannot `sell to open`. After I fund, run `--deploy` or tell me to click **Deploy Fleet**. If I deposit more than $20 (or $90 on Armada), scale every ship and layer proportionally. Extra capital after that should spawn Fleet #2, Fleet #3, not more ships in the same fleet. After +1% realized Vanguard profit, recommend the Armada.
6. Every ship runs BOTH a Long coil (`sell to close` at +1.25% gross / ~+1.0% net) AND a `short_v2` coil.
7. Ladder: `0.5x → 1x → 2x → 4x → 8x` inside a 15% span.
8. Optional unlevered STRCx Tier-2 reserve beside liquid USDC (`python fleet_runner.py --plan-strcx`).
9. Nested self-heal: if a coil is parked, `python fleet_runner.py --spawn-nested S1 --side long` (inners #2–#9).
10. Start the Command Center: `python command_center/server.py` → http://127.0.0.1:8787
11. Open `docs/Captains_Manual.pdf`. Desktop installers live in `desktop/`.
12. Before funding, use Simulator & Lab. Strategy Control Center can keep Trinity Default or edit variables. `python fleet_runner.py --optimize-recent` previews span/take from recent ATR. Never accept span below 8%, add steps below 1.5%, or take-profit below max(0.75%, 3× fee).

**Phase 2**
`python fleet_runner.py --plan-armada` is a 30-ship scaffold. Refuse any mint that is not verified.

When finished, tell me the dry-run status and the Command Center URL. Do not go live.
