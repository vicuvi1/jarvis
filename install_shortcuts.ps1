# Creates "Jarvis" shortcuts on the Desktop and in the Start Menu.
# By default they start the source version with pythonw (no console window) from the .venv.
# With -Exe they start the built dist\Jarvis\Jarvis.exe instead (build it with .\build.ps1).
# Run from the project folder:  powershell -ExecutionPolicy Bypass -File .\install_shortcuts.ps1 [-Exe]

param([switch]$Exe)

$project = $PSScriptRoot
$icon = Join-Path $project "ui\jarvis.ico"

if ($Exe) {
    $target = Join-Path $project "dist\Jarvis\Jarvis.exe"
    $arguments = ""
    $workdir = Split-Path $target
    $missing = "No Jarvis.exe found. Build it first: .\build.ps1"
} else {
    $target = Join-Path $project ".venv\Scripts\pythonw.exe"
    $arguments = "-m ui.app"
    $workdir = $project
    $missing = "No .venv found. Create it first (see README.md)."
}

if (-not (Test-Path $target)) {
    Write-Error $missing
    exit 1
}

$shell = New-Object -ComObject WScript.Shell
$folders = @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))

foreach ($folder in $folders) {
    $shortcut = $shell.CreateShortcut((Join-Path $folder "Jarvis.lnk"))
    $shortcut.TargetPath = $target
    $shortcut.Arguments = $arguments
    $shortcut.WorkingDirectory = $workdir
    $shortcut.IconLocation = $icon
    $shortcut.Description = "Jarvis voice assistant"
    $shortcut.Save()
    Write-Output "Created $(Join-Path $folder 'Jarvis.lnk') -> $target"
}
