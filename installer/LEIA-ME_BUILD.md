# Build e Instaladores — SNF Compras

Guia para gerar os instaladores finais (estilo Spotify/Chrome: um `setup.exe`
que instala tudo, cria pastas, atalhos e desinstalador).

## Pré-requisitos (uma vez, na sua máquina Windows)

1. **Python 3.11+** instalado (marcar "Add to PATH" na instalação).
2. **Inno Setup 6** — https://jrsoftware.org/isinfo.php (gratuito).

## Passo 1 — Gerar os executáveis

Na raiz do projeto, execute:

```
build\build.bat
```

O script já embute automaticamente no cliente:
- `client\assets\` (logos do cabeçalho, ícone e "Sobre");
- `client\update_public_key.pem` (chave pública que verifica as
  atualizações assinadas).

Sem esses `--add-data` (já incluídos no script), o .exe abriria sem as
logos e sem conseguir verificar atualizações.

## Canal de atualizações (Publisher)

O projeto inclui um terceiro aplicativo, o **SDC Publisher**, usado só por
você para publicar correções e novidades direto para os clientes:

1. **Gerar o Publisher** (na sua máquina): `publisher\build\build_publisher.bat`
   → cria `dist\SDC-Publisher.exe`.
2. **Chave privada**: fica em `publisher\keys\update_private_key.pem`.
   **NUNCA** distribua esse arquivo nem o Publisher para os usuários —
   quem tiver a chave privada pode assinar atualizações.
3. **Publicar**: abra o Publisher, informe a URL do servidor e a senha de
   administrador, selecione o `SNF-Compras-Client-Setup.exe` gerado no
   Passo 2, preencha versão e notas, e clique em **Assinar e Publicar**.
4. **Nos clientes**: o app verifica automaticamente a cada 6 horas (e 15 s
   após abrir). Ao encontrar versão nova, mostra diálogo com as notas,
   baixa o instalador, **verifica SHA256 + assinatura Ed25519** e só então
   executa. Atualizações marcadas como obrigatórias não podem ser adiadas.
5. **Acompanhar**: a aba "Situação" do Publisher mostra a versão publicada
   e os relatórios dos clientes (baixou, instalou, falhou, recusou).

Segurança do canal:
- metadados assinados com Ed25519; o servidor só aceita a chave pública
  fixada na primeira publicação (*key pinning*);
- servidor rejeita versões menores/iguais à publicada (anti-downgrade);
- cliente baixa para `.part`, verifica hash e assinatura antes de executar;
- publicar/retrair exige role admin + senha de administrador.

Isso cria:
- `dist\client\SNF Compras.exe` (aplicativo gráfico)
- `dist\server\SNF Compras Server.exe` (servidor com console de logs)

## Passo 2 — Gerar os instaladores

1. Abra o Inno Setup.
2. Abra `installer\snf_server.iss` → menu **Build → Compile** → gera
   `installer\Output\SNF-Compras-Server-Setup.exe`.
3. Abra `installer\snf_client.iss` → **Compile** → gera
   `installer\Output\SNF-Compras-Client-Setup.exe`.

### Versões sem administrador (por usuário)

Para máquinas em que ninguém tem senha de admin:

- `installer\snf_server_user.iss` → servidor instalado em
  `%LocalAppData%\Programs`, agenda tarefa no usuário atual e **não cria
  regra de firewall** (a TI libera a porta 8000 uma vez, se necessário).
- `installer\snf_client_user.iss` → cliente instalado em
  `%LocalAppData%\Programs`; as **atualizações automáticas rodam sem
  pedir UAC** (recomendado para os usuários).

Cenário ideal: TI instala o servidor **uma vez** com a versão admin
(`snf_server.iss` — já cria firewall + Program Files), e os usuários
usam `snf_client_user.iss`, que se instala e se atualiza sozinho.

## Passo 3 — Distribuir

- **Sua máquina (servidora)**: rode `SNF-Compras-Server-Setup.exe` como
  administrador. O instalador:
  - instala em `C:\Program Files\SNF Compras Server`;
  - cria `C:\ProgramData\SNF_ConsultaPCs\Server\data` e `logs`;
  - libera a porta **8000** no Firewall;
  - agenda o servidor para **iniciar com o Windows** (Tarefa Agendada);
  - inicia o servidor imediatamente.
- **Máquinas dos usuários**: rode `SNF-Compras-Client-Setup.exe`. Cria
  atalho na área de trabalho e no menu Iniciar.

## Configuração do client

Na primeira execução, o usuário aponta o endereço do servidor
(sua máquina) na tela de configuração do app — ex.:
`http://SEU_HOSTNAME:8000` ou `http://192.168.x.x:8000`.
O app também tenta descobrir automaticamente via
`Z:\PURCHASES\...\server_config.json` (comportamento já existente).

## Notas

- Desinstalar o servidor **não apaga o banco de dados**
  (`ProgramData\...\data` é preservado; só os logs são removidos).
- Para atualizar: rode o build novamente e reinstale por cima —
  o Inno Setup substitui o executável mantendo dados e configurações.
- Antivirus/Defender podem sinalizar executáveis PyInstaller novos
  (falso positivo comum). Se acontecer, adicione exceção ou assine o
  executável com certificado de código.
