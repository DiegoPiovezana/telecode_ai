param([Parameter(Mandatory)][string]$Release, [Parameter(Mandatory)][string]$Workspace)
$ErrorActionPreference = 'Stop'
$folder = Join-Path $Workspace 'install-check'
$path = Join-Path $Release 'TelecodeAI-Setup.exe'
$hash = (Get-Content -Raw -LiteralPath (Join-Path $Release 'TelecodeAI-Update.json') | ConvertFrom-Json).Digest
if ((Get-FileHash -LiteralPath $path).Hash -ne $hash) { throw 'Package hash mismatch.' }
New-Item -ItemType Directory -Path $folder | Out-Null
$dest = Join-Path $folder ('Programa de teste ' + [char]227)
$log = Join-Path $folder 'setup.log'
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'Telecode AI.lnk'
$original = if (Test-Path -LiteralPath $link) { (Get-FileHash -LiteralPath $link).Hash }
$options = @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/NOCLOSEAPPLICATIONS','/CHECKBUILD=1',
    ('/DIR="' + $dest + '"'), ('/LOG="' + $log + '"'))
$child = Start-Process -FilePath $path -ArgumentList $options -WindowStyle Hidden -PassThru -Wait
if ($child.ExitCode -ne 0) { throw ('Setup exit code ' + $child.ExitCode) }
# Simular a reaplicação silenciosa no mesmo destino, sem abrir o aplicativo.
$updateLog = Join-Path $folder 'update.log'
$update = @($options | Where-Object { $_ -notlike '/LOG=*' }) + @('/AUTOUPDATE=1',('/LOG="' + $updateLog + '"'))
$child = Start-Process -FilePath $path -ArgumentList $update -WindowStyle Hidden -PassThru -Wait
if ($child.ExitCode -ne 0 -or (Select-String -LiteralPath $updateLog -Quiet -Pattern '\.lnk$')) {
    throw 'Update failed or modified shortcuts.'
}
$after = if (Test-Path -LiteralPath $link) { (Get-FileHash -LiteralPath $link).Hash }
if ($original -ne $after -or (Select-String -LiteralPath $log -Quiet -Pattern '\.lnk$')) { throw 'Shortcut modified.' }
if (!(Test-Path -LiteralPath "$dest\TelecodeAI.exe") -or (Test-Path -LiteralPath "$dest\unins000.exe")) {
    throw 'Unexpected application layout.'
}
$artifacts = @(Get-ChildItem -LiteralPath $dest -File -Recurse)
$invalid = @($artifacts | Where-Object {
    $_.Name -match '^(\.env|access_key\.json|hooks.json|auth.json|profile.bin|release.key|Publisher.exe|Tests.exe)$|\.(log|sqlite|db)$'
})
if ($invalid.Count) { throw 'Private file in package.' }
$old = $env:LOCALAPPDATA
$oldMode = $env:TELECODEAI_INSTALLED
try {
    $env:TELECODEAI_INSTALLED = '1'
    $env:LOCALAPPDATA = Join-Path $folder 'Test profile'
    $result = '{"action":"smoke"}' | & "$dest\runtime\python.exe" -I -B -X utf8 "$dest\bridge.py"
    if ($LASTEXITCODE -ne 0 -or $result -ne 'TC|SMOKE') { throw 'Installed bot failed.' }
} finally {
    $env:LOCALAPPDATA = $old
    $env:TELECODEAI_INSTALLED = $oldMode
}
Write-Output "OK isolated installer and silent reinstall, no shortcut changes, $($artifacts.Count) files"
