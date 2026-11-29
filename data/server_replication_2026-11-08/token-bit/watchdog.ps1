# Ever-running watchdog for the Strata token-bit monitor.
# Started at user logon by the scheduled task "StrataTokenBitWatchdog".
$ErrorActionPreference = "SilentlyContinue"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$log = Join-Path $dir "watchdog.log"
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) { $py = "<WINDOWS_USER_PROFILE>\Miniconda3\python.exe" }

# New data lands in the 11.8.new.A subfolder (request of 2026-11-08);
# health check must look there, and restarts pass --out through.
$out = Join-Path $dir "11.8.new.A"
if (-not (Test-Path $out)) { New-Item -ItemType Directory -Path $out | Out-Null }

function Log($m) {
    ("{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m) | Out-File -FilePath $log -Append -Encoding utf8
}

Log "watchdog started (pid $PID, python=$py, out=$out)"

while ($true) {
    $proc = Get-CimInstance Win32_Process -Filter "Name like 'python%.exe'" |
        Where-Object { $_.CommandLine -like "*monitor.py*" }

    # health = newest of the 1Hz CSVs is fresh (dated rotation files included!)
    $csv = Get-ChildItem -Path (Join-Path $out "*_1s*.csv") -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    $age = -1.0
    $fresh = $false
    if ($csv) {
        $age = ((Get-Date) - $csv.LastWriteTime).TotalSeconds
        $fresh = $age -lt 90
    }

    if ($proc -and -not $fresh) {
        $name = if ($csv) { $csv.Name } else { "<no csv>" }
        $stale = if ($csv) { $csv.LastWriteTime.ToString("yyyy-MM-dd HH:mm:ss") } else { "-" }
        Log ("stale health file {0} (last write {1}, total_seconds age {2}) -> killing and restarting" -f $name, $stale, [math]::Round($age, 1))
        foreach ($p in $proc) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep 3
    }

    if (-not ($proc -and $fresh)) {
        Log "starting monitor.py"
        Start-Process -FilePath $py -ArgumentList "`"$dir\monitor.py`"","--out","`"$out`"" -WorkingDirectory $dir `
            -WindowStyle Hidden `
            -RedirectStandardOutput "$dir\monitor_stdout.log" `
            -RedirectStandardError  "$dir\monitor_stderr.log"
        Start-Sleep 10
    }

    Start-Sleep 60
}
