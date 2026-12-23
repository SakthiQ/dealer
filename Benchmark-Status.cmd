@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $file='runs\benchmark-cpu-dec23.status.json'; if (!(Test-Path -LiteralPath $file)) { Write-Host 'No benchmark snapshot yet.'; exit 1 }; $s=Get-Content -Raw -LiteralPath $file | ConvertFrom-Json; Write-Host 'Dealer benchmark' $s.state; Write-Host 'Last update' $s.time; if ($s.state -eq 'Monitoring' -and ((Get-Date)-(Get-Item -LiteralPath $file).LastWriteTime).TotalSeconds -gt 60) { Write-Host 'STALE snapshot. Check the worker before assuming it is running.' }; $s.jobs | Format-Table -AutoSize model,sample,status,attempts,stage,event,error"
pause
