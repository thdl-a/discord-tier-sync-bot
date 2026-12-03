# One-time setup on Windows. From the repo folder:
#   powershell -ExecutionPolicy Bypass -File deploy\windows\setup.ps1
$ErrorActionPreference = "Stop"
$Dir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Dir
$Task = "DiscordTierBot"

if (-not (Test-Path ".env")) { throw "No .env found. Copy your .env into $Dir, then run this again." }

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 -m venv .venv } else { python -m venv .venv }
}
.venv\Scripts\python.exe -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"
if ($LASTEXITCODE -ne 0) { throw "Python 3.9 or newer is required." }
.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Installing dependencies failed." }

$User = "$env:USERDOMAIN\$env:USERNAME"
$Action = New-ScheduledTaskAction -Execute (Join-Path $Dir ".venv\Scripts\pythonw.exe") -Argument "bot.py" -WorkingDirectory $Dir
$Triggers = @(
    (New-ScheduledTaskTrigger -AtLogOn -User $User),
    # Every 5 minutes: does nothing while the bot is running, restarts it if it has stopped
    (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5))
)
# ExecutionTimeLimit zero: the default would kill the bot after 3 days
$Settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$Principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive

Register-ScheduledTask -TaskName $Task -Action $Action -Trigger $Triggers -Settings $Settings -Principal $Principal -Force | Out-Null
Start-ScheduledTask -TaskName $Task
Start-Sleep -Seconds 15
if (Test-Path "bot.log") { Get-Content bot.log -Tail 8 }
Write-Host "Done. Look for 'Logged in as' above (or in bot.log)."
