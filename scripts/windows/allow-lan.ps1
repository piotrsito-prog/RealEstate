<#
.SYNOPSIS
  Dodaje regułę zapory Windows dla strony RealEstate w sieci domowej (WEB-19, decyzja 0008).

.DESCRIPTION
  Reguła "RealEstate LAN": ruch przychodzący TCP na porcie -Port, tylko z lokalnej podsieci
  (RemoteAddress LocalSubnet) i tylko w profilu sieci Prywatna. Profilu Publiczna nie dotyka.
  Uruchamiać jako administrator. Usuwanie: remove-lan.ps1.

  Sieć domowa musi mieć profil Prywatna. Sprawdzenie i zmiana (jako administrator):
    Get-NetConnectionProfile
    Set-NetConnectionProfile -InterfaceAlias "<alias>" -NetworkCategory Private

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\allow-lan.ps1
  powershell -ExecutionPolicy Bypass -File scripts\windows\allow-lan.ps1 -Port 8080
#>
param(
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$name = "RealEstate LAN"

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
         ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Write-Error "Uruchom PowerShell jako administrator."
    exit 1
}

Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $name -Direction Inbound -Protocol TCP -LocalPort $Port `
    -RemoteAddress LocalSubnet -Profile Private -Action Allow | Out-Null
Write-Output "Dodano regułę zapory '$name' (TCP $Port, LocalSubnet, profil Prywatna)."

$public = Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -eq "Public" }
foreach ($p in $public) {
    Write-Output ("UWAGA: sieć '{0}' (interfejs '{1}') ma profil Publiczna - reguła w niej nie działa." -f $p.Name, $p.InterfaceAlias)
    Write-Output ("  Jeśli to sieć domowa: Set-NetConnectionProfile -InterfaceAlias '{0}' -NetworkCategory Private" -f $p.InterfaceAlias)
}

# Zasady grupy (komputer firmowy) mogą wyłączać reguły lokalne zapory.
$gpo = Get-NetFirewallProfile -PolicyStore ActiveStore -Name Private -ErrorAction SilentlyContinue
if ($gpo -and $gpo.AllowLocalFirewallRules -eq "False") {
    Write-Output "UWAGA: zasady grupy wyłączają lokalne reguły zapory w profilu Prywatna - reguła nie zadziała."
}
Write-Output "Start serwera: uv run realestate serve --lan"
