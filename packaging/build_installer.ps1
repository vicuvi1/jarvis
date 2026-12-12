# Builds the installer dist\JarvisSetup-<version>.exe:
#   1. installs the project into the .venv again, so the app knows its version from pyproject.toml
#   2. builds dist\Jarvis with PyInstaller (build.ps1)
#   3. packs it with Inno Setup (packaging\jarvis.iss)
# Needs Inno Setup 6.3 or newer (https://jrsoftware.org/isinfo.php).
# Run from the project folder:  powershell -ExecutionPolicy Bypass -File .\packaging\build_installer.ps1

$project = Split-Path $PSScriptRoot
$python = Join-Path $project ".venv\Scripts\python.exe"
$inno = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"

if (-not (Test-Path $inno)) {
    Write-Error "Inno Setup not found at $inno. Install it from https://jrsoftware.org/isinfo.php"
    exit 1
}

$line = Select-String -Path (Join-Path $project "pyproject.toml") -Pattern '^version = "(.+)"' | Select-Object -First 1
$version = $line.Matches[0].Groups[1].Value

& $python -m pip install --quiet --no-deps -e $project
if ($LASTEXITCODE -ne 0) { exit 1 }
& (Join-Path $project "build.ps1")
if ($LASTEXITCODE -ne 0) { exit 1 }
& $inno "/DAppVersion=$version" (Join-Path $PSScriptRoot "jarvis.iss")
if ($LASTEXITCODE -eq 0) {
    Write-Output "Built $(Join-Path $project "dist\JarvisSetup-$version.exe")"
}
