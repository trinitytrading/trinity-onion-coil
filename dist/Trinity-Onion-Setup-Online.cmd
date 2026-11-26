@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Trinity Onion - Easy Setup
set "SELF=%~f0"
set "ZIPSHA=3A5B4762DF398CB1EFE1D0E82028177D4A33215BC12178BE917514E70D9CFC0B"
set "ZIPURL=https://github.com/trinitytrading/trinity-onion-coil/releases/download/v1.0.2/trinity-onion-easy.zip"
set "APP=%USERPROFILE%\TrinityOnion"
if defined TRINITY_HOME set "APP=%TRINITY_HOME%"
set "AUTO="
set "ADDR="
set "NO_TASK="
set "NO_SHORTCUT="
:parse
if "%~1"=="" goto parsed
if /i "%~1"=="--auto" set "AUTO=1" & shift & goto parse
if /i "%~1"=="--address" set "ADDR=%~2" & shift & shift & goto parse
if /i "%~1"=="--no-task" set "NO_TASK=1" & shift & goto parse
if /i "%~1"=="--no-shortcut" set "NO_SHORTCUT=1" & shift & goto parse
echo   Unknown option: %~1
echo   Usage: Trinity-Onion-Setup.cmd --auto --address YOUR_PUBLIC_ADDRESS
goto :end
:parsed
if defined AUTO if not defined ADDR (
  echo   --auto needs your public wallet address:
  echo     Trinity-Onion-Setup.cmd --auto --address YOUR_PUBLIC_ADDRESS
  echo   Live trading stays OFF. Add the key later with easy_keytool.py --import
  goto :end
)
if not defined AUTO cls
echo.
echo   ============================================
echo     Trinity Onion - Easy Setup
echo   ============================================
echo   This puts a small program on YOUR computer. It starts in practice
echo   mode: nothing trades for real unless you choose that later, and your
echo   key (if you add one) never leaves this PC.
echo   Files go in:  %APP%
echo.
call :findpy
if defined PY goto :havepy
if defined AUTO goto :autopy
echo   This needs a free program called Python (from python.org, about 30 MB).
echo   It is not on this computer yet. I can install it for you. It installs
echo   just for your user account, with no password.
echo.
choice /c YN /n /m "  Install Python now?  Press Y for yes or N for no: "
if errorlevel 2 goto :nopython
:installpy
where winget >nul 2>&1
if errorlevel 1 goto :manualpy
echo.
echo   Installing Python... this can take a minute or two. Please wait.
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements >nul 2>&1
if errorlevel 1 winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements >nul 2>&1
call :findpy
if defined PY goto :havepy
:manualpy
if defined AUTO (
  echo   Could not install Python automatically. Install it from
  echo   https://www.python.org/downloads/windows/  (tick "Add python.exe to PATH")
  echo   then run this command again. Nothing was traded.
  goto :end
)
echo.
echo   I could not install Python automatically. Please do this:
echo     1. A web page opens. Download and run the Python installer.
echo     2. On its first screen, TICK the box "Add python.exe to PATH".
echo     3. Then double-click this file again.
start "" "https://www.python.org/downloads/windows/"
goto :end
:autopy
echo   Python is not installed. Installing it now, unattended...
goto :installpy
:nopython
echo.
echo   OK, nothing was installed. When you are ready, get Python from
echo   https://www.python.org/downloads/windows/  (tick "Add python.exe to PATH")
echo   and double-click this file again.
goto :end

