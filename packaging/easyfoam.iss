; Inno Setup 6 script for the installer of EasyFOAM for Windows.
; It is run by packaging/build.py, which passes the version, the folder with the built program, where the
; installer goes and the icon:  ISCC /DAppVersion=0.16.1 /DSourceDir=... /DOutputDir=... /DIconFile=... easyfoam.iss

#ifndef AppVersion
  #error AppVersion is not given: build with  python packaging/build.py
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\EasyFOAM"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif
#ifndef IconFile
  #define IconFile "..\build\package\easyfoam.ico"
#endif

[Setup]
; the same AppId in every version, so that a new one replaces the old one instead of standing beside it
AppId={{1E611283-01F1-4070-A71F-5DBC35BBD2EE}
AppName=EasyFOAM
AppVersion={#AppVersion}
AppVerName=EasyFOAM {#AppVersion}
AppPublisher=The EasyFOAM project
AppPublisherURL=https://github.com/adilch/EasyFOAM
AppSupportURL=https://github.com/adilch/EasyFOAM/issues
AppUpdatesURL=https://github.com/adilch/EasyFOAM/releases
VersionInfoVersion={#AppVersion}
VersionInfoDescription=EasyFOAM setup
DefaultDirName={autopf}\EasyFOAM
DisableProgramGroupPage=yes
DisableWelcomePage=no
; no administrator rights are needed: it installs for the person who runs it, unless they choose "for all users"
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutputDir}
OutputBaseFilename=EasyFOAM-{#AppVersion}-setup
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\EasyFOAM.exe
UninstallDisplayName=EasyFOAM {#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; an EasyFOAM that is running is asked to close before its files are replaced
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
WelcomeLabel2=This installs [name/ver]: the window in which a flow case is drawn, meshed, run and looked at.%n%nThe calculations are done by OpenFOAM, which is installed apart, on Windows inside Linux (WSL). EasyFOAM checks for it when it starts and says what to type if it is missing.%n%nInstalling EasyFOAM itself needs no administrator rights.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; the libraries of an older version: none of them is left beside those of the new one
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licenses"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\EasyFOAM"; Filename: "{app}\EasyFOAM.exe"; Comment: "Draw, mesh, run and look at flow cases with OpenFOAM"
Name: "{autodesktop}\EasyFOAM"; Filename: "{app}\EasyFOAM.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\EasyFOAM.exe"; Description: "Start EasyFOAM (it checks whether OpenFOAM is there)"; Flags: nowait postinstall skipifsilent
