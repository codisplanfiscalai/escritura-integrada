#Requires -Version 5.1
param([Parameter(Mandatory)][string]$Executable)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()

function Invoke-Binding([string]$Action, [hashtable]$Config) {
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = (Resolve-Path -LiteralPath $Executable).Path
    $start.Arguments = '--installer-bind'
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.StandardOutputEncoding = [Text.Encoding]::UTF8
    $start.StandardErrorEncoding = [Text.Encoding]::UTF8
    $process = [Diagnostics.Process]::Start($start)
    try {
        $output = $process.StandardOutput.ReadToEndAsync()
        $failure = $process.StandardError.ReadToEndAsync()
        $json = @{action = $Action; config = $Config} | ConvertTo-Json -Depth 4 -Compress
        $bytes = [Text.Encoding]::UTF8.GetBytes($json)
        try { $process.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length) }
        finally {
            [Array]::Clear($bytes, 0, $bytes.Length)
            $process.StandardInput.Close()
        }
        if (-not $process.WaitForExit(60000)) {
            $process.Kill()
            throw 'Tempo de conexão excedido. Você pode configurar a instalação depois.'
        }
        if ($process.ExitCode -ne 0) {
            # The token travels on stdin and is never printed by the provisioner.
            throw $failure.Result.Trim()
        }
        if ($Action -eq 'verify') { return ($output.Result | ConvertFrom-Json) }
    } finally { $process.Dispose() }
}

$form = New-Object Windows.Forms.Form
$form.Text = 'Configuração inicial do Escritura Sync'
$form.StartPosition = 'CenterScreen'
$form.ClientSize = New-Object Drawing.Size(590, 380)
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.MinimizeBox = $false

function Add-Field([string]$Label, [int]$Top, [int]$Height, [bool]$Multiline = $false) {
    $labelControl = New-Object Windows.Forms.Label
    $labelControl.Text = $Label
    $labelControl.SetBounds(18, $Top, 552, 20)
    $form.Controls.Add($labelControl)
    $inputControl = New-Object Windows.Forms.TextBox
    $inputControl.AccessibleName = $Label
    $inputControl.Multiline = $Multiline
    $inputControl.SetBounds(18, $Top + 22, 552, $Height)
    $form.Controls.Add($inputControl)
    return $inputControl
}

$url = Add-Field 'URL HTTPS do Escritura' 12 23
$cnpj = Add-Field 'CNPJ do estabelecimento' 61 23
$token = Add-Field 'Token do sincronizador emitido pelo Escritura' 110 23
$token.UseSystemPasswordChar = $true
$token.MaxLength = 4096
$folders = Add-Field 'Pastas monitoradas, uma por linha (opcional)' 159 56 $true
$folders.ScrollBars = 'Vertical'
$service = New-Object Windows.Forms.CheckBox
$service.Text = 'Instalar e iniciar o serviço Windows após vincular'
$service.SetBounds(18, 245, 550, 25)
$form.Controls.Add($service)

$status = New-Object Windows.Forms.Label
$status.SetBounds(18, 277, 540, 52)
$status.Text = 'Você pode pular esta etapa e concluir o vínculo pelo aplicativo.'
$form.Controls.Add($status)
$verify = New-Object Windows.Forms.Button
$verify.Text = 'Verificar e salvar'
$verify.SetBounds(18, 335, 166, 28)
$form.Controls.Add($verify)
$skip = New-Object Windows.Forms.Button
$skip.Text = 'Configurar depois'
$skip.SetBounds(405, 335, 165, 28)
$skip.Add_Click({ $form.Close() })
$form.Controls.Add($skip)
$form.CancelButton = $skip
$form.AcceptButton = $verify

$verify.Add_Click({
    $verify.Enabled = $false
    $skip.Enabled = $false
    try {
        $config = @{
            url = $url.Text.Trim()
            est = ($cnpj.Text -replace '[. /-]', '').Trim().ToUpperInvariant()
            token = $token.Text.Trim()
            dirs = @($folders.Lines | ForEach-Object { $_.Trim() } | Where-Object { $_ })
        }
        $status.Text = 'Verificando o CNPJ autorizado pelo token…'
        $status.Refresh()
        $verified = Invoke-Binding 'verify' $config
        $confirm = [Windows.Forms.MessageBox]::Show(
            $form, "Empresa: $($verified.company_name)`nCNPJ autorizado: $($verified.establishment)`n`nSalvar o vínculo?",
            'Conferir vínculo', 'YesNo', 'Question')
        if ($confirm -ne [Windows.Forms.DialogResult]::Yes) {
            $status.Text = 'Confira os dados ou escolha configurar depois.'
            return
        }
        $status.Text = 'Salvando o vínculo…'
        $status.Refresh()
        Invoke-Binding 'commit' $config
        $token.Clear()
        if ($service.Checked) {
            try {
                $serviceScript = Join-Path $PSScriptRoot 'install-windows.ps1'
                $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
                $serviceArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$serviceScript`" -Executable `"$Executable`" -ExpectedSid `"$sid`""
                $result = Start-Process 'powershell.exe' -Verb RunAs -ArgumentList $serviceArgs -Wait -PassThru
                if ($result.ExitCode -ne 0) { throw 'O serviço não iniciou.' }
            } catch {
                [void][Windows.Forms.MessageBox]::Show(
                    $form, 'Vínculo salvo. Inicie o serviço pelo Escritura Sync quando a conta Windows estiver pronta.',
                    'Serviço Windows', 'OK', 'Warning')
            }
        }
        $form.Close()
    } catch {
        $status.Text = $_.Exception.Message
    } finally {
        $verify.Enabled = $true
        $skip.Enabled = $true
    }
})
[void]$form.ShowDialog()
