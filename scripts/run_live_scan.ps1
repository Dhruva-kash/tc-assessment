# Prompts for Teamcenter credentials (kept only in this process's environment) and runs the live scan.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_live_scan.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)

$env:TC_USERNAME = Read-Host 'Teamcenter user'
$sec = Read-Host 'Teamcenter password' -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
try {
    $env:TC_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
$g = Read-Host 'Group (Enter to skip)'; if ($g) { $env:TC_GROUP = $g }
$r = Read-Host 'Role (Enter to skip)';  if ($r) { $env:TC_ROLE = $r }

try {
    python -m tc_assessment scan `
        --model-dir 'C:\SIEMENSOG\tc2406\tc_data\model' `
        --bmide-project 'C:\SIEMENSOG\tc2406\BMIDE\a5workshop' `
        --bmide-project 'C:\SIEMENSOG\tc2406\BMIDE\a3dhruva' `
        --standard-template 'aut0authorizationaws' `
        --live --tc-url 'http://localhost:8080/tc' `
        --output output
    Write-Host "scan exit code: $LASTEXITCODE"
} finally {
    Remove-Item Env:TC_PASSWORD, Env:TC_USERNAME, Env:TC_GROUP, Env:TC_ROLE -ErrorAction SilentlyContinue
}
