param([string]$Version, $Stable, $Releases, [switch]$IncludeResidue)
$ErrorActionPreference = "Stop"
if ($Version -notmatch '^(\d+\.\d+\.\d+)(?:-preview\.(\d+))?$') { throw 'Unknown release version' }
$base = $Matches[1]
$number = if ($Matches[2]) { [int]$Matches[2] } else { [int]::MaxValue }
$targets = @($stable)
$previous = foreach ($batch in $releases) {
    foreach ($release in $batch) {
        if (!$release.draft -and $release.tag_name -match "^v$([regex]::Escape($base))-preview\.(\d+)$" -and [int]$Matches[1] -lt $number) {
            $release
        }
    }
}
if ($previous) {
    $targets += $previous | Sort-Object { [int]($_.tag_name.Split('.')[-1]) } -Descending | Select-Object -First 1
} elseif ($number -gt 1 -and $number -ne [int]::MaxValue) {
    throw 'Missing previous published preview'
}
if ($IncludeResidue -and $base -eq '2.2.2' -and $number -gt 5) {
    $residue = @($previous | Where-Object tag_name -eq 'v2.2.2-preview.5')
    if ($residue.Count -ne 1) { throw 'Missing preview.5 upgrade fixture' }
    if ($targets[-1].tag_name -ne $residue[0].tag_name) { $targets += $residue[0] }
}
return $targets
