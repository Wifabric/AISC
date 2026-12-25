function Get-RegisteredInstallation {
    foreach ($hive in 'HKCU:', 'HKLM:') {
        $key = "$hive\Software\Microsoft\Windows\CurrentVersion\Uninstall\AISC Workbench"
        if (Test-Path -LiteralPath $key) { $key }
    }
}
