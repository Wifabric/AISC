#requires -Version 7
param([Parameter(Mandatory)][string]$GuestUUID)
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or $env:GITHUB_ACTIONS -or $env:SESSIONNAME -ne 'Console') { throw 'Interactive Windows VM console only' }
$machine = Get-CimInstance Win32_ComputerSystem
$id = (Get-CimInstance Win32_ComputerSystemProduct).UUID
if ($machine.Model -notmatch 'VMware' -or $id -ne $GuestUUID -or $id -notmatch '^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$') { throw 'Wrong guest identity' }
