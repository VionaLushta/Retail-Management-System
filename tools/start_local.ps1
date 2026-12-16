[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$frontend = Join-Path $project 'frontend'
$chrome = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe"
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe"
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (!$chrome) { throw 'Google Chrome was not found.' }
$curl = (Get-Command curl.exe -CommandType Application).Source
$null = Get-Command npm.cmd -CommandType Application
$store = 'http://127.0.0.1:5173/'

function Open-RetailStore {
    Start-Process -FilePath $chrome -ArgumentList '--guest', '--new-window', $store
    Write-Host "Opened $store in Chrome Guest."
}

$listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
$occupied = @($listeners | Where-Object { $_.Port -in 8000, 5173 } | Select-Object -ExpandProperty Port -Unique)
if ($occupied.Count -eq 2) {
    $page = Invoke-WebRequest -UseBasicParsing -Uri $store -TimeoutSec 5
    $api = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/openapi.json' -TimeoutSec 5
    $status = & $curl --noproxy '*' --silent --output NUL --write-out '%{http_code}' --max-time 5 "${store}api/products"
    if ($page.Content -match '<title>Retail Studio</title>' -and
        $api.info.title -eq 'Retail Management System' -and $status -eq '401') {
        Open-RetailStore
        return
    }
}
if ($occupied.Count) { throw "Local ports already in use: $($occupied -join ', ')." }

$logs = Join-Path ([IO.Path]::GetTempPath()) ('retail-local-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $logs
Write-Host "Startup logs: $logs"

function Wait-ForLocalService($process, $name, $url, $expected, $stderr) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 60) {
        $process.Refresh()
        if ($process.HasExited) {
            Get-Content -LiteralPath $stderr | Out-Host
            throw "$name exited with code $($process.ExitCode). See $logs."
        }
        $status = & $curl --noproxy '*' --silent --output NUL --write-out '%{http_code}' `
            --connect-timeout 1 --max-time 2 $url
        if ($LASTEXITCODE -eq 0 -and $status -eq $expected) { return }
        Start-Sleep -Milliseconds 500
    }
    Get-Content -LiteralPath $stderr -Tail 20 | Out-Host
    throw "$name did not become ready within 60 seconds. See $logs."
}

$backendErrors = Join-Path $logs 'backend.stderr.log'
$launcher = Join-Path $PSScriptRoot 'neon_local.ps1'
$backend = Start-Process -FilePath (Get-Process -Id $PID).Path `
    -ArgumentList "-NoProfile -File `"$launcher`" -Mode Start" -WorkingDirectory $project `
    -WindowStyle Hidden -PassThru -RedirectStandardError $backendErrors `
    -RedirectStandardOutput (Join-Path $logs 'backend.stdout.log')
Wait-ForLocalService $backend 'Backend' 'http://127.0.0.1:8000/api/products' '401' $backendErrors
Write-Host 'Backend ready.'

$frontendErrors = Join-Path $logs 'frontend.stderr.log'
$vite = Start-Process -FilePath $env:ComSpec -ArgumentList '/d /c npm.cmd run dev -- --configLoader runner' `
    -WorkingDirectory $frontend -WindowStyle Hidden -PassThru -RedirectStandardError $frontendErrors `
    -RedirectStandardOutput (Join-Path $logs 'frontend.stdout.log')
Wait-ForLocalService $vite 'Frontend' $store '200' $frontendErrors
Wait-ForLocalService $vite 'Frontend API proxy' 'http://127.0.0.1:5173/api/products' '401' $frontendErrors
Open-RetailStore
