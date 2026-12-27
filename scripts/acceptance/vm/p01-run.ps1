#requires -Version 7
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$request = Get-Content -LiteralPath .\request.json -Raw | ConvertFrom-Json
function Assert-P01Console {
    $sid = (Get-Process -Id $PID).SessionId
    $sessions = @(quser.exe)
    $account = [regex]::Escape($env:USERNAME)
    if ($LASTEXITCODE -or $sid -le 0 -or $sessions.Count -ne 2 -or
        $sessions[1] -notmatch "^\s*>?\s*$account\s+console\s+$sid\s" -or
        $sid -ne (Get-Process explorer).SessionId -or (Get-Process rdpclip -ErrorAction SilentlyContinue) -or
        (Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=4') -or (Get-Service vmicrdv).Status -ne 'Stopped' -or
        (Get-CimInstance Win32_ComputerSystemProduct).UUID -ne $request.bios -or
        $PSScriptRoot -ne "C:\AISC-QA\p01-$($request.run)") { throw 'Console mismatch' }
    if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT -or (docker context show) -ne 'desktop-linux' -or
        (docker context inspect desktop-linux --format '{{.Endpoints.docker.Host}}') -ne 'npipe:////./pipe/dockerDesktopLinuxEngine' -or
        (docker info --format '{{.OSType}}') -ne 'linux' -or $LASTEXITCODE) { throw 'Wrong local engine' }
    $containers = @(docker ps -aq --no-trunc | Sort-Object)
    if ($LASTEXITCODE) { throw 'Docker list failed' }
    return ($containers -join ',')
}
$phase = 'console'
try {
    $before = Assert-P01Console
    $phase = 'probe'
    python -I -B -X utf8 .\p01.py
    $rc = $LASTEXITCODE
    $phase = 'postcheck'
    if ((Assert-P01Console) -cne $before -or
        (Get-FileHash -LiteralPath "C:\AISC-QA\$($request.fresh)\scenario\first.json").Hash -ne $request.first) {
        throw 'Container set or Fresh changed'
    }
    if ($rc -or !(Test-Path -LiteralPath .\result.json)) { exit 1 }
    exit 0
} catch {
    @{request=$request; status='FAIL'; stage=$phase} | ConvertTo-Json -Depth 4 |
        Set-Content -LiteralPath .\result.json -Encoding utf8NoBOM
    exit 1
}
