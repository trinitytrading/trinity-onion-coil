# Trinity Onion Coil

Practice-first, open-source Solana "onion" helper from [TrinityTrading.xyz](https://trinitytrading.xyz/onion/). Hobby software, MIT license, **not financial advice**.

The coil has three legs: a long ladder, a short, and a neutral reserve. As of v1.0.0 the reserve default is a Kamino Lend USDC supply position in your own wallet, so unused profit can earn a variable USDC yield. You can switch to a plain USDC address reserve if you prefer. Everyone who runs this takes profit from their own average and their own target.

## Setup in 3 steps (Windows)

1. **Download** [`Trinity-Onion-Setup.cmd`](https://trinitytrading.xyz/onion/easy/Trinity-Onion-Setup.cmd) (or the matching file from this repo's [latest GitHub release](../../releases/latest)).
2. **Double-click it.** Windows may say "Windows protected your PC" because the file is new and unsigned. Click **More info**, then **Run anyway**. You can open the file in Notepad first: it is plain text.
3. **Paste your public wallet address** in the window and click **Test it**. Adding a key is optional and only needed to trade.

Prefer typing? See [EASY_SETUP.md](EASY_SETUP.md) for the 3-command path (Windows PowerShell and Linux).

## Profit split

- Long take (**sell to close**): 1/3 to the short side, 2/3 to the reserve.
- Short take (**buy to close**), since v1.0.1: 1/3 to the longs, 1/3 to the reserve, 1/3 stays on the short.
- Reserve shares are forwarded in batches of $0.25 (`reserve.forward_batch_usd`).

## Safety notes

- Your private key stays on your computer. It is typed hidden, saved locally, and never sent anywhere. Never share a key with anyone, including us.
- Live trading is **OFF by default**. It only turns on after you add a key, a test passes, and you type `LIVE`.
- Use a fresh wallet with tiny amounts.
- The `.cmd` is **unsigned**, so SmartScreen shows a warning. Verify the SHA-256 below before running it.
- Lending (the yield reserve) carries smart-contract and utilization risk. Yield is variable and not guaranteed. Withdraw with `neutral.py --withdraw all` when you want the USDC back.

## SHA-256 (v1.0.1)

| File | SHA-256 |
|---|---|
| Trinity-Onion-Setup.cmd | `f2efe3c3a71b1625a1eff768d0fe640ed0b87bf41825cb33fb9aa3966da4e4a8` |
| trinity-onion-easy.zip | `7c1514df2a32a123e54df54b96a6a7b2d358972889b4b05cfd1d19b4cec23031` |
| Trinity-Onion-Setup-Online.cmd | `3e4b9d32fa43f8373c3b00a549b0d94144e432e37dd30e6b068883a18f354a6a` |
| article/setup_onion.py | `9dc1fe0e729d9b6dea5c769d69c611cbe60124d9097ef00976dde9783ba32e0d` |
| article/setup_neutral.py | `f88886c44c038f88780d9da9d94064bee748f887742b560853d8cdf66b5c2c84` |

Check on Windows: `certutil -hashfile Trinity-Onion-Setup.cmd SHA256`. On Linux: `sha256sum trinity-onion-easy.zip`. The full list is in [SHA256SUMS.txt](SHA256SUMS.txt).

## Run from source

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp config.example.json config.json
# edit config.json: paste your public addresses only. Put key files in keys/ (never commit them).
python onion_runner.py --help
python setup_neutral.py --setup    # from article/ or after extracting the zip; default is Kamino USDC yield
```

Live stays OFF until you type `LIVE`. `config.json`, `keys/`, and `state/` are gitignored.

## What is in this repo

- `onion_runner.py`, `neutral.py`, `neutral_yield.py`: the long/short runner and the yield reserve.
- `NEUTRAL_SPEC.md`: reserve design. Built v2 default is Kamino USDC yield; address mode is optional.
- `tests/e2e_yield.py`, `tests/e2e_neutral.py`: reserve tests (yield suite is 56 tests; run `python tests/e2e_yield.py` from a fresh clone, it works in a temp folder).
- `CHANGELOG.md`: what changed in each version.
- `article/`: the installers you can also build from the write-ups (`setup_onion.py`, `setup_panel.py`, `setup_neutral.py`).
- `easy/`: the Windows double-click installer sources. `easy/build.py` rebuilds `dist/`.
- `dist/`: the v1.0.1 download files (the same bytes as the v1.0.1 GitHub release; the Online launcher fetches the zip from that release). The website at [trinitytrading.xyz/onion/easy/](https://trinitytrading.xyz/onion/easy/) keeps v1.0.0 until v1.0.1 proves good; `site/onion/easy/` is that website copy.
- `tcp/`: the Trinity Control Panel.
- `config.example.json`: starter config with empty addresses. Do not commit a filled-in `config.json`.

## Release model

New versions go to GitHub first (repo + a tagged release with the three download files and `SHA256SUMS.txt`). The website keeps the last proven build and is overwritten only after a GitHub release proves good.

## License

MIT. See [LICENSE](LICENSE). Not financial advice.
