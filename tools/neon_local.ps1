# Run in the intended operator's existing, non-elevated Windows terminal.
# The compatibility launcher is pinned to retail-development, never production.
[CmdletBinding()]
param([ValidateSet('Start','Verify')][string]$Mode = 'Verify')

$ErrorActionPreference = 'Stop'
try {
    $listeners = @([System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
        Where-Object { $_.Port -eq 8000 })
} catch {
    Write-Output 'NEON_DEVELOPMENT_LISTENER_INSPECTION_FAILED'
    exit 1
}

if ($Mode -eq 'Start') {
    if ($listeners.Count -ne 0) {
        Write-Output 'NEON_DEVELOPMENT_PORT_OCCUPIED: No process started or stopped. Verify the existing service.'
        exit 1
    }
    $project = Split-Path -Parent $PSScriptRoot
    $python = Join-Path $project '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        Write-Output 'NEON_DEVELOPMENT_PYTHON_MISSING'
        exit 1
    }
    Write-Output 'Starting only the branch-pinned retail-development backend. Keep this terminal open; Ctrl+C stops it.'
    Push-Location -LiteralPath $project
    try {
        # Foreground only: preserve the reviewed launcher's checks and shutdown.
        & $python -B -m backend.neon_development_local
        $result = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    Write-Output "NEON_DEVELOPMENT_PROCESS_EXITED: exit_code=$result; no automatic restart."
    exit $result
}

if ($listeners.Count -ne 1 -or $listeners[0].Address.ToString() -ne '127.0.0.1') {
    Write-Output 'NEON_DEVELOPMENT_EXPECTED_LISTENER_NOT_FOUND: No HTTP request sent.'
    exit 1
}
if (-not (Get-Command curl.exe -CommandType Application -ErrorAction SilentlyContinue)) {
    Write-Output 'NEON_DEVELOPMENT_CURL_MISSING'
    exit 1
}
# No cookies, credentials, redirects, response body, proxy, or retries.
$status = & curl.exe --noproxy '*' --silent --output NUL --write-out '%{http_code}' `
    --connect-timeout 3 --max-time 10 'http://127.0.0.1:8000/api/products'
$result = $LASTEXITCODE
if ($result -ne 0) {
    Write-Output "NEON_DEVELOPMENT_HTTP_FAILED: curl_exit_code=$result"
    exit 1
}
if ($status -eq '401') {
    Write-Output 'NEON_DEVELOPMENT_HTTP_401: Local HTTP reachable; authentication required.'
    exit 0
}
Write-Output 'NEON_DEVELOPMENT_UNEXPECTED_HTTP_STATUS: Expected unauthenticated 401; review locally.'
exit 1
