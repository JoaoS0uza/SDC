; ============================================================
;  installer/snf_server_user.iss
;  Instalador do SERVIDOR — versão SEM administrador (por usuário)
;
;  Diferenças em relação ao snf_server.iss:
;  - Instala em %LocalAppData%\Programs (não pede UAC)
;  - Tarefa agendada do próprio usuário (sem /RL HIGHEST)
;  - NÃO cria regra de Firewall (exige admin) — ver notas abaixo
;
;  Gera: installer\Output\SNF-Compras-Server-User-Setup.exe
; ============================================================

#define AppName "SNF Compras Server"
#define AppVersion "2.0.0"
#define AppPublisher "SNF Flopam do Brasil"
#define ExeName "SNF Compras Server.exe"

[Setup]
; AppId diferente da versão admin — podem coexistir sem conflito
AppId={{D9A5C3B4-6E7F-4A8B-BD2E-3F4A5B6C7D8E}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\SNF Compras Server
DefaultGroupName=SNF Compras
OutputDir=Output
OutputBaseFilename=SNF-Compras-Server-User-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "..\dist\server\{#ExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Dirs]
; Dados e logs persistentes (ProgramData permite criar pasta sem admin;
; quem cria é dono da subpasta)
Name: "{commonappdata}\SNF_ConsultaPCs\Server\data"
Name: "{commonappdata}\SNF_ConsultaPCs\Server\logs"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#ExeName}"
Name: "{group}\Desinstalar {#AppName}"; Filename: "{uninstallexe}"

[Run]
; Agenda inicialização automática no logon do usuário atual
; (tarefa do próprio usuário — não exige admin)
Filename: "schtasks"; Parameters: "/Create /F /TN ""SNF Compras Server"" /TR ""\""{app}\{#ExeName}\"""" /SC ONLOGON"; Flags: runhidden
; Inicia imediatamente após a instalação
Filename: "schtasks"; Parameters: "/Run /TN ""SNF Compras Server"""; Flags: runhidden postinstall

[UninstallRun]
Filename: "schtasks"; Parameters: "/End /TN ""SNF Compras Server"""; Flags: runhidden; RunOnceId: "StopTask"
Filename: "schtasks"; Parameters: "/Delete /F /TN ""SNF Compras Server"""; Flags: runhidden; RunOnceId: "DelTask"

[UninstallDelete]
; NÃO apaga {commonappdata}\SNF_ConsultaPCs\Server\data — preserva o banco
Type: filesandordirs; Name: "{commonappdata}\SNF_ConsultaPCs\Server\logs"

[Messages]
; Aviso sobre o firewall ao final da instalação
FinishedLabel=Instalação concluída!%n%nATENÇÃO: esta versão não cria a regra de Firewall (exige admin).%nSe os clientes não conseguirem conectar, peça à TI para liberar a porta 8000 TCP:%n%nnetsh advfirewall firewall add rule name="SNF Compras Server 8000" dir=in action=allow protocol=TCP localport=8000
