param([Parameter(Mandatory)][string]$Installer, [ValidateSet('windows-x64','windows-x86')][string]$Platform='windows-x64')
$ErrorActionPreference='Stop'
$root=Join-Path $env:ProgramFiles 'Escriture Monitor'
$data=Join-Path $env:ProgramData 'EscritureMonitorData'
$exe=Join-Path $root 'app\Escriture.Monitor.exe'
function Install {
    $setup=Start-Process $Installer -ArgumentList '/S' -Wait -PassThru
    if($setup.ExitCode -ne 0){
        Get-Content "$root\instalacao.log" -ErrorAction SilentlyContinue
        throw "Instalação falhou: $($setup.ExitCode)"
    }
}
function Await-State([scriptblock]$test) {
    $until=(Get-Date).AddSeconds(50)
    do { if (& $test) {return}; Start-Sleep -Milliseconds 500 } while ((Get-Date) -lt $until)
    # O runner contém apenas os vínculos fictícios deste teste. Nunca imprima empresas.json ou tokens.
    $service = Get-Service EscritureMonitor -ErrorAction SilentlyContinue
    $snapshot = $null
    $activityFile = Join-Path $data 'atividade.json'
    if (Test-Path -LiteralPath $activityFile) {
        $snapshot = Get-Content -LiteralPath $activityFile -Raw -ErrorAction Continue | ConvertFrom-Json -ErrorAction Continue
    }
    Write-Host "Serviço=$($service.Status) | estado informado=$($snapshot.State) | marcador de pausa=$(Test-Path (Join-Path $data 'pausado'))"
    if ($snapshot.Activity) { Write-Host "Última atividade na instalação de teste: $($snapshot.Activity[0])" }
    throw "Tempo esgotado: $test"
}
Install
$svc=Get-CimInstance Win32_Service -Filter "Name='EscritureMonitor'"
if($svc.State -ne 'Running' -or $svc.StartMode -ne 'Auto' -or $svc.StartName -ne 'NT SERVICE\EscritureMonitor'){throw 'Conta ou inicialização do serviço divergente.'}
if((Get-Item $exe).VersionInfo.ProductName -ne 'Escriture Monitor'){throw 'Produto incorreto.'}
if(!(Test-Path (Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Escriture Monitor.lnk'))){throw 'Atalho ausente.'}
Await-State {Test-Path "$data\atividade.json"}
if(!(Get-ScheduledTask -TaskName EscritureMonitorUpdate) -or !(Get-ScheduledTask -TaskName EscritureMonitorBandeja)){throw 'Agendamento ausente.'}
Start-Process $exe
function Panel { Get-Process Escriture.Monitor -ErrorAction SilentlyContinue | Where-Object {$_.SessionId -eq (Get-Process -Id $PID).SessionId -and $_.MainWindowTitle -eq 'Escriture Monitor'} | Select-Object -First 1 }
Await-State {Panel}
$panel=Panel
$null=$panel.CloseMainWindow()
Start-Sleep -Seconds 2
if ($panel.HasExited -or (Get-Service EscritureMonitor).Status -ne 'Running'){throw 'Fechar a janela encerrou a coleta ou bandeja.'}
[IO.File]::WriteAllText("$data\pausado",'')
Await-State { (Get-Content "$data\atividade.json" -Raw | ConvertFrom-Json).State -eq 'Coleta pausada' }
# Exercise the handover from the interactive installer to the service before login.
Add-Type -AssemblyName System.Security
$initial=@{Origin='https://escriture.example';Token='fixture-monitor';Company=1;TaxId='12345678000195';Installation='fixture';Uf='35'}
$bytes=[Text.Encoding]::UTF8.GetBytes(($initial | ConvertTo-Json -Compress))
$handover=Join-Path $data 'vinculo-inicial.bin'
[IO.File]::WriteAllBytes($handover,[Security.Cryptography.ProtectedData]::Protect($bytes,$null,'LocalMachine'))
Restart-Service EscritureMonitor
Await-State { !(Test-Path $handover) -and (Test-Path "$data\empresas.json") }
$saved=@(Get-Content "$data\empresas.json" -Raw | ConvertFrom-Json)[0]
if ($saved.Profile.Binding.TaxId -ne $initial.TaxId -or $saved.Profile.Uf -ne '35') {throw 'Empresa do instalador divergente.'}
$plain=[Security.Cryptography.ProtectedData]::Unprotect([Convert]::FromBase64String($saved.Secret),$null,'LocalMachine')
if ([Text.Encoding]::UTF8.GetString($plain) -ne $initial.Token) {throw 'Token inicial indisponível para o serviço.'}
Stop-Service EscritureMonitor
Remove-Item "$data\empresas.json"
Start-Service EscritureMonitor
Install
$panel.Refresh()
if(!$panel.HasExited -or (Get-Service EscritureMonitor).Status -ne 'Running' -or !(Test-Path "$data\pausado")){throw 'Atualização com o monitor em uso não preservou o estado.'}
Remove-Item "$data\pausado"
Await-State { (Get-Content "$data\atividade.json" -Raw | ConvertFrom-Json).State -eq 'Coleta ativa' }

& "$PSScriptRoot\windows-update.ps1" -Installer $Installer -Platform $Platform

# Exercise the same named-account setup path with an ephemeral account, without UI automation of the Windows credential dialog.
Start-Process "$root\Desinstalar.exe" -ArgumentList "/S _?=$root" -Wait
Await-State {!(Get-Service EscritureMonitor -ErrorAction SilentlyContinue)}
$account='MonitorCiLocal'
$secret=ConvertTo-SecureString ('Ci!'+[guid]::NewGuid().ToString('N')+'aB') -AsPlainText -Force
$user=New-LocalUser -Name $account -Password $secret
try {
    New-Item -ItemType Directory -Force -Path "$root\app.next" | Out-Null
    Copy-Item 'build\monitor\*' "$root\app.next" -Recurse
    $credential=[PSCredential]::new("$env:COMPUTERNAME\$account",$secret)
    & "$PSScriptRoot\..\Installer\MonitorSetup.ps1" -SourceDirectory $root -Mode user -ServiceCredential $credential
    if ($LASTEXITCODE) { throw 'Falha ao instalar com identidade Windows.' }
    $svc=Get-CimInstance Win32_Service -Filter "Name='EscritureMonitor'"
    if ($svc.State -ne 'Running' -or $svc.StartMode -ne 'Auto' -or !$svc.StartName.EndsWith("\$account")) {throw 'Identidade de serviço incorreta.'}
    [IO.File]::WriteAllText("$data\pausado",'')
    Await-State { (Get-Content "$data\atividade.json" -Raw | ConvertFrom-Json).State -eq 'Coleta pausada' }
} finally {
    & "$PSScriptRoot\..\Installer\MonitorSetup.ps1" -Action Uninstall
    Remove-LocalUser -SID $user.SID
}
