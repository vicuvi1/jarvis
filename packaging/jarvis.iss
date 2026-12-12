; Inno Setup script for Jarvis. Makes dist\JarvisSetup-<version>.exe from the built app in
; dist\Jarvis (PyInstaller, see build.ps1). Build it with:  .\packaging\build_installer.ps1
; That script passes the version from pyproject.toml as /DAppVersion=...
;
; Installs for the current user only (no administrator rights needed) into
; %LOCALAPPDATA%\Programs\Jarvis, with a Start menu shortcut and an uninstaller
; (Windows Settings > Apps > Jarvis). Settings, notes and history live in
; %LOCALAPPDATA%\Jarvis and are kept when Jarvis is updated or uninstalled.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6B0E3A52-9C1D-4F7B-A3E4-2D5C8F1A7B90}
AppName=Jarvis
AppVersion={#AppVersion}
AppPublisher=Jarvis
DefaultDirName={autopf}\Jarvis
DefaultGroupName=Jarvis
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=Local\JarvisVoiceAssistant
SetupIconFile=..\ui\jarvis.ico
UninstallDisplayIcon={app}\Jarvis.exe
OutputDir=..\dist
OutputBaseFilename=JarvisSetup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; Files of an older version that the new one no longer has would otherwise stay behind.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Jarvis\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Jarvis"; Filename: "{app}\Jarvis.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\Jarvis"; Filename: "{app}\Jarvis.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Jarvis.exe"; Description: "Start Jarvis"; Flags: nowait postinstall skipifsilent
