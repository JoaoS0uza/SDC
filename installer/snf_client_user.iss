; ============================================================
;  installer/snf_client_user.iss
;  Instalador do CLIENTE — versão SEM administrador (por usuário)
;
;  Vantagens:
;  - Não pede UAC: qualquer usuário instala sozinho
;  - Atualizações automáticas pelo canal de update rodam sem
;    pedir permissão de admin
;
;  Gera: installer\Output\SNF-Compras-Client-User-Setup.exe
; ============================================================

#define AppName "SNF Compras"
#define AppVersion "2.0.0"
#define AppPublisher "SNF Flopam do Brasil"

[Setup]
; AppId diferente da versão admin — podem coexistir sem conflito
AppId={{E1B6D4C5-7F8A-4B9C-CE3F-4A5B6C7D8E9F}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\SNF Compras
DefaultGroupName={#AppName}
OutputDir=Output
OutputBaseFilename=SNF-Compras-Client-User-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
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