:havepy
echo   [1/4] Python is ready.
if not exist "%APP%" mkdir "%APP%"
echo   [2/4] Unpacking the program files...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $t=Join-Path $env:TEMP 'trinity-onion.zip'; Invoke-WebRequest -UseBasicParsing -Uri $env:ZIPURL -OutFile $t; $h=(Get-FileHash -LiteralPath $t -Algorithm SHA256).Hash; if($h -ne $env:ZIPSHA){ throw 'This file is damaged or was changed. Please download it again.' }; Add-Type -AssemblyName System.IO.Compression.FileSystem; $z=[IO.Compression.ZipFile]::OpenRead($t); foreach($e in $z.Entries){ if($e.FullName -match '[\\/]|^\.'){ throw 'unsafe file name' }; [IO.Compression.ZipFileExtensions]::ExtractToFile($e,(Join-Path $env:APP $e.FullName),$true) }; $z.Dispose(); Remove-Item -LiteralPath $t } catch { Write-Host ('  ' + $_.Exception.Message); exit 1 }"
if errorlevel 1 goto :fail
if exist "%APP%\.venv\Scripts\python.exe" goto :haveenv
echo   [3/4] Installing... first time only, about a minute. Please wait.
%PY% -m venv "%APP%\.venv" >"%APP%\install.log" 2>&1
if errorlevel 1 goto :fail
:haveenv
if exist "%APP%\.venv\.deps_ok" goto :afterdeps
echo   [3/4] Installing the helper parts... first time only, about a minute.
"%APP%\.venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r "%APP%\requirements.txt" >>"%APP%\install.log" 2>&1
if errorlevel 1 goto :pipfail
echo ok>"%APP%\.venv\.deps_ok"
:afterdeps
if defined AUTO goto :doauto
if not defined TRINITY_NO_SHORTCUT call :shortcut
echo   [4/4] Opening Trinity Onion...
if defined TRINITY_EASY_CHECKONLY goto :checkonly
start "" "%APP%\.venv\Scripts\pythonw.exe" "%APP%\easy_gui.py"
timeout /t 2 /nobreak >nul
exit /b 0
:checkonly
"%APP%\.venv\Scripts\python.exe" "%APP%\easy_gui.py" --check
set "RC=%ERRORLEVEL%"
echo CHECKONLY-EXIT-%RC%
exit /b %RC%

:doauto
echo   [4/4] Setting up in practice mode (nothing is sent)...
set "TASKARG="
if defined NO_TASK set "TASKARG=--no-task"
if defined TRINITY_EASY_NOTASK set "TASKARG=--no-task"
"%APP%\.venv\Scripts\python.exe" "%APP%\setup_onion.py" --auto --address "%ADDR%" %TASKARG%
if errorlevel 1 goto :fail
if not defined NO_SHORTCUT if not defined TRINITY_NO_SHORTCUT call :shortcut
echo.
echo   Done. Live trading is OFF. The runner is in practice mode.
echo   To add your key (optional, hidden prompt; live stays OFF unless you type LIVE):
echo     "%APP%\.venv\Scripts\python.exe" "%APP%\easy_keytool.py" --import
exit /b 0

:pipfail
echo.
echo   Could not download the helper parts. Please check your internet
echo   connection, then run this again. Nothing was traded.
goto :end
:fail
echo.
echo   Something went wrong while setting up. Nothing was traded and no key was
echo   touched. Details (if any) are in: %APP%\install.log
if not defined AUTO echo   Take a screenshot of this window if you need to ask for help.
:end
if defined AUTO exit /b 1
if defined TRINITY_NOPAUSE exit /b 1
echo.
pause
exit /b 1

:findpy
set "PY="
set "CAND=py -3"
call :try
set "CAND=python"
call :try
set "CAND=python3"
call :try
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :trypath "%%D\python.exe"
for /d %%D in ("%ProgramFiles%\Python3*") do call :trypath "%%D\python.exe"
exit /b
:trypath
if defined PY exit /b
if not exist %1 exit /b
set CAND=%1
call :try
exit /b
:try
if defined PY exit /b
if defined AUTO (
  %CAND% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
) else (
  %CAND% -c "import sys, tkinter; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
)
if not errorlevel 1 set "PY=%CAND%"
exit /b

:shortcut
powershell -NoProfile -ExecutionPolicy Bypass -Command "$f=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Trinity Onion.lnk'; if(-not (Test-Path -LiteralPath $f)){ $q=[char]34; $s=(New-Object -ComObject WScript.Shell).CreateShortcut($f); $s.TargetPath=Join-Path $env:APP '.venv\Scripts\pythonw.exe'; $s.Arguments=$q+(Join-Path $env:APP 'easy_gui.py')+$q; $s.WorkingDirectory=$env:APP; $s.Save() }" >nul 2>&1
exit /b
