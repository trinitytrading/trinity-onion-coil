# Easy setup in 3 commands

*Draft. Nothing here is published. The URLs are placeholders until the files are hosted.*

Replace `YOUR_PUBLIC_ADDRESS` with the public address of a fresh Solana wallet (the long code that is safe to share). Command 3 is the only time you type a key: it is hidden as you type, saved only on your computer, and never sent anywhere. Live trading stays OFF unless you type the word `LIVE` at the last prompt (press Enter alone to stay in practice mode).

Run commands 1 and 2 in the same folder (for example your Downloads folder).

## Windows (PowerShell)

```powershell
[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/trinitytrading/trinity-onion-coil/releases/download/v1.0.1/Trinity-Onion-Setup.cmd' -OutFile Trinity-Onion-Setup.cmd; if ((Get-FileHash .\Trinity-Onion-Setup.cmd -Algorithm SHA256).Hash -ne 'F2EFE3C3A71B1625A1EFF768D0FE640ED0B87BF41825CB33FB9AA3966DA4E4A8') { Remove-Item .\Trinity-Onion-Setup.cmd; throw 'SHA-256 mismatch: the file was deleted. Download it again from the official link.' }
```

```powershell
.\Trinity-Onion-Setup.cmd --auto --address YOUR_PUBLIC_ADDRESS
```

```powershell
& "$env:USERPROFILE\TrinityOnion\.venv\Scripts\python.exe" "$env:USERPROFILE\TrinityOnion\easy_keytool.py" --import
```

Command 2 installs Python if it is missing (unattended), unpacks the program into `%USERPROFILE%\TrinityOnion`, installs what it needs, runs a math check and one practice dry-run, starts the 5-minute watch (practice only), and adds a **Trinity Onion** icon to your Desktop. No window of buttons, no prompts.

## Linux (and Grok Bot)

```bash
curl -fsSL -o trinity-onion-easy.zip 'https://github.com/trinitytrading/trinity-onion-coil/releases/download/v1.0.1/trinity-onion-easy.zip' && echo '7c1514df2a32a123e54df54b96a6a7b2d358972889b4b05cfd1d19b4cec23031  trinity-onion-easy.zip' | sha256sum -c
```

```bash
mkdir -p ~/TrinityOnion && python3 -c "import zipfile,pathlib; zipfile.ZipFile('trinity-onion-easy.zip').extractall(pathlib.Path.home()/'TrinityOnion')" && python3 ~/TrinityOnion/setup_onion.py --auto --address YOUR_PUBLIC_ADDRESS
```

```bash
~/TrinityOnion/.venv/bin/python ~/TrinityOnion/easy_keytool.py --import
```

Command 2 is unattended: it checks Python 3.10+, unpacks, installs what it needs, runs a math check and one practice dry-run, and schedules a watch every 5 minutes (cron, or a background loop if cron is missing). Live stays OFF. On a computer restart the background loop would need command 2 run again (cron survives).

---

## Double-click on Windows (no commands)

If you would rather not use PowerShell: download **Trinity-Onion-Setup.cmd**, double-click it, paste your address in the window, and click **Test it**. Windows may say "Windows protected your PC". That is normal for a new unsigned file. Click **More info**, then **Run anyway**. You can open the file in Notepad first: it is plain text.

- If Python is missing, the window asks in plain English whether to install it. Press **Y**. (If that doesn't work it opens the python.org page and tells you the one box to tick.)
- The first time takes about a minute. After that it opens instantly.
- **Start watching** repeats the practice run every 5 minutes.
- **Add my key so it can trade** and **Go live** are the same rules as command 3 (hidden key, type `LIVE`, default OFF).
- **Stop / Uninstall** turns live off, stops the 5-minute check and removes the shortcuts. Your files and key stay until you delete the folder.

Not financial advice. Hobby software, MIT license. Use a fresh wallet and tiny amounts; never share a private key with anyone, including us.

---

## Hosting (public download page)

The files live at `https://github.com/trinitytrading/trinity-onion-coil/releases/download/v1.0.1/`. SHA-256 values are filled in by `build.py` from this template.

Files (see `dist/SHA256SUMS.txt`):
- `Trinity-Onion-Setup.cmd`: **self-contained** (the program files ride inside it as a checked payload). Best for "download one file" and for the Windows 3-command path. SHA-256 `F2EFE3C3A71B1625A1EFF768D0FE640ED0B87BF41825CB33FB9AA3966DA4E4A8`.
- `trinity-onion-easy.zip`: the same program files, for Linux and the Online launcher. SHA-256 `7c1514df2a32a123e54df54b96a6a7b2d358972889b4b05cfd1d19b4cec23031`.
- `Trinity-Onion-Setup-Online.cmd`: ~5 KB, small enough to paste into an article or gist. It downloads `trinity-onion-easy.zip` from `https://github.com/trinitytrading/trinity-onion-coil/releases/download/v1.0.1/trinity-onion-easy.zip` and refuses to run it unless its SHA-256 matches the one written in the launcher. Rebuild with `python3 build.py --zip-url https://github.com/trinitytrading/trinity-onion-coil/releases/download/v1.0.1/trinity-onion-easy.zip` after any source change.

Limits to say honestly: the `.cmd` is **unsigned**, so SmartScreen shows "Windows protected your PC" and, if downloaded in a browser, the file carries the web "Mark of the Web". Signing needs a paid code-signing certificate (not planned). Browsers/antivirus sometimes flag any `.cmd` download: the zip and the Linux path are alternatives. Windows 10/11 only for the `.cmd` (needs PowerShell 5.1, built in). The unattended Python install uses winget (built into current Windows 10/11); without it command 2 prints the python.org link and stops. Linux command 2 does not install Python for you.
