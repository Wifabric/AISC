# Sent as a standalone script over PowerShell Direct (Windows PowerShell 5.1).
param(
    [Parameter(Mandatory)][guid]$GuestUUID,
    [Parameter(Mandatory)][guid]$RunId,
    [Parameter(Mandatory)][string]$ZipHash,
    [Parameter(Mandatory)][ValidateSet('Prepare','Run','Cleanup')][string]$Operation,
    [ValidateSet('P01','P02')][string]$Scenario='P01'
)
$ErrorActionPreference = 'Stop'
$root = 'C:\AISC-QA'
$Scenario = $Scenario.ToUpperInvariant()
$directory = "$root\$($Scenario.ToLowerInvariant())-$($RunId.ToString('D'))"
$task = @{TaskPath='\'; TaskName="AISC-$Scenario-$RunId"}
$account = "$env:USERDOMAIN\$env:USERNAME"
$executable = 'C:\Program Files\PowerShell\7\pwsh.exe'
$arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -File ""$directory\run.ps1"""
$description = "AISC $Scenario $GuestUUID $RunId $ZipHash"

function Assert-GuestPath($Path, $IsDirectory) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -ne $IsDirectory -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unsafe path'
    }
}

function Assert-GuestIdentity {
    $machine = Get-CimInstance Win32_ComputerSystem
    if ($machine.Manufacturer -ne 'Microsoft Corporation' -or $machine.Model -ne 'Virtual Machine' -or
        $GuestUUID -in ([guid]::Empty, [guid]'ffffffff-ffff-ffff-ffff-ffffffffffff') -or
        (Get-CimInstance Win32_ComputerSystemProduct).UUID -ne $GuestUUID.ToString('D') -or
        !$env:USERNAME -or !$env:USERDOMAIN -or $env:USERDOMAIN -ne $env:COMPUTERNAME) {
        throw 'Guest mismatch'
    }
}

function Assert-GuestConsole {
    if ((Get-Service vmicrdv).Status -ne 'Stopped' -or
        (Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=4')) {
        throw 'Guest isolation failed'
    }
    $processes = @(Get-CimInstance Win32_Process -Filter "Name='explorer.exe' OR Name='rdpclip.exe'")
    $sessions = @(quser.exe)
    $user = [regex]::Escape($env:USERNAME)
    if ($LASTEXITCODE -ne 0 -or $sessions.Count -ne 2 -or
        $sessions[1] -notmatch "^\s*>?\s*$user\s+console\s+([1-9]\d*)\s+" -or
        $processes.Count -ne 1 -or $processes[0].Name -ne 'explorer.exe' -or
        $processes[0].SessionId -ne [int]$Matches[1]) {
        throw 'Console mismatch'
    }
}

function Test-Principal([string]$UserId) {
    if ($UserId -in $account,$env:USERNAME) { return $true }
    if ($UserId -notmatch '\AS-1-5-21-\d+-\d+-\d+-\d+\z') { return $false }
    $local = Get-CimInstance Win32_UserAccount -Filter "SID='$UserId'"
    return ($local.LocalAccount -and $local.Domain -eq $env:USERDOMAIN -and $local.Name -eq $env:USERNAME)
}

function Get-RunTask {
    # An absent exact name raises a CIM error. Enumerate to distinguish absence from query failure.
    $found = @(Get-ScheduledTask | Where-Object {
        $_.TaskPath -eq $task.TaskPath -and $_.TaskName -eq $task.TaskName
    })
    if (!$found.Count) { return }
    $entry = $found[0]
    if ($found.Count -ne 1 -or $entry.Description -cne $description -or
        !(Test-Principal $entry.Principal.UserId) -or $entry.Principal.LogonType -ne 'Interactive' -or
        $entry.Principal.RunLevel -ne 'Limited' -or $entry.Actions.Count -ne 1 -or
        $entry.Actions[0].Execute -ne $executable -or $entry.Actions[0].Arguments -cne $arguments) {
        throw 'Unrelated task'
    }
    $entry
}

function Remove-RunTask {
    $entry = Get-RunTask
    if (!$entry) { return }
    if ($entry.State -in 'Queued','Running') { Stop-ScheduledTask @task }
    Unregister-ScheduledTask @task -Confirm:$false
    if (Get-RunTask) { throw 'Task remains' }
}

function Invoke-GuestDocker {
    $output = docker @args 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'Docker failed' }
    $output
}

function Get-RunContainer {
    $named = @(Invoke-GuestDocker --host $pipe ps -aq --no-trunc --filter "name=^/p01-$RunId$")
    $tagged = @(Invoke-GuestDocker --host $pipe ps -aq --no-trunc --filter "label=io.aisc.p01=$RunId")
    if (!$named.Count -and !$tagged.Count) { return }
    if ($named.Count -ne 1 -or $tagged.Count -ne 1 -or $named[0] -cne $tagged[0] -or
        $named[0] -cnotmatch '\A[0-9a-f]{64}\z') { throw 'Ambiguous container' }
    $named[0]
}

function Remove-RunContainer {
    $pipe = 'npipe:////./pipe/dockerDesktopLinuxEngine'
    if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT -or
        (Invoke-GuestDocker context show) -cne 'desktop-linux' -or
        (Invoke-GuestDocker context inspect desktop-linux --format '{{.Endpoints.docker.Host}}') -cne $pipe -or
        (Invoke-GuestDocker --host $pipe info --format '{{.OSType}}') -cne 'linux') {
        throw 'Wrong engine'
    }
    $id = Get-RunContainer
    if (!$id) { return }
    $info = (Invoke-GuestDocker --host $pipe container inspect $id) -join "`n"
    $records = $info | ConvertFrom-Json
    if (@($records).Count -ne 1) { throw 'Invalid inspect response' }
    $container = @($records)[0]
    if ($container.Id -cne $id -or
        $container.Name -cne "/p01-$RunId" -or $container.Config.Labels.'io.aisc.p01' -cne "$RunId" -or
        $container.HostConfig.NetworkMode -cne 'none' -or $container.Mounts -isnot [array] -or
        $container.Mounts.Count -ne 0) { throw 'Unsafe container' }
    $null = Invoke-GuestDocker --host $pipe rm -f $id
    if (Get-RunContainer) { throw 'Container remains' }
}

try {
    if ($ZipHash -cnotmatch '\A[0-9a-f]{64}\z' -or $RunId -eq [guid]::Empty) { throw 'Invalid run' }
    Assert-GuestIdentity
    if ($Operation -ne 'Cleanup') { Assert-GuestConsole }
    if ($Operation -eq 'Prepare' -and !(Test-Path -LiteralPath $root)) {
        $null = New-Item -ItemType Directory -Path $root
    }
    Assert-GuestPath $root $true
    if ($Operation -eq 'Prepare') {
        $null = New-Item -ItemType Directory -Path $directory
        Assert-GuestPath $directory $true
        return 'PREPARED'
    }
    Assert-GuestPath $directory $true
    if ($Operation -eq 'Cleanup') {
        Remove-RunTask
        Assert-GuestConsole
        if ($Scenario -eq 'P01') { Remove-RunContainer }
        return 'CLEAN'
    }
    if (Get-RunTask) { throw 'Task exists' }
    $archive = "$directory\payload.zip"
    Assert-GuestPath $archive $false
    if (@(Get-ChildItem -LiteralPath $directory -Force).Count -ne 1 -or
        (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $ZipHash) {
        throw 'Invalid payload'
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($archive, $directory)
    Assert-GuestPath "$directory\run.ps1" $false
    Assert-GuestPath "$directory\request.json" $false
    $request = Get-Content -LiteralPath "$directory\request.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $declared = if ($request.PSObject.Properties['scenario']) { $request.scenario } else { 'P01' }
    if ($declared -isnot [string] -or $declared -cne $Scenario -or
        $request.run -isnot [string] -or $request.run -ne $RunId.ToString('D') -or
        $request.bios -isnot [string] -or $request.bios -ne $GuestUUID.ToString('D')) {
        throw 'Wrong request binding'
    }
    $action = New-ScheduledTaskAction -Execute $executable -Argument $arguments
    $principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
    $null = Register-ScheduledTask @task -Action $action -Principal $principal -Description $description
    try {
        if (!(Get-RunTask)) { throw 'Missing task' }
        $before = (Get-ScheduledTaskInfo @task).LastRunTime
        Start-ScheduledTask @task
        for ($i = 0; $i -lt 300; $i++) {
            Start-Sleep -Seconds 1
            $info = Get-ScheduledTaskInfo @task
            if ($info.LastRunTime -gt $before -and (Get-ScheduledTask @task).State -eq 'Ready') {
                # The transition to Ready may occur between the two queries above.
                $completed = Get-ScheduledTaskInfo @task
                if ($completed.LastRunTime -ne $info.LastRunTime -or $completed.LastTaskResult -ne 0) {
                    throw 'Task failed'
                }
                Assert-GuestPath "$directory\result.json" $false
                break
            }
        }
        if ($i -eq 300) { throw 'Timed out' }
    } finally {
        Remove-RunTask
    }
    'FINISHED'
} catch {
    throw "$Scenario guest dispatch failed"
}
