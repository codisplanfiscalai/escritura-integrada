#Requires -RunAsAdministrator
param([Parameter(Mandatory)][string]$Executable)
$ErrorActionPreference='Stop'
$path=(Resolve-Path -LiteralPath $Executable).Path
$arguments='"'+$path+'" --windows-service'
$service=Get-CimInstance Win32_Service -Filter "Name='EscrituraSync'"
if ($service) {
    if ($service.PathName -ne $arguments) { throw 'O serviço existente aponta para outro executável. Confira o caminho instalado.' }
    if ($service.State -ne 'Running') { Start-Service EscrituraSync }
    Write-Output "Serviço já registrado para $($service.StartName)."
    return
}
$credential=Get-Credential -Message 'Conta Windows que configurou o Escritura Sync (com direito de logon como serviço)'
New-Service -Name EscrituraSync -DisplayName 'Escritura Sync' -BinaryPathName $arguments -StartupType Automatic -Credential $credential
Start-Service EscrituraSync
