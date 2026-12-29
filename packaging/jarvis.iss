; Inno Setup script for Jarvis. Makes dist\JarvisSetup-<version>.exe from the built app in
; dist\Jarvis (PyInstaller, see build.ps1). Build it with:  .\packaging\build_installer.ps1
; That script passes the version from pyproject.toml as /DAppVersion=...
;
; Installs for the current user only (no administrator rights needed) into
; %LOCALAPPDATA%\Programs\Jarvis, with a Start menu shortcut and an uninstaller
; (Windows Settings > Apps > Jarvis). Settings, notes and history live in
; %LOCALAPPDATA%\Jarvis and are kept when Jarvis is updated or uninstalled.
;
; With /UNPACK=1 /DIR=<folder> it only puts the files into that folder: no shortcut, no
; uninstaller, nothing in the registry. Jarvis's own updater does that while the old Jarvis
; still runs, and swaps the folders afterwards (plugins/updates/install.py).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef AppFiles
  #define AppFiles "..\dist\Jarvis"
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
AppMutex={code:RunningJarvis}
; Windows' search for programs that use our files took 84 seconds in a real update. AppMutex
; already says when Jarvis itself is open.
CloseApplications=no
Uninstallable=not OnlyUnpack
SetupIconFile=..\ui\jarvis.ico
UninstallDisplayIcon={app}\Jarvis.exe
OutputDir=..\dist
OutputBaseFilename=JarvisSetup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[InstallDelete]
; Files of an older version that the new one no longer has would otherwise stay behind.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#AppFiles}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Jarvis"; Filename: "{app}\Jarvis.exe"; WorkingDir: "{app}"; Check: not OnlyUnpack
Name: "{autodesktop}\Jarvis"; Filename: "{app}\Jarvis.exe"; WorkingDir: "{app}"; Tasks: desktopicon; Check: not OnlyUnpack

[Run]
Filename: "{app}\Jarvis.exe"; Description: "Start Jarvis"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; What an update swapped in is not in the uninstaller's own list.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\previous"
Type: filesandordirs; Name: "{app}\next"

[Code]
function OnlyUnpack: Boolean;
begin
  Result := ExpandConstant('{param:UNPACK|0}') = '1';
end;

function RunningJarvis(Param: String): String;
begin
  if OnlyUnpack then
    Result := ''
  else
    Result := 'Local\JarvisVoiceAssistant';
end;
