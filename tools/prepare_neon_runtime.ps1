# Local-only onboarding. Never connects to Neon or changes database privileges/data.
[CmdletBinding()]
param([switch]$Prepare)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$plainPointer = [IntPtr]::Zero
$passwordBytes = $null
$passwordText = $null
try {
    $base = Join-Path $env:APPDATA 'postgresql'
    $profileDirectory = Join-Path $base 'retail-api-runtime'
    $profilePath = Join-Path $profileDirectory 'runtime.json'
    $caPath = Join-Path $base 'neon-isrg-root-x1.pem'
    $projectRoot = Split-Path -Parent $PSScriptRoot
    $runtimeSource = [System.IO.File]::ReadAllText((Join-Path $projectRoot 'backend/neon_runtime.py'))
    $endpointPin = [regex]::Match($runtimeSource, "ENDPOINT_SHA256 = '([0-9a-f]{64})'").Groups[1].Value
    $caPin = [regex]::Match($runtimeSource, "CA_SHA256 = '([0-9a-f]{64})'").Groups[1].Value
    if ($endpointPin.Length -ne 64 -or $caPin.Length -ne 64) { throw 'PIN_CONFIGURATION_INVALID' }
    Write-Output ('NEON_RUNTIME_EXISTS=' + (Test-Path -LiteralPath $profilePath -PathType Leaf))
    Write-Output ('NEON_CA_EXISTS=' + (Test-Path -LiteralPath $caPath -PathType Leaf))
    if (-not $Prepare) { exit 0 }
    if (-not (Test-Path -LiteralPath $caPath -PathType Leaf)) { throw 'APPROVED_CA_REQUIRED' }
    # Reject redirected filesystem paths before writing any protected material.
    foreach ($candidate in @($env:APPDATA, $base, $caPath)) {
        if ((Get-Item -LiteralPath $candidate -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'REPARSE_PATH_REJECTED'
        }
    }
    if ((Get-FileHash -LiteralPath $caPath -Algorithm SHA256).Hash.ToLowerInvariant() -ne $caPin) {
        throw 'CA_PIN_MISMATCH'
    }
    # Refuse overwrites, including existing partially prepared directories.
    if (Test-Path -LiteralPath $profileDirectory) { throw 'PROFILE_DIRECTORY_ALREADY_EXISTS_NO_CHANGES' }
    $neonHost = (Read-Host 'Existing approved DIRECT Neon hostname (no URI, no -pooler)').Trim()
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hostHash = ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($neonHost)))).Replace('-', '').ToLowerInvariant()
    } finally { $sha.Dispose() }
    if ($hostHash -ne $endpointPin) { throw 'ENDPOINT_PIN_MISMATCH_NO_CHANGES' }
    $securePassword = Read-Host 'Existing retail_api_readonly database password (hidden)' -AsSecureString
    if ($securePassword.Length -eq 0) { throw 'PASSWORD_REQUIRED' }
    Add-Type -AssemblyName System.Security
    $plainPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
    $passwordText = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($plainPointer)
    $passwordBytes = [Text.Encoding]::UTF8.GetBytes($passwordText)
    $cipher = [Security.Cryptography.ProtectedData]::Protect(
        $passwordBytes, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser)
    $payload = [ordered]@{
        format = 'retail-runtime-dpapi-v1'
        password_protection = 'Windows DPAPI CurrentUser'
        environment = [ordered]@{
            DB_ENV = 'neon_development'; APP_ENV = 'development'
            NEON_PGHOST = $neonHost; NEON_PGPORT = '5432'; NEON_PGDATABASE = 'neondb'
            NEON_API_PGUSER = 'retail_api_readonly'; NEON_PGSSLMODE = 'verify-full'
            NEON_PGSSLROOTCERT = $caPath
        }
        NEON_API_PGPASSWORD_DPAPI = [Convert]::ToBase64String($cipher)
    }
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $systemSid = New-Object Security.Principal.SecurityIdentifier('S-1-5-18')
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $acl.SetOwner($sid)
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($identity in @($sid, $systemSid)) {
        $rule = New-Object Security.AccessControl.FileSystemAccessRule(
            $identity, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $acl.AddAccessRule($rule)
    }
    # Apply the restricted ACL at creation, before writing the encrypted profile.
    [void][IO.Directory]::CreateDirectory($profileDirectory, $acl)
    $profileJson = $payload | ConvertTo-Json -Depth 4
    $profileBytes = (New-Object Text.UTF8Encoding($false)).GetBytes($profileJson)
    $stream = [IO.File]::Open($profilePath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try { $stream.Write($profileBytes, 0, $profileBytes.Length) } finally { $stream.Dispose() }
    Write-Output 'NEON_RUNTIME_PREPARED: encrypted for this Windows user; no database connection attempted.'
} catch {
    # Never print raw exceptions, entered values, profile contents or credentials.
    $safeReasons = @('PIN_CONFIGURATION_INVALID', 'APPROVED_CA_REQUIRED', 'REPARSE_PATH_REJECTED',
        'CA_PIN_MISMATCH', 'PROFILE_DIRECTORY_ALREADY_EXISTS_NO_CHANGES',
        'ENDPOINT_PIN_MISMATCH_NO_CHANGES', 'PASSWORD_REQUIRED')
    if ($safeReasons -contains $_.Exception.Message) { Write-Output $_.Exception.Message }
    else { Write-Output 'NEON_RUNTIME_PREPARATION_FAILED: check local filesystem permissions; no secrets printed.' }
    exit 1
} finally {
    if ($passwordBytes) { [Array]::Clear($passwordBytes, 0, $passwordBytes.Length) }
    if ($plainPointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($plainPointer) }
    $passwordText = $null
    if ($securePassword) { $securePassword.Dispose() }
}
