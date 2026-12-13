param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$projectDir = $PSScriptRoot
$runPath = Join-Path $projectDir 'run.py'
try {
    $existing = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | Where-Object {
        $_.CommandLine -and ($_.CommandLine -like "*$runPath*" -or $_.CommandLine -match '(?i)(?:^|\s)(?:-u\s+)?["'']?run\.py["'']?(?:\s|$)')
    } | Select-Object -First 1
    if ($existing) {
        if ($CheckOnly) { Write-Output 'already_running'; exit 0 }
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show('O bot já está em execução. Abra @gpteco_kewin_bot no Telegram.', 'Telegram Codex Bridge') | Out-Null
        exit 0
    }
    if ($CheckOnly) { Write-Output 'not_running'; exit 0 }
    $python = (Get-Command python -ErrorAction Stop).Source
    $dataDir = Join-Path $projectDir 'data'
    New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
    $proc = Start-Process -FilePath $python -ArgumentList @('-u', ('"' + $runPath + '"')) -WorkingDirectory $projectDir -WindowStyle Hidden -RedirectStandardOutput (Join-Path $dataDir 'bot.stdout.log') -RedirectStandardError (Join-Path $dataDir 'bot.stderr.log') -PassThru
    Start-Sleep -Seconds 3
    $proc.Refresh()
    Add-Type -AssemblyName System.Windows.Forms
    if ($proc.HasExited) {
        $existing = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | Where-Object {
            $_.CommandLine -and $_.CommandLine.IndexOf($runPath, [StringComparison]::OrdinalIgnoreCase) -ge 0
        } | Select-Object -First 1
        if ($existing) {
            [System.Windows.Forms.MessageBox]::Show('O bot já está em execução. Abra @gpteco_kewin_bot no Telegram.', 'Telegram Codex Bridge') | Out-Null
            exit 0
        }
        [System.Windows.Forms.MessageBox]::Show('O bot não iniciou. Confira data\bot.stderr.log no projeto.', 'Telegram Codex Bridge') | Out-Null
        exit 1
    }
    [System.Windows.Forms.MessageBox]::Show('O bot foi iniciado em segundo plano. Abra @gpteco_kewin_bot no Telegram.', 'Telegram Codex Bridge') | Out-Null
} catch {
    if ($CheckOnly) { throw }
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show('Não foi possível iniciar o bot: ' + $_.Exception.Message, 'Telegram Codex Bridge') | Out-Null
    exit 1
}
