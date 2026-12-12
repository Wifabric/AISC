# Return only the version metadata of the matching Windows installation.
param([Parameter(Mandatory)][string]$InstallDir)
$ErrorActionPreference = 'Stop'
$dir = (Get-Item -LiteralPath $InstallDir).FullName.TrimEnd('\')
foreach ($hive in 'HKCU:', 'HKLM:') {
    $key = "$hive\Software\Microsoft\Windows\CurrentVersion\Uninstall\AISC Workbench"
    if (!(Test-Path -LiteralPath $key)) { continue }
    $entry = Get-ItemProperty -LiteralPath $key
    if ($entry.InstallLocation.Trim('"').TrimEnd('\') -eq $dir) {
        @{
            registry = $entry.DisplayVersion
            product = (Get-Item -LiteralPath "$dir\workbench.exe").VersionInfo.ProductVersion
        } | ConvertTo-Json -Compress
        return
    }
}
throw 'No matching AISC Workbench registration'
