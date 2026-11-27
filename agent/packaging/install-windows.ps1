#Requires -RunAsAdministrator
param(
    [Parameter(Mandatory)][string]$Executable,
    [string]$ExpectedSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
)
$ErrorActionPreference='Stop'
$path=(Resolve-Path -LiteralPath $Executable).Path
$arguments='"'+$path+'" --windows-service'
function Same-Profile([string]$Account) {
    if ($Account.StartsWith('.\')) { $Account = $env:COMPUTERNAME + $Account.Substring(1) }
    $principal = New-Object Security.Principal.NTAccount($Account)
    if ($principal.Translate([Security.Principal.SecurityIdentifier]).Value -ne $ExpectedSid) {
        throw 'Use a mesma conta Windows que configurou o Escritura Sync.'
    }
}
$service=Get-CimInstance Win32_Service -Filter "Name='EscrituraSync'"
if ($service) {
    if ($service.PathName -ne $arguments) { throw 'O serviço existente aponta para outro executável. Confira o caminho instalado.' }
    Same-Profile $service.StartName
    if ($service.State -ne 'Running') { Start-Service EscrituraSync }
    Write-Output "Serviço já registrado para $($service.StartName)."
    return
}
$credential=Get-Credential -Message 'Conta Windows que configurou o Escritura Sync (com direito de logon como serviço)'
if (-not $credential) { throw 'A instalação do serviço foi cancelada.' }
Same-Profile $credential.UserName
New-Service -Name EscrituraSync -DisplayName 'Escritura Sync' -BinaryPathName $arguments -StartupType Automatic -Credential $credential
Start-Service EscrituraSync
