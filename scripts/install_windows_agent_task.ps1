
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$RepositoryPath,
    [Parameter(Mandatory = $true)]
    [string]$PythonExe,
    [string]$TaskName = "TraderEye-WindowsAgent"
)

$ErrorActionPreference = "Stop"
if ($env:OS -ne "Windows_NT") { throw "This installer must run on Windows." }

$repo = (Resolve-Path -LiteralPath $RepositoryPath).Path
$python = (Resolve-Path -LiteralPath $PythonExe).Path
if (-not (Test-Path -LiteralPath (Join-Path $repo "pyproject.toml"))) {
    throw "RepositoryPath does not contain pyproject.toml."
}

Push-Location $repo
try {
    & $python -c "import trader_eye_agent.main"
    if ($LASTEXITCODE -ne 0) {
        throw "The selected Python environment cannot import trader_eye_agent. Install the project first."
    }
}
finally { Pop-Location }

$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $python -Argument "-m trader_eye_agent.main" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
$trigger.Delay = "PT30S"

$settingsParams = @{
    StartWhenAvailable = $true
    RestartCount = 999
    RestartInterval = (New-TimeSpan -Minutes 1)
    MultipleInstances = "IgnoreNew"
    ExecutionTimeLimit = (New-TimeSpan -Seconds 0)
    DontStopIfGoingOnBatteries = $true
    AllowStartIfOnBatteries = $true
}
$settings = New-ScheduledTaskSettingsSet @settingsParams

$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited
$description = "Trader Eye read-only MT5 Agent. Runs in the interactive user session to attach to the logged-in MT5 terminal."

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description $description -Force | Out-Null

Write-Host ("Registered scheduled task '{0}' for {1}." -f $TaskName, $currentUser)
Write-Host "It starts 30 seconds after interactive logon and restarts after process exit."
Write-Host "Ensure MT5 is installed/logged in and required secrets/configuration are provisioned."
Write-Host ("Start now with: Start-ScheduledTask -TaskName '{0}'" -f $TaskName)
