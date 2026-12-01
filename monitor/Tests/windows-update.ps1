param([Parameter(Mandatory)][string]$Installer, [ValidateSet('windows-x64','windows-x86')][string]$Platform='windows-x64')
$ErrorActionPreference='Stop'
$root=Join-Path $env:ProgramFiles 'Escriture Monitor'
$config=Join-Path $root 'distribuicao.json'
$original=[IO.File]::ReadAllBytes($config)
$Installer=(Get-Item -LiteralPath $Installer).FullName
$fixture=New-TemporaryFile
Remove-Item $fixture
$null=New-Item -ItemType Directory $fixture.FullName
$server=$null
$certificate=$null
$signer=[Security.Cryptography.ECDsa]::Create([Security.Cryptography.ECCurve+NamedCurves]::nistP256)
Push-Location $fixture.FullName
try {
    $openssl=Join-Path $env:ProgramFiles 'Git\usr\bin\openssl.exe'
    & $openssl req -x509 -newkey rsa:2048 -nodes -keyout tls.key -out tls.pem -days 1 -subj '/CN=localhost' -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1'
    if ($LASTEXITCODE) {throw 'Falha ao gerar o certificado de teste.'}
    & $openssl x509 -in tls.pem -outform der -out tls.cer
    $certificate=Import-Certificate -FilePath tls.cer -CertStoreLocation Cert:\LocalMachine\Root
    $server=Start-Process python -ArgumentList @("`"$PSScriptRoot\update-server.py`"","`"$($fixture.FullName)`"") -PassThru -WindowStyle Hidden
    $until=(Get-Date).AddSeconds(20)
    while (!(Test-Path port) -and (Get-Date) -lt $until) {Start-Sleep -Milliseconds 200}
    $origin='https://127.0.0.1:'+(Get-Content port)
    $feed=New-Item -Type Directory -Path "distribution\monitor\$Platform\packages" -Force
    $sha=(Get-FileHash $Installer).Hash.ToLowerInvariant()
    $payload=Join-Path $feed.FullName $sha
    $manifest=@{product='monitor';platform=$Platform;version='999.0.0';size=(Get-Item $Installer).Length;sha256=$sha} | ConvertTo-Json -Compress
    $public=[Convert]::ToBase64String($signer.ExportSubjectPublicKeyInfo())
    $signature=$signer.SignData([Text.Encoding]::UTF8.GetBytes($manifest),[Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.DSASignatureFormat]::Rfc3279DerSequence)
    @{manifest=$manifest;public_key=$public;signature=[Convert]::ToBase64String($signature)} | ConvertTo-Json -Compress | Set-Content (Join-Path $feed.Parent.FullName 'manifest') -Encoding ascii
    @{origin=$origin;public_key=$public} | ConvertTo-Json -Compress | Set-Content $config -Encoding ascii
    'incompleto' | Set-Content $payload
    $exe=Join-Path $root 'app\Escriture.Monitor.exe'
    $invalid=Start-Process $exe -ArgumentList '--update' -PassThru -Wait
    if ($invalid.ExitCode -ne 1 -or (Get-Content "$root\atualizacao.log" -Raw) -notmatch 'incompleto ou alterado') {throw 'O atualizador não detectou o pacote adulterado.'}
    Copy-Item $Installer $payload -Force
    $old=(Get-CimInstance Win32_Service -Filter "Name='EscritureMonitor'").ProcessId
    Start-ScheduledTask -TaskName EscritureMonitorUpdate
    $until=(Get-Date).AddMinutes(3)
    do {
        Start-Sleep -Seconds 1
        $service=Get-CimInstance Win32_Service -Filter "Name='EscritureMonitor'"
        if ($service.ProcessId -and $service.ProcessId -ne $old -and $service.State -eq 'Running' -and
            !(Test-Path "$root\manutencao")) { return }
    } while ((Get-Date) -lt $until)
    throw "Atualização agendada não reiniciou o serviço: $(Get-Content "$root\atualizacao.log" -Raw)"
} catch {
    Write-Host $_.ScriptStackTrace
    throw
} finally {
    Pop-Location
    if ($server -and !$server.HasExited) { $server.Kill(); $server.WaitForExit() }
    if ($certificate) {Remove-Item "Cert:\LocalMachine\Root\$($certificate.Thumbprint)"}
    [IO.File]::WriteAllBytes($config,$original)
    Remove-Item "$root\distribuicao.pub" -ErrorAction SilentlyContinue
    $signer.Dispose()
    Remove-Item $fixture.FullName -Recurse -Force
}
