[Setup]
AppId=WebvoxModerno
AppName=Webvox
AppVersion=7.0
DefaultDirName={localappdata}\Programs\Webvox
DefaultGroupName=Webvox
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
ArchitecturesAllowed=x86compatible
UninstallDisplayIcon={app}\Webvox.exe
OutputBaseFilename=Webvox-Setup
Compression=lzma2/normal
SolidCompression=yes

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "{#SourceRoot}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Webvox"; Filename: "{app}\Webvox.exe"; WorkingDir: "{userdocs}"

[InstallDelete]
Type: files; Name: "{app}\Webvox com Google.exe"
Type: files; Name: "{autoprograms}\Webvox com Google.lnk"
Type: files; Name: "{autoprograms}\Webvox com sessão salva.lnk"
Type: files; Name: "{autoprograms}\Preparar conta Google no Webvox.lnk"

[Run]
Filename: "{app}\Webvox.exe"; Description: "Abrir o Webvox"; WorkingDir: "{userdocs}"; Flags: nowait postinstall skipifsilent
