# Builds dist\TC-Assessment.exe (single file, no Python needed on the target machine).
# Requires: python -m pip install pyinstaller
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

# PyInstaller logs to stderr; judge success by the exit code, not by stderr output.
$ErrorActionPreference = 'Continue'
python -m PyInstaller --noconfirm --clean --onefile --console `
    --name TC-Assessment `
    --distpath "$root\dist" --workpath "$root\build" --specpath "$root\build" `
    --paths "$root" `
    --add-data "$root\tc_assessment\dashboard\index.html;tc_assessment\dashboard" `
    "$root\packaging\tc_assessment_app.py" 2>&1 | ForEach-Object { "$_" }
if ($LASTEXITCODE -ne 0) { Write-Error "PyInstaller failed with exit code $LASTEXITCODE"; exit $LASTEXITCODE }

Write-Host "Built: $root\dist\TC-Assessment.exe"
