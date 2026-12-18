#ifndef SourceDir
  #error SourceDir must identify the self-contained release build
#endif
#ifndef OutputDir
  #error OutputDir must identify the installer artifact directory
#endif
#ifndef AppVersion
  #error AppVersion is required
#endif

[Setup]
; Separate identity from the existing Python Arrow Annotate to allow coexistence.
AppId={{7BB1A221-B34F-4923-BBE2-AF8C1FCFF221}
AppName=Arrow Annotate Native
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\ArrowAnnotateNative
DefaultGroupName=Arrow Annotate Native
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.22000
OutputDir={#OutputDir}
OutputBaseFilename=Arrow-Annotate-Native-Setup-x64
UninstallDisplayIcon={app}\ArrowAnnotate.Windows.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Arrow Annotate Native"; Filename: "{app}\ArrowAnnotate.Windows.exe"

; Capture history is deliberately outside {app} and is not removed on uninstall.
