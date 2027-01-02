#requires -Version 7
param([Parameter(Mandatory)][string]$GuestUUID)
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or $env:GITHUB_ACTIONS -or $env:SESSIONNAME -ne 'Console') { throw 'Interactive Windows VM console only' }
$machine = Get-CimInstance Win32_ComputerSystem
$id = (Get-CimInstance Win32_ComputerSystemProduct).UUID
$hyperV = $machine.Manufacturer -eq 'Microsoft Corporation' -and $machine.Model -eq 'Virtual Machine'
if ((!$hyperV -and $machine.Model -notmatch '^VMware\b') -or $id -ne $GuestUUID -or
    $id -notmatch '^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$' -or
    $id -in ('00000000-0000-0000-0000-000000000000', 'ffffffff-ffff-ffff-ffff-ffffffffffff')) {
    throw 'Wrong guest identity'
}
