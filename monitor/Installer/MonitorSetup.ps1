param([ValidateSet('Install','Uninstall')][string]$Action='Install',
      [ValidateSet('dedicated','user')][string]$Mode='dedicated',
      [string]$SourceDirectory, [switch]$Silent,
      [Management.Automation.PSCredential]$ServiceCredential)
$ErrorActionPreference='Stop'
# Resolve the operating-system modules from protected directories, also when a PowerShell 7 caller launched setup.
$winModules=Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\Modules'
$env:PSModulePath=((Join-Path $PSHOME 'Modules'),$winModules | Select-Object -Unique) -join [IO.Path]::PathSeparator
$serviceControl=Join-Path ([Environment]::SystemDirectory) 'sc.exe'
$registry='HKLM:\SOFTWARE\Escriture\Monitor'
$root=Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'Escriture Monitor'
$app=Join-Path $root 'app'
$data=Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'EscritureMonitorData'
$name='EscritureMonitor'
$marker=Join-Path $root 'manutencao'
$installed=Get-ItemProperty $registry -ErrorAction SilentlyContinue
$identityRegistry='HKLM:\SOFTWARE\Escriture\MonitorDados'
$previous=Join-Path $root 'app.previous'
$next=Join-Path $root 'app.next'
$credential=$null
$switched=$false
$oldMoved=$false
$created=$false
$stagedEnrollment=$false
$marked=$false
$service=Get-Service $name -ErrorAction SilentlyContinue

function Stop-Clients {
    foreach ($p in @(Get-Process Escriture.Monitor -ErrorAction SilentlyContinue)) {
        $location=$p.Path
        if (!$location) { continue }
        if ($location -eq (Join-Path $app 'Escriture.Monitor.exe')) {
            if (!$p.WaitForExit(30000)) { throw 'O painel do Escriture Monitor está ocupado. Tente novamente ao concluir a operação.' }
        } elseif ($location -eq (Join-Path $env:LOCALAPPDATA 'Programs\Escriture Monitor\Escriture.Monitor.exe')) {
            $null=$p.CloseMainWindow()
            if (!$p.WaitForExit(30000)) { throw 'O monitor anterior está ocupado. Feche a janela e tente novamente.' }
        }
    }
}

function Set-DataAccess([string]$accountSid,[string]$operatorSid) {
    if (!(Test-Path -LiteralPath $data)) { $null=New-Item -ItemType Directory -Path $data }
    $folder=Get-Item -LiteralPath $data
    if (($folder.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        (Get-Acl $data).GetOwner([Security.Principal.SecurityIdentifier]).Value -notin @('S-1-5-32-544','S-1-5-18',[Security.Principal.WindowsIdentity]::GetCurrent().User.Value)) {
        throw 'O diretório de dados tem proprietário ou tipo inesperado.'
    }
    $acl=Get-Acl $data
    $acl.SetAccessRuleProtection($true,$false)
    foreach($rule in @($acl.Access)) { $null=$acl.RemoveAccessRuleSpecific($rule) }
    foreach($sid in @('S-1-5-18','S-1-5-32-544',$accountSid,$operatorSid) | Select-Object -Unique) {
        $right=if($sid -in @('S-1-5-18','S-1-5-32-544')) {'FullControl'} else {'Modify'}
        $id=[Security.Principal.SecurityIdentifier]::new($sid)
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($id,$right,'ContainerInherit,ObjectInherit','None','Allow'))
    }
    Set-Acl -LiteralPath $data -AclObject $acl
}

