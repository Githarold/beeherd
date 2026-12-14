; BeeHerd for Windows: a per-user installer (no administrator rights) around the one-file beeherd-windows-x86_64.exe.
; Built by .github/workflows/build-binaries.yml:  iscc /DAppVersion=X /DExe=path\to\beeherd-windows-x86_64.exe /DIcon=beeherd.ico /O<dir> beeherd.iss
; The app updates itself afterwards (the update banner swaps BeeHerd.exe in place); a newer Setup run over it also works.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{D5506B59-6690-4719-9C14-0CC65CD42989}
AppName=BeeHerd
AppVersion={#AppVersion}
AppVerName=BeeHerd
AppPublisher=BeeHerd
AppPublisherURL=https://github.com/Githarold/beeherd
DefaultDirName={autopf}\BeeHerd
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=BeeHerd-Setup
SetupIconFile={#Icon}
UninstallDisplayIcon={app}\BeeHerd.exe
UninstallDisplayName=BeeHerd
WizardStyle=modern
CloseApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
#if FileExists(CompilerPath + "Languages\Korean.isl")
Name: "ko"; MessagesFile: "compiler:Languages\Korean.isl"
#endif

[CustomMessages]
en.StartAtSignIn=Start BeeHerd when I sign in to Windows (in the background, so agents can reach it)
en.OpenNow=Open BeeHerd
#if FileExists(CompilerPath + "Languages\Korean.isl")
ko.StartAtSignIn=Windows에 로그인하면 BeeHerd 시작 (백그라운드에서, 에이전트가 들어올 수 있게)
ko.OpenNow=BeeHerd 열기
#endif

[Tasks]
Name: "startup"; Description: "{cm:StartAtSignIn}"; Flags: unchecked

[Files]
Source: "{#Exe}"; DestDir: "{app}"; DestName: "BeeHerd.exe"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\BeeHerd"; Filename: "{app}\BeeHerd.exe"; Parameters: "app"; Flags: runminimized
Name: "{userstartup}\BeeHerd"; Filename: "{app}\BeeHerd.exe"; Parameters: "app --background"; Flags: runminimized; Tasks: startup

[Run]
Filename: "{app}\BeeHerd.exe"; Parameters: "app"; Description: "{cm:OpenNow}"; Flags: postinstall nowait runminimized skipifsilent

[UninstallRun]
Filename: "{app}\BeeHerd.exe"; Parameters: "app --quit"; Flags: runhidden waituntilterminated; RunOnceId: "QuitBeeHerd"

[UninstallDelete]
Type: files; Name: "{app}\BeeHerd.exe.old"

[Code]
// A newer Setup over a running BeeHerd: stop it first, or its file cannot be replaced. The hive (in %LOCALAPPDATA%\BeeHerd)
// is never touched by installing or uninstalling.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\BeeHerd.exe')) then
    Exec(ExpandConstant('{app}\BeeHerd.exe'), 'app --quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
