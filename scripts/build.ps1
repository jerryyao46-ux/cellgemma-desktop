param(
    [switch]$SyncApp,
    [switch]$RuntimeOnly,
    [switch]$Plan,
    [switch]$Smoke,
    [switch]$Gui
)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Build interpreter missing: .venv\Scripts\python.exe' }
$arguments = @((Join-Path $PSScriptRoot 'build_portable.py'))
if ($SyncApp) { $arguments += '--sync-app' }
if ($RuntimeOnly) { $arguments += '--runtime-only' }
if ($Plan) { $arguments += '--plan' }
& $python @arguments
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if ($Smoke -or $Gui) {
    $testArguments = @((Join-Path $PSScriptRoot 'build_smoke.py'))
    if ($Gui) { $testArguments += '--gui' }
    & $python @testArguments
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
