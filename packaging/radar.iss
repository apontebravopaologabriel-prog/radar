; Keep the original AppId so existing Windows installs can upgrade in place.
#ifndef AppVersion
  #error AppVersion must be provided by the build
#endif

[Setup]
AppId={{6F2B8A3E-52C1-4D7A-9B51-0A1D2C3E4F50}
AppName=Radar
AppVersion={#AppVersion}
AppPublisher=Radar
DefaultDirName={autopf}\Radar
DefaultGroupName=Radar
DisableProgramGroupPage=yes
OutputDir=..\dist-installer
OutputBaseFilename=Radar-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
SetupIconFile=radar.ico
UninstallDisplayIcon={app}\Radar.exe
ChangesAssociations=yes
LicenseFile=..\LICENSE

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"
Name: "autostart"; Description: "Iniciar Radar con Windows"; Flags: unchecked

[Files]
Source: "..\dist\Radar\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Radar"; Filename: "{app}\Radar.exe"; IconFilename: "{app}\Radar.exe"
Name: "{autodesktop}\Radar"; Filename: "{app}\Radar.exe"; IconFilename: "{app}\Radar.exe"; Tasks: desktopicon
Name: "{userstartup}\Radar"; Filename: "{app}\Radar.exe"; IconFilename: "{app}\Radar.exe"; Tasks: autostart

[Run]
Filename: "{app}\Radar.exe"; Description: "Abrir Radar"; Flags: nowait postinstall skipifsilent
