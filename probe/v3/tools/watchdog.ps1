param([string]$Judge = "local", [int]$MinMB = 1024, [int]$EverySec = 20)
# Runs `ledger_judge_probe_v3.py run --judge $Judge` and kills it (whole tree) if Available MBytes < $MinMB.
$ErrorActionPreference = "Stop"
$dir = "D:\PROJECTS\Ledger\probe\v3"
$py = "D:\PROJECTS\Ledger\probe\.venv\Scripts\python.exe"
$sp = Split-Path -Parent $MyInvocation.MyCommand.Path
$out = Join-Path $sp "run_$Judge.out.log"; $err = Join-Path $sp "run_$Judge.err.log"; $wd = Join-Path $sp "watchdog_$Judge.log"
if ($Judge -eq "api" -and -not $env:GROQ_API_KEY) { $env:GROQ_API_KEY = [Environment]::GetEnvironmentVariable('GROQ_API_KEY','User') }
$runArgs = if ($Judge -eq "api") { @("-u", (Join-Path $sp "run_groq.py")) } else { @("-u","ledger_judge_probe_v3.py","run","--judge",$Judge) }
$p = Start-Process -FilePath $py -ArgumentList $runArgs -WorkingDirectory $dir `
     -RedirectStandardOutput $out -RedirectStandardError $err -NoNewWindow -PassThru
"$((Get-Date).ToUniversalTime().ToString('s'))Z start pid=$($p.Id) judge=$Judge min=$MinMB MB" | Add-Content $wd
$minSeen = [int]::MaxValue
while (-not $p.HasExited) {
  $avail = [int](Get-Counter '\Memory\Available MBytes').CounterSamples[0].CookedValue
  if ($avail -lt $minSeen) { $minSeen = $avail }
  if ($avail -lt $MinMB) {
    "$((Get-Date).ToUniversalTime().ToString('s'))Z STOP available=$avail MB < $MinMB; killing pid=$($p.Id)" | Add-Content $wd
    & taskkill.exe /PID $p.Id /T /F | Out-Null
    break
  }
  Start-Sleep -Seconds $EverySec
}
$p.WaitForExit()
"$((Get-Date).ToUniversalTime().ToString('s'))Z end exit=$($p.ExitCode) min_available_seen=$minSeen MB" | Add-Content $wd
exit $p.ExitCode