function Select-Company([string]$defaultOrigin) {
    Add-Type -AssemblyName System.Windows.Forms,System.Drawing,System.Net.Http
    $form=New-Object Windows.Forms.Form
    $form.Text='Escriture Monitor · Configurar empresa'
    $form.ClientSize=New-Object Drawing.Size(550,240)
    $form.StartPosition='CenterScreen'
    $form.FormBorderStyle='FixedDialog'
    $form.MaximizeBox=$false
    function Label([string]$text,[int]$y) {
        $label=New-Object Windows.Forms.Label
        $label.Text=$text
        $label.SetBounds(16,$y,518,30)
        $form.Controls.Add($label)
    }
    Label 'Informe o token de Empresas → Editar empresa → Monitor Escriture.' 15
    Label 'Endereço do Escriture' 48
    $url=New-Object Windows.Forms.TextBox
    $url.SetBounds(16,72,518,26)
    $url.Text=$defaultOrigin
    $form.Controls.Add($url)
    Label 'Token da instalação' 108
    $secret=New-Object Windows.Forms.TextBox
    $secret.UseSystemPasswordChar=$true
    $secret.SetBounds(16,132,518,26)
    $form.Controls.Add($secret)
    $ok=New-Object Windows.Forms.Button
    $ok.Text='Conferir empresa'
    $ok.SetBounds(360,182,174,34)
    $ok.DialogResult='OK'
    $form.Controls.Add($ok)
    $form.AcceptButton=$ok
    $handler=[Net.Http.HttpClientHandler]::new()
    $handler.AllowAutoRedirect=$false
    $http=[Net.Http.HttpClient]::new($handler)
    $http.Timeout=[TimeSpan]::FromSeconds(20)
    try {
        while ($form.ShowDialog() -eq 'OK') {
            try {
                $address=[uri]$url.Text.Trim()
                if ($address.Scheme -ne 'https' -or $address.UserInfo -or $address.PathAndQuery -ne '/' -or $address.Fragment) {throw 'Informe a origem HTTPS do Escriture.'}
                $origin=$address.GetLeftPart([UriPartial]::Authority)
                $token=$secret.Text.Trim()
                if (!$token){throw 'Informe o token emitido para a instalação.'}
                $http.DefaultRequestHeaders.Authorization=[Net.Http.Headers.AuthenticationHeaderValue]::new('Bearer',$token)
                $body=$http.GetStringAsync("$origin/integrations/v1/monitor/binding").GetAwaiter().GetResult() | ConvertFrom-Json
                if (!$body.company_id -or !$body.installation_id -or !$body.establishment) {throw 'O servidor retornou um vínculo incompleto.'}
                $message="Empresa: $($body.company_name)`nCNPJ do estabelecimento: $($body.establishment)`nUF: $($body.state) · $($body.uf)`n`nVincular esta empresa ao computador?"
                if ([Windows.Forms.MessageBox]::Show($message,'Monitor Escriture','YesNo','Question','Button2') -eq 'Yes'){
                    return @{Origin=$origin;Token=$token;Company=$body.company_id;TaxId=$body.establishment;Installation=$body.installation_id;Uf=$body.uf}
                }
            } catch {
                [void][Windows.Forms.MessageBox]::Show("Confira o endereço, o token e a conexão com o Escriture.`n$($_.Exception.Message)",'Vínculo da empresa','OK','Warning')
            }
        }
        throw 'Configuração da empresa cancelada.'
    } finally { $secret.Clear(); $http.Dispose(); $form.Dispose() }
}

function ServiceRight([string]$sid) {
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Security.Principal;
public static class MonitorLogonRight {
    [StructLayout(LayoutKind.Sequential)] struct Attributes { public uint Length; public IntPtr Root,Name; public uint Flags; public IntPtr Descriptor,Qos; }
    [StructLayout(LayoutKind.Sequential)] struct Text { public ushort Length, MaximumLength; public IntPtr Buffer; }
    [DllImport("advapi32")] static extern uint LsaOpenPolicy(IntPtr machine,ref Attributes info,uint rights,out IntPtr handle);
    [DllImport("advapi32")] static extern uint LsaAddAccountRights(IntPtr policy,byte[] sid,ref Text right,uint count);
    [DllImport("advapi32")] static extern uint LsaClose(IntPtr policy);
    [DllImport("advapi32")] static extern uint LsaNtStatusToWinError(uint status);
    static void Check(uint status){if(status!=0)throw new Win32Exception((int)LsaNtStatusToWinError(status));}
    public static void Grant(string sid) {
        var id=new SecurityIdentifier(sid); var bytes=new byte[id.BinaryLength]; id.GetBinaryForm(bytes,0);
        var a=new Attributes(); a.Length=(uint)Marshal.SizeOf(a); IntPtr h;
        Check(LsaOpenPolicy(IntPtr.Zero,ref a,0x810,out h));
        string value="SeServiceLogonRight"; var t=new Text{Length=(ushort)(2*value.Length), MaximumLength=(ushort)(2*value.Length+2),Buffer=Marshal.StringToHGlobalUni(value)};
        try { Check(LsaAddAccountRights(h,bytes,ref t,1)); } finally { Marshal.FreeHGlobal(t.Buffer); LsaClose(h); }
    }
}
'@
    [MonitorLogonRight]::Grant($sid)
}

