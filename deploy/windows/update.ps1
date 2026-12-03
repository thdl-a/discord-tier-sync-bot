# Pull the latest code and restart the bot. From the repo folder:
#   powershell -ExecutionPolicy Bypass -File deploy\windows\update.ps1
$ErrorActionPreference = "Stop"
$Dir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Dir
$Task = "DiscordTierBot"

git pull --ff-only
if ($LASTEXITCODE -ne 0) { throw "git pull failed; the running bot was not touched." }
.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Installing dependencies failed; the running bot was not touched." }

Stop-ScheduledTask -TaskName $Task
# the venv launcher can leave a child process behind, so stop anything still running this copy
Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" |
    Where-Object { $_.CommandLine -like "*bot.py*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-ScheduledTask -TaskName $Task
Start-Sleep -Seconds 15
if (Test-Path "bot.log") { Get-Content bot.log -Tail 8 }
