#Requires -Version 5.1
param(
    [Parameter(Mandatory)][string]$Executable,
    [Parameter(Mandatory)][string]$OutputDirectory
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Drawing, System.Windows.Forms

function Find-Control($Parent, [string]$Name, $ControlType = $null) {
    $condition = New-Object Windows.Automation.PropertyCondition(
        [Windows.Automation.AutomationElement]::NameProperty, $Name)
    if ($null -ne $ControlType) {
        $typeCondition = New-Object Windows.Automation.PropertyCondition(
            [Windows.Automation.AutomationElement]::ControlTypeProperty, $ControlType)
        $condition = New-Object Windows.Automation.AndCondition($condition, $typeCondition)
    }
    $deadline = (Get-Date).AddSeconds(15)
    do {
        $element = $Parent.FindFirst([Windows.Automation.TreeScope]::Descendants, $condition)
        if ($null -ne $element) { return $element }
        Start-Sleep -Milliseconds 150
    } while ((Get-Date) -lt $deadline)
    throw "Controle ausente no assistente: $Name"
}

Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class TestWizardControls
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint message, IntPtr unused,
        string value, uint flags, uint timeout, out UIntPtr result);
    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool PostMessage(IntPtr hwnd, uint message, IntPtr wparam, IntPtr lparam);
    [DllImport("user32.dll")]
    public static extern IntPtr GetParent(IntPtr handle);
    [DllImport("user32.dll")]
    public static extern int GetDlgCtrlID(IntPtr handle);
}
'@

function Set-Field($Parent, [string]$Name, [string]$Value) {
    $element = Find-Control $Parent $Name ([Windows.Automation.ControlType]::Edit)
    $result = [UIntPtr]::Zero
    $handle = [IntPtr]($element.Current.NativeWindowHandle)
    $status = [TestWizardControls]::SendMessageTimeout(
        $handle, 0x000c, [IntPtr]::Zero, $Value, 2, 2000, [ref]$result)
    if ($status -eq [IntPtr]::Zero) { throw "Falha ao preencher: $Name" }
}

function Invoke-Button($Element) {
    $handle = [IntPtr]($Element.Current.NativeWindowHandle)
    $owner = [TestWizardControls]::GetParent($handle)
    $id = [IntPtr]([TestWizardControls]::GetDlgCtrlID($handle) -band 0xffff)
    if (-not [TestWizardControls]::PostMessage($owner, 0x0111, $id, $handle)) {
        throw 'Falha ao acionar um botão do assistente.'
    }
}

function Screenshot($Window, [string]$Name) {
    $rectangle = $Window.Current.BoundingRectangle
    if ($rectangle.Width -le 0 -or $rectangle.Height -le 0) { throw 'Janela do assistente sem área visível.' }
    $image = New-Object Drawing.Bitmap([int]$rectangle.Width, [int]$rectangle.Height)
    try {
        $draw = [Drawing.Graphics]::FromImage($image)
        try {
            $draw.CopyFromScreen([int]$rectangle.X, [int]$rectangle.Y, 0, 0, $image.Size)
            $image.Save((Join-Path $OutputDirectory $Name), [Drawing.Imaging.ImageFormat]::Png)
        } finally { $draw.Dispose() }
    } finally { $image.Dispose() }
}

$OutputDirectory = (New-Item -Path $OutputDirectory -ItemType Directory -Force).FullName
$setup = Join-Path $PSScriptRoot 'setup-windows.ps1'
$child = Start-Process powershell.exe -ArgumentList (
    '-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "'+$setup+'" -Executable "'+$Executable+'"'
) -PassThru
try {
    $desktop = [Windows.Automation.AutomationElement]::RootElement
    $wizard = Find-Control $desktop 'Configuração inicial do Escritura Sync'
    if ($wizard.Current.ProcessId -ne $child.Id) { throw 'Identidade da janela do assistente divergente.' }
    $null = Find-Control $wizard 'Configurar depois'
    $null = Find-Control $wizard 'Instalar e iniciar o serviço Windows após vincular'
    Screenshot $wizard 'assistente-primeiro-acesso.png'
    Set-Field $wizard 'URL HTTPS do Escritura' $env:SYNC_VISUAL_URL
    Set-Field $wizard 'CNPJ do estabelecimento' $env:SYNC_VISUAL_CNPJ
    Set-Field $wizard 'Token do sincronizador emitido pelo Escritura' $env:SYNC_VISUAL_TOKEN
    Set-Field $wizard 'Pastas monitoradas, uma por linha (opcional)' $env:SYNC_VISUAL_FOLDER
    Invoke-Button (Find-Control $wizard 'Verificar e salvar')
    try { $confirmation = Find-Control $desktop 'Conferir vínculo' }
    catch {
        Screenshot $wizard 'assistente-falha.png'
        throw
    }
    if ($confirmation.Current.ProcessId -ne $child.Id) { throw 'Identidade da janela de confirmação divergente.' }
    Screenshot $confirmation 'assistente-confirmacao.png'
    # WinForms names the standard positive button according to Windows display language.
    $yes = $confirmation.FindFirst([Windows.Automation.TreeScope]::Descendants,
        (New-Object Windows.Automation.PropertyCondition(
            [Windows.Automation.AutomationElement]::AutomationIdProperty, '6')))
    if ($null -eq $yes) { $yes = Find-Control $confirmation 'Yes' }
    Invoke-Button $yes
    if (-not $child.WaitForExit(20000) -or $child.ExitCode -ne 0) { throw 'O assistente não finalizou o vínculo.' }
} finally {
    if (-not $child.HasExited) { $child.Kill() }
    $child.Dispose()
}
