#!/usr/bin/env python3
"""Easy edition setup_neutral.py = the article's Part 3 installer, byte for byte.
(--test-store, --withdraw, --yield-status and the Kamino USDC yield reserve are now in the published source itself,
so nothing is patched here any more.) Checks that the installer carries them."""
import re, shutil
from pathlib import Path
HERE = Path(__file__).resolve().parent              # easy/ in the repo
SRC = str(HERE.parent / "article" / "setup_neutral.py")
OUT = str(HERE / "src" / "setup_neutral.py")
t = open(SRC, encoding="utf-8").read()
names = re.findall(r"^@@@ (\S+) \w+$", t, re.M)
assert names[:2] == ["neutral.py", "neutral_yield.py"], names
for must in ("--test-store", "--withdraw", "--yield-status", "def do_test_store", "counted_as_profit", "DepositReserveLiquidity"):
    assert must in t, must
shutil.copyfile(SRC, OUT)
print("setup_neutral.py copied from the article installer ->", OUT, "files:", ", ".join(names))
