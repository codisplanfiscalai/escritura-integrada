#Requires -RunAsAdministrator
param([Parameter(Mandatory)][string]$Executable)
$ErrorActionPreference='Stop'
$path=(Resolve-Path -LiteralPath $Executable).Path
$credential=Get-Credential -Message 'Conta Windows que configurou o Escritura Sync (com direito de logon como serviço)'
New-Service -Name EscrituraSync -DisplayName 'Escritura Sync' -BinaryPathName ('"'+$path+'" --windows-service') -StartupType Automatic -Credential $credential
Start-Service EscrituraSync
