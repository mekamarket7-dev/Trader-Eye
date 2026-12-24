
[CmdletBinding()]
param([string]$TaskName = "TraderEye-WindowsAgent")

$ErrorActionPreference = "Stop"
if ($env:OS -ne "Windows_NT") { throw "This remover must run on Windows." }

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -eq $task) {
    Write-Host "Scheduled task does not exist."
    exit 0
}

Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "Removed scheduled task. Local SQLite journal/state files were not deleted."
