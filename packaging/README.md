# Building the Jarvis installer

The installer is one file, `dist\JarvisSetup-<version>.exe`. It installs Jarvis for the
current Windows user (no administrator rights) into `%LOCALAPPDATA%\Programs\Jarvis`, adds a
Start menu shortcut and an uninstaller (Windows Settings → Apps → Jarvis).

## Once

1. Install Inno Setup 6.3 or newer from https://jrsoftware.org/isinfo.php (default folder).
2. Have the project's `.venv` set up as in the main README.

## Every release

1. Set the new version in `pyproject.toml` (`version = "0.2.0"`). This is the only place the
   version is written: the app, the installer's file name and the update check all read it.
2. From the project folder:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\packaging\build_installer.ps1
   ```

   The script does three things; you can also run them by hand:

   ```powershell
   .venv\Scripts\python -m pip install --no-deps -e .
   powershell -ExecutionPolicy Bypass -File .\build.ps1
   & "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" /DAppVersion=0.2.0 packaging\jarvis.iss
   ```

   The first line matters: the built app reads its version from the installed package, so
   without it a new build would still say the old version.
3. Try `dist\JarvisSetup-0.2.0.exe` on this PC: install, start from the Start menu, uninstall.
4. On GitHub, create a release with the tag `v0.2.0` and attach the installer. The update
   check in older Jarvis versions looks at the newest release's tag and tells the user once
   that a newer version is out. It never downloads anything.

## Good to know

- Settings, notes, history and logs are in `%LOCALAPPDATA%\Jarvis`. Installing a newer version
  or uninstalling does not touch them. Delete that folder by hand to remove everything.
- Plugin keys and the Google login are in Windows Credential Manager, and
  `ANTHROPIC_API_KEY` is a Windows environment variable: both are also untouched.
- The speech models are not in the installer: Jarvis downloads them on first start.
- The installer is not signed, so Windows SmartScreen will warn ("More info" → "Run anyway").
- The update check only works while the GitHub repository is public: for a private one
  GitHub answers "not found" and Jarvis stays quiet.
