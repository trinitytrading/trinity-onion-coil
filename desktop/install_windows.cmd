@echo off
REM Create a clickable Trinity Fleet Command desktop shortcut with the custom sailboat icon.
setlocal
set "ROOT=%~dp0.."
set "DESK=%USERPROFILE%\Desktop"
set "PYW=%ROOT%\desktop\TrinityFleetCommand.pyw"
set "ICO=%ROOT%\assets\trinity-sailboat-logo.ico"
set "LNK=%DESK%\Trinity Fleet Command.lnk"
powershell -NoProfile -Command ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut('%LNK%');" ^
  "$s.TargetPath = '%PYW%';" ^
  "$s.WorkingDirectory = '%ROOT%';" ^
  "$s.IconLocation = '%ICO%';" ^
  "$s.WindowStyle = 7;" ^
  "$s.Description = 'Trinity Fleet Command (local, dry-run default)';" ^
  "$s.Save()"
echo Created "%LNK%"
echo Double-click Trinity Fleet Command to start http://127.0.0.1:8787
endlocal
