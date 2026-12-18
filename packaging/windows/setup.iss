; GRIT Film Studio for Windows (Inno Setup). Built by packaging/windows/build_win.py:
;   ISCC /DAppVer=1.7.0 /DSrc=build\win /DOut=dist setup.iss
; Installs for this Windows account only (no admin) into %LOCALAPPDATA%\Programs\GRIT Film Studio.
; Silent runs (/VERYSILENT) are the in-app updates: they start the studio again by themselves.

#ifndef AppVer
  #define AppVer "0.0.0"
#endif

[Setup]
AppId={{6C2B9F4E-3A71-4D58-9E0B-8F14A2C7D3E5}
AppName=GRIT Film Studio
AppVersion={#AppVer}
AppVerName=GRIT Film Studio {#AppVer}
AppPublisher=GRIT Technologies FZE LLC
AppPublisherURL=https://grittech.io/products/grit-film-studio/
AppSupportURL=https://grittech.io/
VersionInfoVersion={#AppVer}
DefaultDirName={localappdata}\Programs\GRIT Film Studio
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#Out}
OutputBaseFilename=GRIT-Film-Studio-windows-setup
SetupIconFile={#Src}\icon.ico
UninstallDisplayIcon={app}\icon.ico
UninstallDisplayName=GRIT Film Studio
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Add a desktop shortcut"; Flags: unchecked

[InstallDelete]
; a clean copy of the studio's code each time (files a new version dropped don't linger)
Type: filesandordirs; Name: "{app}\studio"

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\GRIT Film Studio"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\studio\app.py"" --launch"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"; Comment: "Script in, finished explainer video out"
Name: "{autodesktop}\GRIT Film Studio"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\studio\app.py"" --launch"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\studio\app.py"" --launch"; WorkingDir: "{app}"; Description: "Open GRIT Film Studio"; Flags: nowait postinstall skipifsilent
; an in-app update: start the new version again (the open window reloads itself)
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\studio\app.py"" --start"; WorkingDir: "{app}"; Flags: nowait skipifnotsilent

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: """{app}\studio\app.py"" --stop"; WorkingDir: "{app}"; Flags: runhidden waituntilterminated; RunOnceId: "StopStudio"

[UninstallDelete]
; like Remove on the Mac: the studio's tools, sign-ins, keys and settings go; finished videos (in Videos) stay
Type: filesandordirs; Name: "{%USERPROFILE}\.grit-film-studio"
Type: filesandordirs; Name: "{app}"

[Code]
// Stop a studio that is running from this folder before its files are replaced.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\python\python.exe')) and FileExists(ExpandConstant('{app}\studio\app.py')) then
    Exec(ExpandConstant('{app}\python\python.exe'), '"' + ExpandConstant('{app}\studio\app.py') + '" --stop', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
