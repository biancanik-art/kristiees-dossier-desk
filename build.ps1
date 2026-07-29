param(
    [string]$Python = "python",
    [string]$PackageDir = "$PSScriptRoot\.packages"
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = $PackageDir

if (-not (Test-Path "$PackageDir\PyInstaller")) {
    & $Python -m pip install --disable-pip-version-check --target $PackageDir -r "$PSScriptRoot\requirements-build.txt"
}

& $Python "$PSScriptRoot\scripts\build_release.py" --platform windows
if ($LASTEXITCODE -ne 0) { throw "Windows release build failed." }
