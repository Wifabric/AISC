# Run only on a disposable Windows runner, after the previous test has uninstalled.
param([Parameter(Mandatory)][string]$Candidate, [Parameter(Mandatory)][string]$Version,
      [Parameter(Mandatory)][string]$ReportDirectory)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_OS -ne 'Windows') { throw 'CI only' }
$releases = gh api --paginate --slurp "repos/$env:GITHUB_REPOSITORY/releases?per_page=100" | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Unable to enumerate published baselines' }
$stable = gh api "repos/$env:GITHUB_REPOSITORY/releases/latest" | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $stable.tag_name -notmatch '^v\d+\.\d+\.\d+$') { throw 'No stable release' }
$targets = @(& "$PSScriptRoot/baselines.ps1" -Version $Version -Stable $stable -Releases $releases -IncludeResidue)
$jobs = foreach ($release in $targets) {
    $versionFrom = $release.tag_name.Substring(1)
    if ($versionFrom -eq '2.1.19') { continue } # covered by the pinned historical job
    $name = "AISC-Workbench-$versionFrom-setup.exe"
    $asset = @($release.assets | Where-Object name -eq $name)
    if ($asset.Count -ne 1 -or $asset[0].digest -notmatch '^sha256:([0-9a-f]{64})$') { throw "Missing trusted digest for $name" }
    $digest = $Matches[1]
    gh release download $release.tag_name --pattern $name --dir $env:RUNNER_TEMP
    $path = Join-Path $env:RUNNER_TEMP $name
    if ($LASTEXITCODE -or (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ine $digest) { throw "Bad download: $name" }
    $job = @{ BaselineInstaller=$path; BaselineVersion=$versionFrom; BaselineDigest=$digest }
    if ($release.tag_name -in $targets[0..1].tag_name) { $job }
    if ($versionFrom -eq '2.2.2-preview.5') {
        foreach ($case in 'main','platform','both') { $job + @{ Residue=$case } }
    }
}
Remove-Item Env:GH_TOKEN -ErrorAction SilentlyContinue
foreach ($job in $jobs) {
    $id = $job.BaselineVersion
    if ($job.Residue) { $id += "-$($job.Residue)" }
    & "$PSScriptRoot/../../test-windows-upgrade.ps1" @job -CandidateInstaller $Candidate -ExpectedVersion $Version -ReportDirectory (Join-Path $ReportDirectory $id)
}
