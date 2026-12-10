# Creates "Jarvis" shortcuts on the Desktop and in the Start Menu.
# They start the app with pythonw (no console window) from the project's .venv.
# Run from the project folder:  powershell -ExecutionPolicy Bypass -File .\install_shortcuts.ps1

$project = $PSScriptRoot
$pythonw = Join-Path $project ".venv\Scripts\pythonw.exe"
$icon = Join-Path $project "ui\jarvis.ico"

if (-not (Test-Path $pythonw)) {
    Write-Error "No .venv found. Create it first (see README.md)."
    exit 1
}

$shell = New-Object -ComObject WScript.Shell
$folders = @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))

foreach ($folder in $folders) {
    $shortcut = $shell.CreateShortcut((Join-Path $folder "Jarvis.lnk"))
    $shortcut.TargetPath = $pythonw
    $shortcut.Arguments = "-m ui.app"
    $shortcut.WorkingDirectory = $project
    $shortcut.IconLocation = $icon
    $shortcut.Description = "Jarvis voice assistant"
    $shortcut.Save()
    Write-Output "Created $(Join-Path $folder 'Jarvis.lnk')"
}
