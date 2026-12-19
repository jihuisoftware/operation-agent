[Setup]
AppId=HermesOperationsDesktop
AppName=营运智能体
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\HermesOperations
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputBaseFilename=Operations-Agent-{#AppVersion}-Windows-x64-Setup
#ifdef Compact
Compression=lzma2/fast
SolidCompression=yes
#else
Compression=lzma2
#endif
UninstallDisplayIcon={app}\{#DesktopExe}

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\营运智能体"; Filename: "{app}\{#DesktopExe}"; WorkingDir: "{app}"
