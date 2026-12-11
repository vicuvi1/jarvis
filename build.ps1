# Builds dist\Jarvis\Jarvis.exe (a folder with the exe and everything it needs).
# Run from the project folder:  powershell -ExecutionPolicy Bypass -File .\build.ps1
# Your settings, notes and history stay in %LOCALAPPDATA%\Jarvis, separate from the build.

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
& $python -m pip install --quiet "pyinstaller>=6"
& $python -m PyInstaller --noconfirm --clean (Join-Path $PSScriptRoot "jarvis.spec")
if ($LASTEXITCODE -eq 0) {
    Write-Output "Built $(Join-Path $PSScriptRoot 'dist\Jarvis\Jarvis.exe')"
}
