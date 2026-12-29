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
   Add that version's entry at the top of `plugins/updates/notes.py`: what changed, in plain
   words. A test fails without it, and it becomes the text of the GitHub release.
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
4. Push the tag `v0.2.0` (`git tag v0.2.0`, `git push origin v0.2.0`). The release workflow
   builds the installer, creates the release with the notes from `notes.py` and attaches
   `JarvisSetup-0.2.0.exe`. By hand: create the release with that tag and attach the installer
   under exactly that name. The tag must be the version in `pyproject.toml`.

## How an installed Jarvis updates itself (0.3.0 and newer)

- It asks GitHub for the releases every four hours, shows a newer one in the menu and says it at
  most once a day.
- "Update now" (or "update Jarvis", after a yes) downloads `JarvisSetup-<version>.exe` from that
  release and checks its size and SHA-256 against what GitHub lists for the file. While Jarvis goes on
  working, the installer unpacks the new version into `next` in the app's folder
  (`/UNPACK=1 /DIR=...`: only files, no shortcut, no registry) and `next\Jarvis.exe --try` loads its
  code once. A version that can't start is found out here, before anything was changed. Then Jarvis
  saves a copy of the databases in `data\before updates` (the newest 3 stay; without the two search
  indexes), waits for a quiet moment, starts a small helper and closes.
- The helper renames `_internal` to `previous`, puts `next` in its place and starts Jarvis. If the new
  Jarvis doesn't show its window within 3 minutes, the old one is put back and started.
- Versions before 0.20.0 (going back to one) don't know `/UNPACK` and `--try`: the helper runs their
  installer after Jarvis closed, as it always did. The first update to 0.20.0 also goes this way.
- The release workflow does the unpacking and the trial start with the finished installer, and attaches
  it to the release only when both work.
- After the restart Jarvis writes the update into its list and shows what changed, or says what went
  wrong. The installer's own log is `data\plugins\update\install.log`.
- "Every change" comes from git: the build packs `changes.json` (`plugins/updates/changes.py`), and the
  release workflow writes the same list on the release page, where older versions read it. Both need
  git's history and the tags, so don't build from a shallow clone.
- Versions before 0.3.0 only tell: install 0.3.0 with the setup file once.

## Good to know

- Settings, notes, history and logs are in `%LOCALAPPDATA%\Jarvis`. Installing a newer version
  or uninstalling does not touch them. Delete that folder by hand to remove everything.
- The Claude key you paste in Connect, plugin keys and the Google login are in Windows Credential
  Manager: also untouched.
- The speech models are not in the installer: Jarvis downloads them on first start.
- The installer is not signed, so Windows SmartScreen will warn ("More info" → "Run anyway").
- While the GitHub repository is private, GitHub answers "not found" without a login. Create a
  fine-grained token on github.com (Settings → Developer settings → Fine-grained tokens) with
  only "Contents: Read-only" on this repository and paste it in Jarvis: Settings → Plugins →
  updates → GitHub token. It is kept in Windows Credential Manager.
- The SHA-256 check catches a broken or swapped download. It is not a signature: whoever can
  publish a release in the repository decides what gets installed.
