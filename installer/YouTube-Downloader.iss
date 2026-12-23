; Inno Setup script for YouTube Downloader (Windows installer)
; Build with PyInstaller first: pyinstaller build.spec
; Then compile this script with Inno Setup (iscc) or open in Inno Setup Compiler.
; Requires: dist\YT-Downloader\ folder from PyInstaller (one-dir build).

#define MyAppName "YouTube Downloader"
#define MyAppVersion "3.3"
#define MyAppPublisher "wingsaberrohan"
#define MyAppExeName "YT-Downloader.exe"

[Setup]
AppId={{A1B2C3D4-E5F6-7890-ABCD-EF1234567890}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
; Output: installer saved next to this .iss or in OutputDir
OutputDir=..\dist
OutputBaseFilename=YouTube-Downloader-Setup-{#MyAppVersion}
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; The app writes history, updates and FFmpeg next to the executable.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Include only the app files, never runtime state or downloaded media.
Source: "..\dist\YT-Downloader\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\YT-Downloader\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
