# Change only the encrypted local runtime password. No DB connection or .env writes.
[CmdletBinding()]
param([switch]$Check)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$plainPointer = [IntPtr]::Zero
$passwordBytes = $null
$securePassword = $null
$temporaryPath = $null
$stage = 'existing_profile'
try {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    $python = Join-Path $projectRoot '.venv/Scripts/python.exe'
    $profilePath = Join-Path $env:APPDATA 'postgresql/retail-api-runtime/runtime.json'
    if (-not (Test-Path -LiteralPath $profilePath -PathType Leaf)) { throw 'NEON_PROFILE_MISSING' }
    $originalHash = (Get-FileHash -LiteralPath $profilePath -Algorithm SHA256).Hash
    Push-Location -LiteralPath $projectRoot
    try {
        # Existing checks verify operator ACLs, DPAPI user, target and CA pins.
        & $python -B -c 'from backend.neon_runtime import load_runtime_config, clear_credentials; load_runtime_config(); clear_credentials()'
        if ($LASTEXITCODE -ne 0) { throw 'NEON_EXISTING_PROFILE_VALIDATION_FAILED' }
    } finally { Pop-Location }
    if ($Check) {
        Write-Output 'NEON_PROFILE_VALID: no password prompt, changes or database connection.'
        exit 0
    }
    $stage = 'profile_read'
    $profile = [IO.File]::ReadAllText($profilePath) | ConvertFrom-Json
    $profileAcl = Get-Acl -LiteralPath $profilePath
    $securePassword = Read-Host 'Password-i aktual Neon per retail_api_readonly (i fshehur)' -AsSecureString
    if ($securePassword.Length -eq 0 -or $securePassword.Length -gt 4096) { throw 'NEON_PASSWORD_INVALID' }
    $stage = 'dpapi_encrypt'
    Add-Type -AssemblyName System.Security
    $plainPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
    $passwordText = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($plainPointer)
    if ($passwordText.Contains([string][char]0)) { throw 'NEON_PASSWORD_INVALID' }
    $passwordBytes = [Text.Encoding]::UTF8.GetBytes($passwordText)
    $cipher = [Security.Cryptography.ProtectedData]::Protect(
        $passwordBytes, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser)
    $profile.NEON_API_PGPASSWORD_DPAPI = [Convert]::ToBase64String($cipher)
    $temporaryPath = Join-Path (Split-Path -Parent $profilePath) ([Guid]::NewGuid().ToString() + '.tmp')
    # The already-validated directory allows only this operator and SYSTEM.
    $stage = 'protected_temp_write'
    $stream = [IO.File]::Open($temporaryPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try {
        $bytes = (New-Object Text.UTF8Encoding($false)).GetBytes(($profile | ConvertTo-Json -Depth 5))
        $stream.Write($bytes, 0, $bytes.Length)
    } finally { $stream.Dispose() }
    $stage = 'preserve_acl'
    Set-Acl -LiteralPath $temporaryPath -AclObject $profileAcl
    if ((Get-FileHash -LiteralPath $profilePath -Algorithm SHA256).Hash -ne $originalHash) {
        throw 'NEON_PROFILE_CHANGED_NO_OVERWRITE'
    }
    $stage = 'atomic_replace'
    # Windows PowerShell otherwise converts $null to an empty backup filename.
    [IO.File]::Replace($temporaryPath, $profilePath, [NullString]::Value)
    $temporaryPath = $null
    Write-Output 'NEON_PASSWORD_UPDATED: vetem password-i lokal u perditesua; SMTP dhe databaza nuk u ndryshuan.'
} catch {
    $safe = @('NEON_PROFILE_MISSING','NEON_EXISTING_PROFILE_VALIDATION_FAILED',
        'NEON_PASSWORD_INVALID','NEON_PROFILE_CHANGED_NO_OVERWRITE')
    if ($safe -contains $_.Exception.Message) { Write-Output $_.Exception.Message }
    else { Write-Output ('NEON_PASSWORD_UPDATE_FAILED stage=' + $stage + ' error_type=' + $_.Exception.GetType().Name) }
    exit 1
} finally {
    if ($passwordBytes) { [Array]::Clear($passwordBytes, 0, $passwordBytes.Length) }
    if ($plainPointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($plainPointer) }
    $passwordText = $null
    if ($securePassword) { $securePassword.Dispose() }
    if ($temporaryPath -and (Test-Path -LiteralPath $temporaryPath)) {
        Remove-Item -LiteralPath $temporaryPath -ErrorAction SilentlyContinue
    }
}
