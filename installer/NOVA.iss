#define AppVersion "2.5.16"
#ifndef NovaDist
#define NovaDist "..\dist-gui\NOVA"
#endif
[Setup]
AppId={{9D4C3A4F-5B79-4A27-91EF-73453A7EA423}
AppName=LLM
AppVersion={#AppVersion}
AppPublisher=LLM
DefaultDirName={localappdata}\Programs\LLM
DefaultGroupName=LLM
UsePreviousGroup=no
PrivilegesRequired=lowest
OutputDir=..\release
OutputBaseFilename=LLM-Setup-{#AppVersion}
SetupIconFile=llm.ico
UninstallDisplayIcon={app}\LLM.exe
Compression=lzma2/fast
SolidCompression=no
WizardStyle=modern
CloseApplications=yes

[InstallDelete]
Type: files; Name: "{app}\NOVA.exe"
Type: files; Name: "{userprograms}\NOVA\NOVA.lnk"
Type: files; Name: "{autodesktop}\NOVA.lnk"

[Files]
Source: "{#NovaDist}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "*.env,.env,recordings\*,*.sqlite3,*.log"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Icons]
Name: "{group}\LLM"; Filename: "{app}\LLM.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\LLM"; Filename: "{app}\LLM.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\LLM.exe"; Description: "Launch LLM"; Flags: nowait postinstall skipifsilent
