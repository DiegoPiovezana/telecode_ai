param([switch]$CheckOnly, [string]$Project, [switch]$AllowInput)
$ErrorActionPreference = 'Stop'
$projectDir = $PSScriptRoot
$runPath = Join-Path $projectDir 'run.py'
try {
    $existing = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | Where-Object {
        $_.CommandLine -and ($_.CommandLine.IndexOf($runPath, [StringComparison]::OrdinalIgnoreCase) -ge 0)
    } | Select-Object -First 1
    if ($existing) {
        if ($CheckOnly) { Write-Output 'already_running'; exit 0 }
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show('O bot já está em execução. Envie /id ao seu bot em conversa privada.', 'Telegram Codex Bridge') | Out-Null
        exit 0
    }
    if ($CheckOnly) { Write-Output 'not_running'; exit 0 }
    $python = Join-Path $projectDir '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command python -ErrorAction Stop).Source }
    $botArgs = @('-u', ('"' + $runPath + '"'), '--desktop')
    if ($Project) {
        $projectPath = (Resolve-Path -LiteralPath $Project -ErrorAction Stop).Path
        $botArgs += @('--project', ('"' + $projectPath + '"'))
    }
    if ($AllowInput) {
        if (-not $Project) { throw 'Informe a pasta autorizada com -Project.' }
        $botArgs += '--allow-input'
    }
    $dataDir = Join-Path $projectDir 'data'
    New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
    $proc = Start-Process -FilePath $python -ArgumentList $botArgs -WorkingDirectory $projectDir -WindowStyle Hidden -RedirectStandardOutput (Join-Path $dataDir 'bot.stdout.log') -RedirectStandardError (Join-Path $dataDir 'bot.stderr.log') -PassThru
    Start-Sleep -Seconds 3
    $proc.Refresh()
    Add-Type -AssemblyName System.Windows.Forms
    if ($proc.HasExited) {
        $existing = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | Where-Object {
            $_.CommandLine -and $_.CommandLine.IndexOf($runPath, [StringComparison]::OrdinalIgnoreCase) -ge 0
        } | Select-Object -First 1
        if ($existing) {
            [System.Windows.Forms.MessageBox]::Show('O bot já está em execução. Envie /id ao seu bot em conversa privada.', 'Telegram Codex Bridge') | Out-Null
            exit 0
        }
        [System.Windows.Forms.MessageBox]::Show('O bot não iniciou. Confira data\bot.stderr.log no projeto.', 'Telegram Codex Bridge') | Out-Null
        exit 1
    }
    [System.Windows.Forms.MessageBox]::Show('O bot foi iniciado em segundo plano. Envie /id ao seu bot em conversa privada.', 'Telegram Codex Bridge') | Out-Null
} catch {
    if ($CheckOnly) { throw }
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show('Não foi possível iniciar o bot: ' + $_.Exception.Message, 'Telegram Codex Bridge') | Out-Null
    exit 1
}
