#!/usr/bin/env python3
"""Build the Easy edition: python3 build.py [--base-url URL/] [--zip-url URL]
 src/  ->  dist/trinity-onion-easy.zip, dist/Trinity-Onion-Setup.cmd (one file, payload inside), dist/Trinity-Onion-Setup-Online.cmd (tiny; fetches the zip), dist/SHA256SUMS.txt
Copies src/setup_neutral.py from the article installer first (Kamino USDC yield reserve, --test-store, --withdraw). Nothing is published."""
import base64, hashlib, io, re, subprocess, sys, zipfile
from pathlib import Path
R = Path(__file__).resolve().parent
PUB = R.parent / "article"              # the article installers in this repo
SITE = "https://trinitytrading.xyz/onion/easy/"
base = sys.argv[sys.argv.index("--base-url") + 1] if "--base-url" in sys.argv else SITE   # e.g. a GitHub release download URL
zip_url = sys.argv[sys.argv.index("--zip-url") + 1] if "--zip-url" in sys.argv else base + "trinity-onion-easy.zip"
subprocess.run([sys.executable, str(R / "build_neutral.py")], check=True)
# requirements.txt exactly as the installer would write it
m = re.search(r"^@@@ requirements\.txt \w+\n(.*?)(?=^@@@ )", (R / "src/setup_onion.py").read_text(encoding="utf-8"), re.S | re.M)
req = "\n".join(x.rstrip() for x in m.group(1).split("\n") if x.strip()) + "\n"
files = {n: (R / "src" / n).read_bytes() for n in ["easy_gui.py", "easy_keytool.py", "setup_onion.py", "setup_panel.py", "setup_neutral.py"]}
files["requirements.txt"] = req.encode()
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for n in sorted(files):
        zi = zipfile.ZipInfo(n, (2026, 11, 25, 0, 0, 0)); zi.compress_type = zipfile.ZIP_DEFLATED; zi.external_attr = 0o644 << 16
        z.writestr(zi, files[n])
zb = buf.getvalue()
zsha = hashlib.sha256(zb).hexdigest().upper()
d = R / "dist"; d.mkdir(exist_ok=True)
(d / "trinity-onion-easy.zip").write_bytes(zb)

tpl = (R / "launcher_template.cmd").read_text(encoding="utf-8")
PS_COMMON = ("$ErrorActionPreference='Stop'; try { %s $h=(Get-FileHash -LiteralPath $t -Algorithm SHA256).Hash; "
             "if($h -ne $env:ZIPSHA){ throw 'This file is damaged or was changed. Please download it again.' }; "
             "Add-Type -AssemblyName System.IO.Compression.FileSystem; $z=[IO.Compression.ZipFile]::OpenRead($t); "
             "foreach($e in $z.Entries){ if($e.FullName -match '[\\\\/]|^\\.'){ throw 'unsafe file name' }; "
             "[IO.Compression.ZipFileExtensions]::ExtractToFile($e,(Join-Path $env:APP $e.FullName),$true) }; $z.Dispose(); Remove-Item -LiteralPath $t } "
             "catch { Write-Host ('  ' + $_.Exception.Message); exit 1 }")
OFFLINE = ("$l=[IO.File]::ReadAllLines($env:SELF); $i=[Array]::IndexOf($l,'::PAYLOAD'); "
           "$b=[Convert]::FromBase64String((($l[($i+1)..($l.Length-1)] | ForEach-Object { $_.Substring(2) }) -join '')); "
           "$t=Join-Path $env:TEMP 'trinity-onion.zip'; [IO.File]::WriteAllBytes($t,$b);")
ONLINE = ("[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $t=Join-Path $env:TEMP 'trinity-onion.zip'; "
          "Invoke-WebRequest -UseBasicParsing -Uri $env:ZIPURL -OutFile $t;")
def fetch(body): return 'powershell -NoProfile -ExecutionPolicy Bypass -Command "' + (PS_COMMON % body) + '"'

def make(online):
    s = tpl.replace("@@ZIPSHA@@", zsha)
    s = s.replace("@@ZIPURL@@", f'set "ZIPURL={zip_url}"' if online else "rem (this file carries its own program files)")
    s = s.replace("@@FETCH@@", fetch(ONLINE if online else OFFLINE))
    if online:
        s = s.replace("@@PAYLOADMARK@@\n", "")
    else:
        b64 = base64.b64encode(zb).decode()
        s = s.replace("@@PAYLOADMARK@@\n", "::PAYLOAD\n" + "".join("::" + b64[i:i + 100] + "\n" for i in range(0, len(b64), 100)))
    assert "@@" not in s.split("::PAYLOAD")[0], "unreplaced marker"
    assert all(ord(c) < 128 for c in s), "launcher must be ASCII"
    return s.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")
(d / "Trinity-Onion-Setup.cmd").write_bytes(make(False))
(d / "Trinity-Onion-Setup-Online.cmd").write_bytes(make(True))
out = []
for f in sorted(list(d.glob("*.cmd")) + list(d.glob("*.zip"))) + [R / "src" / n for n in files if n != "requirements.txt"]:
    out.append(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.stat().st_size:>8}  {f.name}")
(d / "SHA256SUMS.txt").write_text("\n".join(out) + "\n")
cmd_sha = hashlib.sha256((d / "Trinity-Onion-Setup.cmd").read_bytes()).hexdigest().upper()
zip_sha_l = hashlib.sha256((d / "trinity-onion-easy.zip").read_bytes()).hexdigest()
md = (R / "EASY_SETUP.md.in").read_text(encoding="utf-8")
for a, b in (("__CMD_SHA256__", cmd_sha), ("__ZIP_SHA256__", zip_sha_l)):
    assert a in md, a
    md = md.replace(a, b)
md = md.replace(SITE, base)
(R / "EASY_SETUP.md").write_text(md, encoding="utf-8")
print("\n".join(out)); print("zip sha256 (embedded):", zsha)
print("cmd sha256:", cmd_sha)
print("zip sha256 lowercase:", zip_sha_l)
