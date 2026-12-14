<#
.SYNOPSIS
  Rejestruje zadania RealEstate w Harmonogramie zadań Windows (OPS-01).

.DESCRIPTION
  Tworzy trzy zadania dla bieżącego użytkownika:
    RealEstate-run      codziennie o -RunAt       (uv run realestate run)
    RealEstate-backup   codziennie o -BackupAt    (uv run realestate backup)
    RealEstate-rcn-sync 1. dnia miesiąca o -RcnAt (uv run realestate rcn-sync)
  Zadania uruchamiają się w katalogu projektu. Istniejące zadania o tych nazwach są zastępowane.
  Usuwanie: -Unregister.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\register-tasks.ps1
  powershell -ExecutionPolicy Bypass -File scripts\windows\register-tasks.ps1 -RunAt 06:30
  powershell -ExecutionPolicy Bypass -File scripts\windows\register-tasks.ps1 -Unregister
#>
param(
    [string]$RunAt = "07:00",
    [string]$BackupAt = "02:30",
    [string]$RcnAt = "04:00",
    [string]$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path,
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"
$names = @("RealEstate-run", "RealEstate-backup", "RealEstate-rcn-sync")

if ($Unregister) {
    foreach ($n in $names) {
        if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) {
            Unregister-ScheduledTask -TaskName $n -Confirm:$false
            Write-Output "Usunięto: $n"
        }
    }
    return
}

$uv = (Get-Command uv -ErrorAction Stop).Source

function New-RealEstateAction([string]$command) {
    New-ScheduledTaskAction -Execute $uv -Argument "run realestate $command" -WorkingDirectory $ProjectDir
}

$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew

$tasks = @(
    @{ Name = "RealEstate-run";      Cmd = "run";      Trigger = (New-ScheduledTaskTrigger -Daily -At $RunAt) },
    @{ Name = "RealEstate-backup";   Cmd = "backup";   Trigger = (New-ScheduledTaskTrigger -Daily -At $BackupAt) }
)

foreach ($t in $tasks) {
    Register-ScheduledTask -TaskName $t.Name -Action (New-RealEstateAction $t.Cmd) `
        -Trigger $t.Trigger -Settings $settings -Description "RealEstate: $($t.Cmd)" -Force | Out-Null
    Write-Output "Zarejestrowano: $($t.Name) ($($t.Cmd))"
}
# Wyzwalacz miesięczny: cmdlet New-ScheduledTaskTrigger go nie obsługuje — używamy schtasks.exe.
# schtasks nie ustawia katalogu roboczego, więc polecenie samo przechodzi do katalogu projektu.
$rcnCmd = "powershell -NoProfile -Command `"Set-Location -LiteralPath '$ProjectDir'; & '$uv' run realestate rcn-sync`""
schtasks.exe /Create /F /TN "RealEstate-rcn-sync" /SC MONTHLY /D 1 /ST $RcnAt /TR $rcnCmd | Out-Null
if ($LASTEXITCODE -ne 0) { throw "schtasks: nie udało się utworzyć RealEstate-rcn-sync" }
Write-Output "Zarejestrowano: RealEstate-rcn-sync (rcn-sync, 1. dnia miesiąca)"

Write-Output "Katalog projektu: $ProjectDir"
