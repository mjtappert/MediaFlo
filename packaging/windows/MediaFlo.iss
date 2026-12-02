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
; Adding the install folder to PATH, so mediaflo-cli runs in any new terminal, is announced to open programs.
ChangesEnvironment=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[CustomMessages]
en.CommandLine=Command line:
en.AddToPath=Add mediaflo-cli to PATH, so it runs in any terminal
fr.CommandLine=Ligne de commande :
fr.AddToPath=Ajouter mediaflo-cli au PATH, pour le lancer depuis n'importe quel terminal

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "addtopath"; Description: "{cm:AddToPath}"; GroupDescription: "{cm:CommandLine}"

[InstallDelete]
; Files a newer version no longer needs would otherwise stay behind from the older one.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; The same AppUserModelID as MediaFlo sets for itself, so a pinned shortcut and the running window share one taskbar button.
Name: "{autoprograms}\MediaFlo"; Filename: "{app}\MediaFlo.exe"; AppUserModelID: "MediaFlo.MediaFlo"
Name: "{autodesktop}\MediaFlo"; Filename: "{app}\MediaFlo.exe"; AppUserModelID: "MediaFlo.MediaFlo"; Tasks: desktopicon

[Registry]
; The user's own PATH, so no administrator rights are needed. It is only added once, and removed on uninstall.
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Tasks: addtopath; Check: NeedsAddPath(ExpandConstant('{app}'))

[Run]
Filename: "{app}\MediaFlo.exe"; Description: "{cm:LaunchProgram,MediaFlo}"; Flags: nowait postinstall skipifsilent

[Code]
function NeedsAddPath(Folder: string): Boolean;
var
  Path: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path) then
    Result := True
  else
    Result := Pos(';' + Uppercase(Folder) + ';', ';' + Uppercase(Path) + ';') = 0;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Path, Folder: string;
  Start: Integer;
begin
  if (CurUninstallStep = usPostUninstall) and RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path) then
  begin
    Folder := ExpandConstant('{app}');
    Start := Pos(';' + Uppercase(Folder), Uppercase(Path));
    if Start > 0 then
    begin
      Delete(Path, Start, Length(Folder) + 1);
      RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path);
    end;
  end;
end;
