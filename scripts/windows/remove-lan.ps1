<#
.SYNOPSIS
  Usuwa regułę zapory "RealEstate LAN" dodaną przez allow-lan.ps1 (WEB-19).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\remove-lan.ps1
#>
$ErrorActionPreference = "Stop"
$name = "RealEstate LAN"
$rules = Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
if ($rules) {
    $rules | Remove-NetFirewallRule
    Write-Output "Usunięto regułę zapory '$name'."
} else {
    Write-Output "Brak reguły '$name'."
}
