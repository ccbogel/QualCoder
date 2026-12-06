; Inno Setup script for the fork's Windows installer.
; Packs PyInstaller's dist\QualCoder folder (from upstream qualcoder.spec).
; Called by the release workflow:
;   iscc /DAppVersion=0.0.1 /DAppName=QualCoder-Relations /DAppDisplayName="QualCoder Relations" ^
;        /DPublisher="..." /DAppUrl=... installer\windows\qualcoder-fork.iss
; Own AppId and install folder, so it never replaces a normal QualCoder installation.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef AppName
  #define AppName "QualCoder-Relations"
#endif
#ifndef AppDisplayName
  #define AppDisplayName "QualCoder Relations"
#endif
#ifndef Publisher
  #define Publisher "QualCoder fork"
#endif
#ifndef AppUrl
  #define AppUrl "https://github.com/v-strauss/QualCoder"
#endif

[Setup]
AppId={{8EBC400E-337B-4AF6-A837-86C421256AC8}
AppName={#AppDisplayName}
AppVersion={#AppVersion}
AppPublisher={#Publisher}
AppPublisherURL={#AppUrl}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppDisplayName}
DisableProgramGroupPage=yes
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename={#AppName}-{#AppVersion}-windows-x64-setup
SetupIconFile=..\..\QC_Logo.ico
UninstallDisplayIcon={app}\QualCoder.exe
LicenseFile=..\..\LICENSE.txt
InfoBeforeFile=..\README-installers.md
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Files]
Source: "..\..\dist\QualCoder\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppDisplayName}"; Filename: "{app}\QualCoder.exe"
Name: "{autodesktop}\{#AppDisplayName}"; Filename: "{app}\QualCoder.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Run]
Filename: "{app}\QualCoder.exe"; Description: "{cm:LaunchProgram,{#AppDisplayName}}"; Flags: nowait postinstall skipifsilent
