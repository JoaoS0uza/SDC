; ============================================================
;  installer/snf_server.iss
;  Instalador do SERVIDOR — SNF Compras Server
;  Instalar APENAS na máquina servidora.
;  - Cria dados em C:\ProgramData\SNF_ConsultaPCs\Server
;  - Libera a porta 8000 no Firewall
;  - Agenda o servidor para iniciar com o Windows
;  Gera: installer\Output\SNF-Compras-Server-Setup.exe
; ============================================================

#define AppName "SNF Compras Server"
#define AppVersion "2.0.0"
#define AppPublisher "SNF Flopam do Brasil"
#define ExeName "SNF Compras Server.exe"

[Setup]
AppId={{C8F4B2A3-5D6E-4F7B-AC1D-2E3F4A5B6C7D}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\SNF Compras Server
DefaultGroupName=SNF Compras
OutputDir=Output
OutputBaseFilename=SNF-Compras-Server-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "..\dist\server\{#ExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Dirs]
; Dados e logs persistentes (sobrevivem a reinstalacao)
Name: "{commonappdata}\SNF_ConsultaPCs\Server\data"
Name: "{commonappdata}\SNF_ConsultaPCs\Server\logs"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#ExeName}"
Name: "{group}\Desinstalar {#AppName}"; Filename: "{uninstallexe}"

[Run]
; Libera a porta 8000 no Firewall do Windows
Filename: "netsh"; Parameters: "advfirewall firewall add rule name=""SNF Compras Server 8000"" dir=in action=allow protocol=TCP localport=8000"; Flags: runhidden
; Agenda inicialização automática com o Windows (ao logon, sem janela de login)
Filename: "schtasks"; Parameters: "/Create /F /TN ""SNF Compras Server"" /TR ""\""{app}\{#ExeName}\"""" /SC ONLOGON /RL HIGHEST"; Flags: runhidden
; Inicia imediatamente após a instalação
Filename: "schtasks"; Parameters: "/Run /TN ""SNF Compras Server"""; Flags: runhidden postinstall

[UninstallRun]
Filename: "schtasks"; Parameters: "/End /TN ""SNF Compras Server"""; Flags: runhidden; RunOnceId: "StopTask"
Filename: "schtasks"; Parameters: "/Delete /F /TN ""SNF Compras Server"""; Flags: runhidden; RunOnceId: "DelTask"
Filename: "netsh"; Parameters: "advfirewall firewall delete rule name=""SNF Compras Server 8000"""; Flags: runhidden; RunOnceId: "DelFirewall"

[UninstallDelete]
; NÃO apaga {commonappdata}\SNF_ConsultaPCs\Server\data — preserva o banco
Type: filesandordirs; Name: "{commonappdata}\SNF_ConsultaPCs\Server\logs"
