# Builds dist\Jarvis\Jarvis.exe (a folder with the exe and everything it needs).
# Run from the project folder:  powershell -ExecutionPolicy Bypass -File .\build.ps1
# Your settings, notes and history stay in %LOCALAPPDATA%\Jarvis, separate from the build.

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$lock = Join-Path $PSScriptRoot "requirements.lock"
$wanted = Get-Content $lock | Where-Object { $_ -and -not $_.StartsWith("#") }
$have = & $python -m pip freeze --exclude-editable
$missing = $wanted | Where-Object { $have -notcontains $_ }
if ($missing) {
    Write-Warning "The .venv differs from requirements.lock (the build may differ from the tested one):"
    $missing | Select-Object -First 10 | ForEach-Object { Write-Warning "  wanted $_" }
    Write-Warning "Fix: .venv\Scripts\python -m pip install -r requirements.lock"
}
& $python -m pip install --quiet "pyinstaller==6.22.3"
& $python -m PyInstaller --noconfirm --clean (Join-Path $PSScriptRoot "jarvis.spec")
if ($LASTEXITCODE -eq 0) {
    Write-Output "Built $(Join-Path $PSScriptRoot 'dist\Jarvis\Jarvis.exe')"
}
