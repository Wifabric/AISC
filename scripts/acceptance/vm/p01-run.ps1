#requires -Version 7
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$request = Get-Content -LiteralPath .\request.json -Raw | ConvertFrom-Json
$scenario = if ($request.PSObject.Properties['scenario']) { $request.scenario } else { 'P01' }
function Assert-GuestConsole {
    if ($scenario -isnot [string] -or $scenario -cnotin 'P01','P02' -or
        $request.run -isnot [string] -or $request.run -ne ([guid]$request.run).ToString('D') -or
        $PSScriptRoot -ne "C:\AISC-QA\$($scenario.ToLowerInvariant())-$($request.run)") {
        throw 'Wrong scenario path'
    }
    $sid = (Get-Process -Id $PID).SessionId
    $sessions = @(quser.exe)
    $account = [regex]::Escape($env:USERNAME)
    if ($LASTEXITCODE -or $sid -le 0 -or $sessions.Count -ne 2 -or
        $sessions[1] -notmatch "^\s*>?\s*$account\s+console\s+$sid\s" -or
        $sid -ne (Get-Process explorer).SessionId -or (Get-Process rdpclip -ErrorAction SilentlyContinue) -or
        (Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=4') -or (Get-Service vmicrdv).Status -ne 'Stopped' -or
        (Get-CimInstance Win32_ComputerSystemProduct).UUID -ne $request.bios) { throw 'Console mismatch' }
    if ($scenario -eq 'P02') { return $sid }
    if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT -or (docker context show) -ne 'desktop-linux' -or
        (docker context inspect desktop-linux --format '{{.Endpoints.docker.Host}}') -ne 'npipe:////./pipe/dockerDesktopLinuxEngine' -or
        (docker info --format '{{.OSType}}') -ne 'linux' -or $LASTEXITCODE) { throw 'Wrong local engine' }
    $containers = @(docker ps -aq --no-trunc | Sort-Object)
    if ($LASTEXITCODE) { throw 'Docker list failed' }
    return ($containers -join ',')
}
$phase = 'console'
try {
    $before = Assert-GuestConsole
    $phase = 'probe'
    if ($scenario -eq 'P02') {
        python -I -B -X utf8 .\p02.py
    } else {
        python -I -B -X utf8 .\p01.py
    }
    $rc = $LASTEXITCODE
    $phase = 'postcheck'
    if ((Assert-GuestConsole) -cne $before -or
        (Get-FileHash -LiteralPath "C:\AISC-QA\$($request.fresh)\scenario\first.json").Hash -ne $request.first) {
        throw 'Session, container set or Fresh changed'
    }
    if ($rc -or !(Test-Path -LiteralPath .\result.json)) { exit 1 }
    exit 0
} catch {
    @{request=$request; status='FAIL'; stage=$phase} | ConvertTo-Json -Depth 4 |
        Set-Content -LiteralPath .\result.json -Encoding utf8NoBOM
    exit 1
}
