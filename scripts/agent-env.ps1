# Dot-source from any linked checkout. Changes are process-local.
param([string]$ToolRoot = $env:AISC_TOOL_ROOT)
$checkout = Split-Path -Parent $PSScriptRoot
$common = git -C $checkout rev-parse --path-format=absolute --git-common-dir
if ($LASTEXITCODE) { throw 'Cannot locate Git common directory' }
$env:AISC_MAIN_CHECKOUT = Split-Path -Parent $common
$env:PYTHONUTF8 = '1'
if ($IsWindows -or $env:OS -eq 'Windows_NT') {
    $index = [int]$env:GIT_CONFIG_COUNT
    Set-Item "Env:GIT_CONFIG_KEY_$index" 'core.filemode'
    Set-Item "Env:GIT_CONFIG_VALUE_$index" 'false'
    $env:GIT_CONFIG_COUNT = [string]($index + 1)
    if (!$ToolRoot) { $ToolRoot = "$env:AISC_MAIN_CHECKOUT/.tools/preview3" }
    $gitHome = Split-Path -Parent (Split-Path -Parent (Get-Command git.exe).Source)
    $bins = @("$gitHome/bin", "$env:ProgramFiles/Git/bin") |
        Where-Object { Test-Path "$_/bash.exe" } | Select-Object -First 1
    if (!$bins) { throw 'Git for Windows Bash required' }
    if (Test-Path "$ToolRoot/cargo/bin/cargo.exe") {
        $env:CARGO_HOME = "$ToolRoot/cargo"
        $env:RUSTUP_HOME = "$ToolRoot/rustup"
        $env:CARGO_TARGET_DIR = "$ToolRoot/target"
    }
    $dirs = @($bins, "$checkout/.venv/Scripts", "$checkout/.tools/node22",
        "$env:AISC_MAIN_CHECKOUT/.venv/Scripts", "$env:AISC_MAIN_CHECKOUT/.tools/node22",
        "$ToolRoot/bin", "$ToolRoot/node/node_modules/node/bin", "$ToolRoot/venv/Scripts",
        "$ToolRoot/cargo/bin", "$env:ProgramFiles/nodejs") | Where-Object { Test-Path $_ }
    $env:PATH = (@($dirs) + ($env:PATH -split ';') | Select-Object -Unique) -join ';'
}
$env:PYTHONPATH = (@("$checkout/src") + @($env:PYTHONPATH -split [IO.Path]::PathSeparator |
    Where-Object { $_ -and $_ -ne "$checkout/src" })) -join [IO.Path]::PathSeparator
