[Setup]
AppId=TelecodeAI.Windows
AppName=Telecode AI
AppVersion={#ProductVersion}
AppPublisher=Telecode AI
VersionInfoVersion={#ProductVersion}.0
DefaultDirName={localappdata}\Programs\Telecode AI
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
Uninstallable=not IsProbe
CreateUninstallRegKey=not IsProbe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputBaseFilename=TelecodeAI-Setup
OutputDir={#Output}
SetupIconFile={#Input}\TelecodeAI.ico
UninstallDisplayIcon={app}\TelecodeAI.exe
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=no
RestartApplications=no
AppMutex=Local\TelecodeAI.Windows
SetupMutex=Local\TelecodeAI.Setup
[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
[Files]
Source: "{#Input}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userprograms}\Telecode AI"; Filename: "{app}\TelecodeAI.exe"; Check: not IsProbe
[Run]
Filename: "{app}\TelecodeAI.exe"; Description: "Abrir o Telecode AI"; Flags: postinstall nowait skipifsilent
Filename: "{app}\TelecodeAI.exe"; Parameters: "--tray"; Flags: nowait; Check: FromUpdate
[UninstallRun]
Filename: "{app}\TelecodeAI.exe"; Parameters: "--uninstall"; Flags: runhidden waituntilterminated; RunOnceId: "TelecodeStartup"
[Code]
function IsProbe: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:CHECKBUILD|0}') = '1');
end;
function FromUpdate: Boolean;
begin
  Result := not IsProbe and WizardSilent and (ExpandConstant('{param:AUTOUPDATE|0}') = '1') and (ExpandConstant('{param:STAYSTOPPED|0}') <> '1');
end;

function InitializeSetup(): Boolean;
var
  Attempts: Integer;
begin
  Attempts := 0;
  while (ExpandConstant('{param:AUTOUPDATE|0}') = '1') and CheckForMutexes('Local\TelecodeAI.Windows') and (Attempts < 60) do
  begin
    Sleep(250);
    Attempts := Attempts + 1;
  end;
  Result := IsDotNetInstalled(net48, 0);
  if not Result then
    SuppressibleMsgBox('Instale o .NET Framework 4.8 e tente novamente.', mbError, MB_OK, IDOK);
end;
