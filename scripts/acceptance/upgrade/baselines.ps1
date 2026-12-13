param([string]$Version, $Stable, $Releases)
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
return $targets
