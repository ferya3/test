<#
  Install the proforma sender on the accounting PC (Windows PowerShell 5.1).
  Creates the folder, downloads the sender script, writes config.json and
  registers a scheduled task that runs it every 5 minutes.
  Safe to run again: an existing customers.csv is kept.
#>
param(
  [Parameter(Mandatory = $true)][string]$UploadKey,
  [string]$Folder = 'C:\Proforma',
  [string]$ServerUrl = 'https://invoice.kiyanbehsaz.com',
  [string]$Ref = 'claude/project-thread-y9j6qc',
  [string]$Source = ''
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

if ($UploadKey -notmatch '^[0-9a-f]{64}$') { throw 'UploadKey must be the 64-character key printed by the server setup.' }

$agentDir = Join-Path $Folder 'agent'
foreach ($d in @($Folder, $agentDir, (Join-Path $Folder 'outbox'), (Join-Path $Folder 'sent'), (Join-Path $Folder 'error'))) {
  New-Item -ItemType Directory -Force -Path $d | Out-Null
}

$script = Join-Path $agentDir 'send-proformas.ps1'
if ($Source) {
  Copy-Item -LiteralPath $Source -Destination $script -Force
} else {
  $url = "https://raw.githubusercontent.com/ferya3/test/$Ref/proforma-link/agent/send-proformas.ps1"
  Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $script
}
Write-Output "Script:  $script"

$cfg = [ordered]@{ Folder = $Folder; ServerUrl = $ServerUrl; UploadKey = $UploadKey; NameColumn = 'نام'; MobileColumn = 'موبایل' }
$json = $cfg | ConvertTo-Json
[IO.File]::WriteAllText((Join-Path $agentDir 'config.json'), $json, (New-Object Text.UTF8Encoding($false)))
Write-Output "Config:  $(Join-Path $agentDir 'config.json')"

$csv = Join-Path $Folder 'customers.csv'
if (-not (Test-Path -LiteralPath $csv)) {
  [IO.File]::WriteAllText($csv, "نام,موبایل`r`n", (New-Object Text.UTF8Encoding($true)))
  Write-Output "Created empty $csv  <-- fill it from Rahkaran (columns: نام, موبایل)"
} else {
  Write-Output "Kept existing $csv"
}

try {
  $r = Invoke-RestMethod -Uri ($ServerUrl.TrimEnd('/') + '/health') -TimeoutSec 15
  Write-Output "Server:  ok=$($r.ok)"
} catch { Write-Output "Server:  NOT reachable from this PC ($($_.Exception.Message))" }

if (Get-Command Register-ScheduledTask -ErrorAction SilentlyContinue) {
  $taskName = 'Proforma sender'
  $action  = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
  $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
  $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
  Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
  Write-Output "Task:    '$taskName' runs every 5 minutes"
} else {
  Write-Output 'Task:    skipped (Register-ScheduledTask not available here)'
}
Write-Output ''
Write-Output "Done. Put a PDF named after the customer (e.g. شاکر.pdf) in $(Join-Path $Folder 'outbox')."
