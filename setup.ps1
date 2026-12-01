$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path .env)) {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $secret = [System.BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    Set-Content -Path .env -Value "REDLINE_SECRET=$secret" -Encoding ASCII
}
docker compose up --build -d
if ($LASTEXITCODE -ne 0) { throw 'Docker startup failed. Check Docker Desktop and the error above.' }
Write-Host 'Redline: http://localhost:8080'
