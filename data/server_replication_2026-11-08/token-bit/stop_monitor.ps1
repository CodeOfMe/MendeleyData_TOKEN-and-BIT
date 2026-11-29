$ErrorActionPreference = "SilentlyContinue"
# stop only the monitor, matched by command line (never other python processes)
$procs = Get-CimInstance Win32_Process -Filter "Name like 'python%.exe'" | Where-Object { $_.CommandLine -like "*monitor.py*" }
foreach ($p in $procs) {
    Stop-Process -Id $p.ProcessId -Force
    Write-Output ("stopped PID " + $p.ProcessId)
}
if (-not $procs) { Write-Output "no monitor.py process running" }
