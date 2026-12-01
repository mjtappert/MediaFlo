; The MediaFlo installer. packaging/windows/build.py builds it with the version, the PyInstaller folder, and the icon:
;   iscc /DAppVersion=1.2.0 /DSourceDir=dist\MediaFlo /DOutputDir=dist /DIconFile=build\windows\MediaFlo.ico MediaFlo.iss
; It installs for the current user only, so it needs no administrator rights. Installing a newer version over an older
; one replaces it; settings, history, and the saved file list are kept in the user's app data and are not touched.

#ifndef AppVersion
  #error Pass the version with /DAppVersion=x.y.z
#endif

[Setup]
; The AppId identifies MediaFlo to Windows across versions; it must never change.
AppId={{9682E915-DD5C-45CB-B891-B63EAE677B27}
AppName=MediaFlo
AppVersion={#AppVersion}
AppVerName=MediaFlo {#AppVersion}
AppPublisher=MediaFlo
AppPublisherURL=https://github.com/mjtappert/MediaFlo
AppSupportURL=https://github.com/mjtappert/MediaFlo/issues
AppUpdatesURL=https://github.com/mjtappert/MediaFlo/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\MediaFlo
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=MediaFlo-{#AppVersion}-Setup
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\MediaFlo.exe
UninstallDisplayName=MediaFlo
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
; Asks to close a running MediaFlo before replacing its files.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Files a newer version no longer needs would otherwise stay behind from the older one.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; The same AppUserModelID as MediaFlo sets for itself, so a pinned shortcut and the running window share one taskbar button.
Name: "{autoprograms}\MediaFlo"; Filename: "{app}\MediaFlo.exe"; AppUserModelID: "MediaFlo.MediaFlo"
Name: "{autodesktop}\MediaFlo"; Filename: "{app}\MediaFlo.exe"; AppUserModelID: "MediaFlo.MediaFlo"; Tasks: desktopicon

[Run]
Filename: "{app}\MediaFlo.exe"; Description: "{cm:LaunchProgram,MediaFlo}"; Flags: nowait postinstall skipifsilent
