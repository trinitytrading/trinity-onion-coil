# Changelog

## v1.0.1 (2026-11-26)

- **Short take split now thirds with reserve share.** A short **buy to close** now splits 1/3 to the longs, 1/3 to the reserve and 1/3 stays on the short (was 2/3 to the longs, 1/3 stays). The reserve third uses the same path as the long take reserve share: it is forwarded from the short's wallet in $0.25 batches when `reserve.address` is set; with no reserve address it stays on the short. Long take split is unchanged (1/3 to the short, 2/3 to the reserve). Old ledger rows are not re-split, so nothing is sent retroactively. (`onion_runner.py`: new `short_take_split()`, `ledger_pending()` counts short reserve thirds; `--math-test` covers it. Same change inside `article/setup_onion.py` and `easy/src/setup_onion.py`, embedded checksum updated.)
- `tests/e2e_yield.py` runs offline from a fresh clone: it copies the modules from the repo root into a temp folder and writes state/, logs/, packets/, keys/ and config.json only there (`ONION_TEST_DIR`, `KEEP_TEST_DIR=1` optional). 56/56 pass.
- `easy/build.py` and `easy/build_neutral.py` use repo-relative paths (they had machine-specific absolute paths); `easy/EASY_SETUP.md.in` added so `python easy/build.py` works from a clone. `--base-url` sets where the Online launcher and EASY_SETUP.md download from. Rebuilding v1.0.0's sources reproduces v1.0.0's files byte for byte.
- `dist/` rebuilt. The Online launcher downloads the zip from this GitHub release. `site/onion/easy/` (the website copy) stays v1.0.0 until v1.0.1 proves good.

## v1.0.0 (2026-11-26)

First public release.
