#requires -Version 7
param([Parameter(Mandatory)][string]$GuestUUID)
$ErrorActionPreference = 'Stop'
& "$PSScriptRoot/check-identity.ps1" -GuestUUID $GuestUUID
if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT -or (docker context show) -ne 'desktop-linux' -or
    (docker context inspect desktop-linux --format '{{.Endpoints.docker.Host}}') -ne 'npipe:////./pipe/dockerDesktopLinuxEngine') {
    throw 'Dedicated local Docker Desktop engine required'
}
if ((docker info --format '{{.OSType}}') -ne 'linux' -or (docker ps -q) -or $LASTEXITCODE -or (Get-Process workbench -ErrorAction SilentlyContinue)) {
    throw 'Need idle local Linux engine and closed Workbench'
}
