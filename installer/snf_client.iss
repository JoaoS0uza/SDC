; ============================================================
;  installer/snf_client.iss
;  Instalador do CLIENTE — SNF Compras
;  Compile com Inno Setup 6 (https://jrsoftware.org/isinfo.php)
;  Gera: installer\Output\SNF-Compras-Client-Setup.exe
; ============================================================

#define AppName "SNF Compras"
#define AppVersion "2.0.0"
#define AppPublisher "SNF Flopam do Brasil"

[Setup]
AppId={{B7E3A1F2-4C5D-4E6A-9B0C-1D2E3F4A5B6C}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\SNF Compras
DefaultGroupName={#AppName}
OutputDir=Output
OutputBaseFilename=SNF-Compras-Client-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
UninstallDisplayIcon={app}\SNF Compras.exe

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "..\dist\client\SNF Compras.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\SNF Compras.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\SNF Compras.exe"; Tasks: desktopicon
Name: "{group}\Desinstalar {#AppName}"; Filename: "{uninstallexe}"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"; GroupDescription: "Atalhos:"

[Run]
Filename: "{app}\SNF Compras.exe"; Description: "Abrir {#AppName} agora"; Flags: nowait postinstall skipifsilent
