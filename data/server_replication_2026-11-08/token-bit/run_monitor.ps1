$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = (Get-Command python -ErrorAction Stop).Source
$out = Join-Path $dir "11.8.new.A"
if (-not (Test-Path $out)) { New-Item -ItemType Directory -Path $out | Out-Null }
Start-Process -FilePath $py -ArgumentList "`"$dir\monitor.py`"","--out","`"$out`"" -WorkingDirectory $dir `
    -WindowStyle Hidden `
    -RedirectStandardOutput "$dir\monitor_stdout.log" `
    -RedirectStandardError  "$dir\monitor_stderr.log"
Write-Output "monitor started (python) -> logs go to the CSVs only. Use 'python analyze.py --minutes 5' to inspect."
Write-Output "Stop with: Stop-Process -Name python   (only if nothing else python is running)"
