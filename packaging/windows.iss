#define AppName "PIDI UKP Autofill"
#define AppExe "PIDI UKP Autofill.exe"

[Setup]
AppId=io.github.keblinger.pidi-ukp-autofill
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
OutputDir=..\dist
OutputBaseFilename=PIDI-UKP-Autofill-{#AppVersion}-Windows-x64-Setup
Compression=lzma2
SolidCompression=yes
RestartApplications=no

[Files]
Source: "..\build\packaging\dist\PIDI UKP Autofill\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"

[Run]
Filename: "{app}\{#AppExe}"; Description: "Buka {#AppName}"; Flags: nowait postinstall skipifsilent
