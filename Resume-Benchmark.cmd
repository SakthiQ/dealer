@echo off
setlocal
cd /d "%~dp0"
if not exist "runs\benchmark-cpu-dec23.json" (
  echo No saved cpu-dec23 session found.
  pause
  exit /b 1
)
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $name='runs\supervisor-'+[guid]::NewGuid().ToString('N'); $p=Start-Process -FilePath '.\.venv\Scripts\python.exe' -ArgumentList '-u','-m','scripts.supervise_benchmark','cpu-dec23' -WorkingDirectory $PWD.Path -WindowStyle Hidden -RedirectStandardOutput ($name+'.log') -RedirectStandardError ($name+'.err') -PassThru; Write-Host 'Supervisor process' $p.Id 'started. Logs in' $name; Start-Sleep -Seconds 3; if ($p.HasExited -and $p.ExitCode -ne 0) { Get-Content ($name+'.err') -Tail 5; exit 1 }"
if errorlevel 1 pause
endlocal
