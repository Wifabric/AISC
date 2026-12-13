# Recreate preview.4 leftovers without relying on the previous release number.
param([Parameter(Mandatory)][ValidateSet('main','platform','both')][string]$Case,
      [Parameter(Mandatory)][string]$Downloads)
$ErrorActionPreference = 'Stop'
$history = Get-Content -LiteralPath "$PSScriptRoot/../../../packaging/windows/downloads-history.txt"
$packages = @{
    main = 'codex-0.177.3.tgz'
    platform = 'codex-linux-x64-0.177.3-linux-x64.tgz'
}
foreach ($kind in $packages.Keys) {
    $name = $packages[$kind]
    $destination = Join-Path $Downloads $name
    if (Test-Path -LiteralPath $destination) { throw "Expected clean baseline for $name" }
    if ($Case -notin @($kind, 'both')) { continue }
    $entry = @($history | Where-Object { ($_ -split '\s+')[1] -eq $name })
    if ($entry.Count -ne 1) { throw "Missing trusted digest for $name" }
    $digest = ($entry[0] -split '\s+')[0]
    $algorithm = if ($digest.Length -eq 128) { 'SHA512' } else { 'SHA256' }
    $tarball = $name.Replace('codex-linux-x64-', 'codex-')
    Invoke-WebRequest -Uri "https://registry.npmjs.org/@openai/codex/-/$tarball" -OutFile $destination
    if ((Get-FileHash -LiteralPath $destination -Algorithm $algorithm).Hash -ine $digest) {
        throw "Residue digest mismatch: $name"
    }
    $destination
}
