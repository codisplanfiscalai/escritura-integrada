param([Parameter(Mandatory)][string]$Executable)
$ErrorActionPreference='Stop'
$name='EscrituraSync'
try {
    # O SCM utiliza uma conta de teste local ao runner. Não acessa a fila do usuário.
    New-Service -Name $name -BinaryPathName ('"'+$Executable+'" --windows-service') -StartupType Automatic | Out-Null
    Start-Service $name
    $installed=Get-CimInstance Win32_Service -Filter "Name='EscrituraSync'"
    if ($installed.StartMode -ne 'Auto') {throw 'O SCM não registrou a inicialização automática.'}
    $scm=$installed.ProcessId
    $worker=$null
    for($i=0; $i -lt 30 -and -not $worker; $i++){
        $supervisor=Get-CimInstance Win32_Process -Filter "ParentProcessId=$scm" | Where-Object { $_.CommandLine -match '--service' } | Select-Object -First 1
        if ($supervisor) {
            $worker=Get-CimInstance Win32_Process -Filter "ParentProcessId=$($supervisor.ProcessId)" | Where-Object { $_.CommandLine -match '--worker' } | Select-Object -First 1
        }
        if (-not $worker){Start-Sleep -Seconds 1}
    }
    if (-not $worker){throw 'O SCM não iniciou o processo de sincronização.'}
    Stop-Service $name
    if ((Get-Service $name).Status -ne 'Stopped') { throw 'O serviço não parou.' }
    Start-Service $name
    $restarted = Get-CimInstance Win32_Service -Filter "Name='EscrituraSync'"
    if ($restarted.State -ne 'Running' -or $restarted.ProcessId -eq $scm) {
        throw 'O serviço não retomou pelo SCM.'
    }
    Write-Output 'O SCM iniciou supervisor e worker e retomou o serviço após parada.'
} finally {
    if (Get-Service $name -ErrorAction SilentlyContinue) {Stop-Service $name; sc.exe delete $name}
}
