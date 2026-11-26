# Trinity Onion Coil v1.0.2

**Long take split mirrored to thirds.** A long sell to close now splits 1/3 to the short side, 1/3 to the reserve (forwarded in $0.25 batches) and 1/3 stays on the long as cash for its next adds. The short buy to close already splits the same way (since v1.0.1), so both sides run the same loop. Also: `tests/e2e_neutral.py` runs offline from a fresh clone. See CHANGELOG.md.

Hobby software, MIT license, not financial advice. Live trading is off until you add a key, pass a test, and type LIVE. Use a fresh wallet and tiny amounts. Yield is variable and not guaranteed. Lending carries smart-contract risk.

## Downloads (verify SHA-256 before running)

- Trinity-Onion-Setup.cmd
  `63f9f05bca4b96997ed5634c196ebc55e4f95253edb3b417acb5ecee9ce2af4c`
- trinity-onion-easy.zip
  `3a5b4762df398cb1efe1d0e82028177d4a33215bc12178be917514e70d9cfc0b`
- Trinity-Onion-Setup-Online.cmd (downloads the zip from this release)
  `b7142236e17189734af1025e995fe995c52366276fa57dedbd0eb9acabe5954c`

The website (https://trinitytrading.xyz/onion/easy/) keeps v1.0.0 until a GitHub release is proven.

The `.cmd` is unsigned, so Windows SmartScreen will warn. You can open it in Notepad first; it is plain text.
