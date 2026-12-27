#requires -Version 7
[CmdletBinding()]
param(
    [Parameter(Mandatory)][guid]$VMId,
    [Parameter(Mandatory)][guid]$GuestUUID,
    [Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+-internal\.[1-9]\d*$')][string]$Version,
    [Parameter(Mandatory)][ValidatePattern('^D-[1-9]\d*$')][string]$Decision,
    [string]$Plan,
    [switch]$Execute,
    [pscredential]$Credential,
    [string]$OutputDir,
    [ValidateSet('P01','P02')][string]$Scenario='P01'
)
$ErrorActionPreference = 'Stop'
$Scenario = $Scenario.ToUpperInvariant()
$kind = $Scenario.ToLowerInvariant()
$root = (Resolve-Path "$PSScriptRoot/../../..").Path
$release = $Version.Split('-')[0]
if (!$Plan) { $Plan = "$root/docs/plans/$release-dev-plans" }
$prefix = "decision|$Decision|$kind|$Version|主开发|"
$rows = @(Get-Content -LiteralPath "$Plan/DECISION.md" | Where-Object { $_.StartsWith($prefix) })
if ($rows.Count -ne 1) { throw "Missing unique $Scenario decision" }
$scope = $rows[0].Split('|')[5]
python -B "$PSScriptRoot/../decision.py" $Plan $Decision $kind $Version $scope
if ($LASTEXITCODE -or !$scope.StartsWith("$Scenario"+":$VMId"+":$GuestUUID"+':')) { throw "Wrong $Scenario scope" }
$guest = Get-VM -Id $VMId
if ($guest.Id -ne $VMId -or $guest.Name -cne "AISC-disposable-$VMId" -or
    $guest.State -ne 'Running' -or $guest.Generation -ne 2 -or $guest.AutomaticStartAction -ne 'Nothing') {
    throw 'Expected running disposable Hyper-V clone'
}
$bios = @(Get-CimInstance -Namespace root/virtualization/v2 -ClassName Msvm_VirtualSystemSettingData -Filter "VirtualSystemIdentifier='$VMId'" |
    Where-Object VirtualSystemType -eq 'Microsoft:Hyper-V:System:Realized')
if ($bios.Count -ne 1 -or $bios[0].InstanceID -ne "Microsoft:$VMId" -or
    [guid]$bios[0].BIOSGUID -ne $GuestUUID -or $GuestUUID -in [guid]::Empty,$VMId) { throw 'Wrong clone BIOS' }
function Assert-ApprovedAcl {
    $nic = @(Get-VMNetworkAdapter -VM $guest)
    if ($nic.Count -ne 1 -or !$nic[0].Connected -or $nic[0].SwitchName -ne 'Default Switch') {
        throw 'Expected one restricted connected adapter'
    }
    $rules = @(Get-VMNetworkAdapterExtendedAcl -VM $guest | Sort-Object Weight)
    $lines = foreach ($rule in $rules) {
        ($rule.Weight,$rule.Direction,$rule.Action,$rule.Protocol,$rule.LocalIPAddress,$rule.RemoteIPAddress,
            $rule.LocalPort,$rule.RemotePort,$rule.Stateful,$rule.IdleSessionTimeout,$rule.IsolationID) -join '|'
    }
    $acl = [Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes(($lines -join [char]10)))
    if ([Convert]::ToHexString($acl) -ne $scope.Split(':')[7]) { throw 'ACL differs from approved scope' }
    $denied = @($rules | Where-Object {
        $_.Direction -eq 'Outbound' -and $_.Action -eq 'Deny' -and $_.Protocol -eq 'ANY'
    } | Select-Object -ExpandProperty RemoteIPAddress)
    foreach ($ip in '10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','::/1','8000::/1') {
        if ($ip -notin $denied) { throw 'Unrestricted network' }
    }
}
Assert-ApprovedAcl
if (!$Execute) { Write-Output "$Scenario READY $Version $Decision $VMId (host only)"; return }
if ($Credential.UserName -notin 'AiscQA','.\AiscQA') { throw 'Requires AiscQA' }

if (!$Credential -or !$OutputDir -or (Test-Path -LiteralPath $OutputDir)) {
    throw 'Execution requires a PSCredential and a new local output directory'
}
$dest = [IO.Path]::GetFullPath($OutputDir)
if ($dest -notmatch '^[a-z]:\\' -or !(Test-Path -LiteralPath (Split-Path $dest) -PathType Container)) {
    throw 'Expected unused local output directory under an existing folder'
}
$null = New-Item -ItemType Directory -Path $dest
# One decision has one immutable directory on the guest, including failed attempts.
$bytes = [Text.Encoding]::UTF8.GetBytes("$Decision|$Version|$scope")
$runId = [guid]::new([byte[]]([Security.Cryptography.SHA256]::HashData($bytes)[0..15]))
$remote = "C:\AISC-QA\$kind-$runId"
$zip = Join-Path $dest 'payload.zip'
$console = Join-Path $PSScriptRoot 'p01-console.ps1'
$package = Join-Path $PSScriptRoot 'p01-package.py'
python -B $package pack $dest $Version $Decision $scope $runId
if ($LASTEXITCODE) { throw "$Scenario packaging failed" }
$hash = (Get-FileHash -LiteralPath $zip).Hash.ToLowerInvariant()
Write-Output "$Scenario run=$runId payload=$hash"
$session = $null
$json = $null
$prepared = $false
$step = 'Connect'
$failed = $null
function Invoke-GuestStep($Operation, $Expected) {
    $reply = @(Invoke-Command -Session $session -FilePath $console -ArgumentList $GuestUUID,$runId,$hash,$Operation,$Scenario)
    if ($reply.Count -ne 1 -or $reply[0] -cne $Expected) { throw 'Guest operation rejected' }
}
try {
    $session = New-PSSession -VMId $VMId -Credential $Credential
    $step = 'Prepare'
    Invoke-GuestStep Prepare PREPARED
    $prepared = $true
    $step = 'Transfer'
    Copy-Item -LiteralPath $zip -Destination "$remote\payload.zip" -ToSession $session
    $step = 'Run'
    Invoke-GuestStep Run FINISHED
    $step = 'Evidence'
} catch {
    $failed = $step
} finally {
    if ($prepared) {
        if ($step -in 'Run','Evidence') {
            try {
                $json = Invoke-Command -Session $session -ArgumentList $remote -ScriptBlock {
                    param($Directory)
                    foreach ($path in 'C:\AISC-QA',$Directory) {
                        if ((Get-Item -LiteralPath $path -ErrorAction Stop).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                            throw 'Unsafe path'
                        }
                    }
                    $file = Get-Item -LiteralPath "$Directory\result.json" -ErrorAction Stop
                    if ($file.Length -gt 16384 -or $file.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                        throw 'Unsafe report'
                    }
                    [IO.File]::ReadAllText($file.FullName)
                }
                if ($json -isnot [string]) { throw 'Incomplete report' }
            } catch { $failed = "$failed Evidence" }
        }
        try { Invoke-GuestStep Cleanup CLEAN } catch { $failed = "$failed Cleanup" }
    }
    if ($session) {
        try { Remove-PSSession -Session $session } catch { $failed = "$failed Disconnect" }
    }
}
try { Assert-ApprovedAcl } catch { $failed = "$failed Network" }
if ($json) {
    $action = if ($failed) { 'failed' } else { 'collect' }
    $json | python -B $package $action $dest
    if ($LASTEXITCODE) { $failed = "$failed Evidence" }
} else { $failed = "$failed Missing" }
if ($failed) {
    "$Scenario FAIL $failed" | Set-Content -LiteralPath "$dest/host-failure.txt"
    throw "$Scenario failed at $failed (run $runId)"
}
