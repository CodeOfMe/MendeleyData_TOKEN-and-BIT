# Stop the ever-running monitor AND its watchdog.
# The HKCU Run key stays, so the watchdog comes back at next logon unless you remove it.
$procs = Get-CimInstance Win32_Process -Filter "Name like 'powershell%.exe'" |
    Where-Object { $_.CommandLine -like "*watchdog.ps1*" }
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force; Write-Output ("stopped watchdog PID " + $p.ProcessId) }
if (-not $procs) { Write-Output "no watchdog running" }

Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)
powershell -ExecutionPolicy Bypass -File .\stop_monitor.ps1

# optional cleanup to make the stop permanent (uncomment):
# Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "StrataTokenBitWatchdog"
