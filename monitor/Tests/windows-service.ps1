param([Parameter(Mandatory)][string]$Installer)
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
Install
$panel.Refresh()
if(!$panel.HasExited -or (Get-Service EscritureMonitor).Status -ne 'Running' -or !(Test-Path "$data\pausado")){throw 'Atualização com o monitor em uso não preservou o estado.'}
Remove-Item "$data\pausado"
Await-State { (Get-Content "$data\atividade.json" -Raw | ConvertFrom-Json).State -eq 'Coleta ativa' }

& "$PSScriptRoot\windows-update.ps1" -Installer $Installer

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
