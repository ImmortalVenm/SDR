; Inno Setup script for Skywave SDR.  Build after PyInstaller:
;   iscc /DMyAppVersion=0.3.0 packaging\windows\skywave.iss
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#define MyAppName "Skywave SDR"
#define MyAppExe "skywave.exe"

[Setup]
AppId={{6C7B4E2A-3F1D-4B8E-9A5C-2D7E1F0B9A31}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=Skywave SDR
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\..\dist\installer
OutputBaseFilename=SkywaveSDR-{#MyAppVersion}-Setup
SetupIconFile=..\..\skywave\resources\skywave.ico
UninstallDisplayIcon={app}\{#MyAppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\skywave\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{group}\RTL-SDR USB driver setup (Zadig)"; Filename: "https://zadig.akeo.ie/"
Name: "{group}\Read me"; Filename: "{app}\README.md"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Messages]
FinishedLabel=Skywave SDR is installed.%n%nFirst time with an RTL-SDR dongle on this PC? Run Zadig once (Start menu > Skywave SDR > RTL-SDR USB driver setup) and install the WinUSB driver for "Bulk-In, Interface (Interface 0)".