try {
    if ($Action -eq 'Install' -and !$installed) {
        $operator=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        $sessionId=(Get-Process -Id $PID).SessionId
        $explorer=Get-CimInstance Win32_Process -Filter "Name='explorer.exe' AND SessionId=$sessionId" | Select-Object -First 1
        if ($explorer) { $ownerInfo=Invoke-CimMethod -InputObject $explorer -MethodName GetOwnerSid; if (!$ownerInfo.ReturnValue) {$operator=$ownerInfo.Sid} }
        if ($Mode -eq 'user') {
            if ($ServiceCredential) {
                $credential=$ServiceCredential
            } else {
                if ($Silent) { throw 'A instalação com conta Windows requer a credencial interativa.' }
                $credential=Get-Credential -Message 'Informe COMPUTADOR\usuário ou DOMÍNIO\usuário e a senha da conta que executará o serviço Escriture Monitor antes do login.'
            }
            if (!$credential) { throw 'Configuração da conta cancelada.' }
            if ($credential.UserName.StartsWith('.\')) {
                $credential=[Management.Automation.PSCredential]::new($env:COMPUTERNAME+$credential.UserName.Substring(1), $credential.Password)
            }
            $accountSid=([Security.Principal.NTAccount]::new($credential.UserName)).Translate([Security.Principal.SecurityIdentifier]).Value
            $operator=$accountSid
        }
        if (Test-Path (Join-Path $data 'empresas.json')) {
            $prior=Get-ItemProperty $identityRegistry -ErrorAction SilentlyContinue
            if ($prior -and ($prior.AccountMode -ne $Mode -or ($Mode -eq 'user' -and $prior.AccountSid -ne $accountSid))) {
                throw 'Os vínculos existentes pertencem a outra identidade. Reinstale com a mesma conta para acessar os tokens e a fila.'
            }
        }
        $origin='https://escriture.codisplan.com.br'
        $publicKey=''
        $sidecar=Join-Path $SourceDirectory 'escriture-monitor.json'
        if (Test-Path -LiteralPath $sidecar) {
            $distribution=Get-Content -Raw -LiteralPath $sidecar | ConvertFrom-Json
            $url=[uri]$distribution.origin
            if ($url.Scheme -ne 'https' -or $url.UserInfo -or $url.PathAndQuery -ne '/' -or $url.Fragment) { throw 'Origem de distribuição inválida.' }
            $origin=$url.GetLeftPart([UriPartial]::Authority)
            $publicKey=[string]$distribution.public_key
            if ([Convert]::FromBase64String($publicKey).Length -ne 91) { throw 'Chave de distribuição inválida.' }
            if ($Silent) { throw 'Confirme a origem do pacote na instalação interativa inicial.' }
            Add-Type -AssemblyName System.Windows.Forms
            $digest=[Security.Cryptography.SHA256]::Create().ComputeHash([Convert]::FromBase64String($publicKey))
            $fingerprint=[BitConverter]::ToString($digest)
            $message="Autorizar este servidor a distribuir atualizações do Escriture Monitor neste computador?`n`n$origin`n`nChave da distribuição (SHA-256): $fingerprint"
            if ([Windows.Forms.MessageBox]::Show($message,'Distribuição do Escriture Monitor','YesNo','Question','Button2') -ne 'Yes') {
                throw 'Origem de atualização não autorizada.'
            }
        }
    }
    if ($installed -and !$service -and $Action -eq 'Install') { throw 'O serviço registrado nesta instalação está ausente.' }
    $enrollment=$null
    if ($Action -eq 'Install' -and !$installed -and !$Silent -and !$ServiceCredential -and !(Test-Path (Join-Path $data 'empresas.json'))) {
        $enrollment=Select-Company $origin
    }
    if ($service -and !$installed) { throw 'O nome do serviço está ocupado por outra instalação.' }
    if ($service) { Stop-Service $name; (Get-Service $name).WaitForStatus('Stopped',[TimeSpan]::FromSeconds(40)) }
    [IO.File]::WriteAllText($marker,$(if ($Action -eq 'Install') {'update'} else {'uninstall'}))
    $marked=$true
    Stop-Clients
    if ($Action -eq 'Install') {
        $shell=New-Object -ComObject WScript.Shell
        $legacyExe=Join-Path $env:LOCALAPPDATA 'Programs\Escriture Monitor\Escriture.Monitor.exe'
        foreach ($folder in @('Programs','Startup')) {
            foreach ($label in @('Escriture Monitor.lnk','Monitor Escriture.lnk')) {
                $link=Join-Path ([Environment]::GetFolderPath($folder)) $label
                if ((Test-Path $link) -and $shell.CreateShortcut($link).TargetPath -eq $legacyExe) {Remove-Item $link}
            }
        }
    }
    if ($Action -eq 'Uninstall') {
        Unregister-ScheduledTask -TaskName EscritureMonitorBandeja -Confirm:$false -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName EscritureMonitorUpdate -Confirm:$false -ErrorAction SilentlyContinue
        if ($service) { & $serviceControl delete $name; if($LASTEXITCODE){throw 'Falha ao remover o serviço.'} }
        if (Test-Path $registry) {Remove-Item $registry -Recurse}
        exit 0
    }
    if (!(Test-Path (Join-Path $next 'Escriture.Monitor.exe'))) {throw 'Pacote incompleto.'}
    if (Test-Path $previous) {Remove-Item $previous -Recurse -Force}
    if (Test-Path $app) {Move-Item $app $previous; $oldMoved=$true}
    Move-Item $next $app
    $switched=$true
    $binary='"'+(Join-Path $app 'Escriture.Monitor.exe')+'" --service'
    if (!$installed) {
        $null=New-Item $registry -Force
        New-ItemProperty $registry AccountMode -Value $Mode -Force | Out-Null
        New-ItemProperty $registry Origin -Value $origin -Force | Out-Null
        New-ItemProperty $registry OperatorSid -Value $operator -Force | Out-Null
        @{origin=$origin;public_key=$publicKey} | ConvertTo-Json -Compress | Set-Content (Join-Path $root 'distribuicao.json') -Encoding ASCII
        if ($Mode -eq 'user') {
            ServiceRight $accountSid
            $null=New-Service -Name $name -DisplayName 'Escriture Monitor' -BinaryPathName $binary -Credential $credential -StartupType Automatic
        } else {
            $result=Invoke-CimMethod -ClassName Win32_Service -MethodName Create -Arguments @{
                Name=$name; DisplayName='Escriture Monitor'; PathName=$binary; ServiceType=[byte]16;
                StartMode='Automatic'; StartName="NT SERVICE\$name"; ErrorControl=[byte]1
            }
            if($result.ReturnValue){throw "Falha ao registrar a conta virtual ($($result.ReturnValue))."}
        }
        $created=$true
        if($Mode -eq 'dedicated') {
            $accountSid=([Security.Principal.NTAccount]::new("NT SERVICE\$name")).Translate([Security.Principal.SecurityIdentifier]).Value
        }
        Set-DataAccess $accountSid $operator
        if ($enrollment) {
            Add-Type -AssemblyName System.Security
            $encoded=[Text.Encoding]::UTF8.GetBytes(($enrollment | ConvertTo-Json -Compress))
            try {
                $protected=[Security.Cryptography.ProtectedData]::Protect($encoded,$null,'LocalMachine')
                $pending=Join-Path $data 'vinculo-inicial.bin'
                [IO.File]::WriteAllBytes("$pending.tmp",$protected)
                Move-Item -Force -LiteralPath "$pending.tmp" -Destination $pending
                $stagedEnrollment=$true
                [IO.File]::WriteAllText((Join-Path $data 'conferir-configuracao'),'')
            } finally { [Array]::Clear($encoded,0,$encoded.Length) }
        }
        $null=New-Item $identityRegistry -Force
        New-ItemProperty $identityRegistry AccountMode -Value $Mode -Force | Out-Null
        New-ItemProperty $identityRegistry AccountSid -Value $accountSid -Force | Out-Null
    }
    # Use the SCM API for the final, quoted path. Avoid parsing an account password or a nested quoted command line.
    $svc=Get-CimInstance Win32_Service -Filter "Name='EscritureMonitor'"
    $result=Invoke-CimMethod -InputObject $svc -MethodName Change -Arguments @{PathName=$binary;StartMode='Automatic'}
    if($result.ReturnValue){throw "Falha ao configurar o serviço ($($result.ReturnValue))."}
    Start-Service $name
    (Get-Service $name).WaitForStatus('Running',[TimeSpan]::FromSeconds(30))
    $actionTask=New-ScheduledTaskAction -Execute (Join-Path $app 'Escriture.Monitor.exe') -Argument '--update'
    $triggers=@((New-ScheduledTaskTrigger -Daily -At '03:00'),(New-ScheduledTaskTrigger -AtStartup))
    $opts=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
    Register-ScheduledTask -TaskName EscritureMonitorUpdate -Action $actionTask -Trigger $triggers -Settings $opts -User SYSTEM -RunLevel Highest -Force | Out-Null
    $ownerSid=(Get-ItemProperty $registry).OperatorSid
    $trayAction=New-ScheduledTaskAction -Execute (Join-Path $app 'Escriture.Monitor.exe') -Argument '--minimizado'
    $trayPrincipal=New-ScheduledTaskPrincipal -UserId $ownerSid -LogonType Interactive -RunLevel Limited
    $trayOpts=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName EscritureMonitorBandeja -Action $trayAction -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $ownerSid) -Principal $trayPrincipal -Settings $trayOpts -Force | Out-Null
    Remove-Item $marker -Force
    $marked=$false
    Start-ScheduledTask -TaskName EscritureMonitorBandeja -ErrorAction SilentlyContinue
    & $serviceControl failure $name reset= 86400 actions= restart/60000/restart/60000/restart/120000 | Out-Null
} catch {
    $reason=$_.Exception.Message
    if ($switched) {
        Stop-Service $name -ErrorAction SilentlyContinue
        if (Test-Path $app) { Move-Item $app $next }
    }
    if ($oldMoved) { Move-Item $previous $app }
    if ($created) { & $serviceControl delete $name | Out-Null }
    if ($stagedEnrollment) {
        Remove-Item (Join-Path $data 'vinculo-inicial.bin'),(Join-Path $data 'conferir-configuracao') -Force -ErrorAction SilentlyContinue
    }
    if (!$installed -and $switched -and (Test-Path $registry)) {Remove-Item $registry -Recurse}
    if ($installed -and $service) {
        Start-Service $name -ErrorAction SilentlyContinue
        if ($marked) {Remove-Item $marker -Force -ErrorAction SilentlyContinue; $marked=$false}
        Start-ScheduledTask -TaskName EscritureMonitorBandeja -ErrorAction SilentlyContinue
    }
    [Console]::Error.WriteLine($reason)
    [IO.File]::WriteAllText((Join-Path $root 'instalacao.log'),$reason)
    exit 1
} finally {
    if ($marked) {Remove-Item $marker -Force -ErrorAction SilentlyContinue}
}
