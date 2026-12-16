# SDC — Sistema Definitivo de Compras v2.0.0

Sistema cliente/servidor para consulta, indexação e follow-up de pedidos de compra da **SNF Flopam do Brasil**. Substitui controles manuais e planilhas paralelas por uma aplicação desktop com busca instantânea (FTS5), gestão de tratativas integrada ao SharePoint e **canal de atualizações automáticas assinadas digitalmente**.

---

## Visão Geral

| | |
|---|---|
| **Versão** | 2.0.0 |
| **Plataforma** | Windows (servidor + clientes) |
| **Arquitetura** | Cliente/Servidor (FastAPI + PyQt6) + Publisher |
| **Banco de dados** | SQLite + FTS5 + WAL |
| **Atualizações** | Canal próprio com assinatura Ed25519 + SHA-256 |
| **Licença** | Uso interno SNF Flopam do Brasil |

---

## Arquitetura

```
+------------------+        +---------------------------+        +------------------+
|     CLIENTES     |        |         SERVIDOR          |        |    PUBLISHER     |
|  (PyQt6)         |  HTTP  |  (FastAPI + SQLite)       |<-------|  (sua máquina)   |
|  - Consulta PCs  |<------>|  - Indexação FTS5         | assina |  - assina e      |
|  - Follow-up     |  8000  |  - Watchdog pastas Z:     |        |    publica       |
|  - Cache offline |        |  - Sync SharePoint        |        |    atualizações  |
|  - Auto-update   |        |  - Canal de updates       |        |                  |
+------------------+        +---------------------------+        +------------------+
                                      |
                              Z:\PURCHASES (leitura)
```

---

## Estrutura do Projeto

```
snf_compras/
├── server/                    # Servidor FastAPI
│   ├── main.py                # Endpoints REST + WebSocket
│   ├── config.py              # HOST, PORT, YEAR_FOLDERS, caminhos
│   ├── models.py              # Schemas Pydantic
│   ├── database.py            # SQLite + FTS5 (singleton thread-safe)
│   ├── auth.py                # Autenticação por usuário Windows
│   ├── indexer.py             # Watchdog + indexação de pastas/PDFs
│   ├── followup_sync.py       # Sync com planilha (Excel aberto / .xlsb)
│   ├── update_store.py        # Canal de atualizações (assinatura Ed25519)
│   ├── mailer.py              # Envio de e-mail via Outlook COM (feedback)
│   └── requirements.txt
│
├── client/                    # Aplicativo desktop PyQt6
│   ├── main.py                # Entry point
│   ├── api_client.py          # Cliente HTTP (httpx) + fallback offline
│   ├── updater.py             # Verificação/download/instalação de updates
│   ├── update_public_key.pem  # Chave pública (verifica assinaturas)
│   ├── database.py            # SQLite local (fila + cache)
│   ├── outlook_search.py      # Busca nativa no Outlook via COM
│   ├── ui_main.py             # Janela principal (temas, abas, status)
│   ├── ui_consulta.py         # Aba Consulta de Pedidos
│   ├── ui_followup.py         # Aba Follow-up (tratativas, histórico)
│   ├── ui_config.py           # Aba Configurações (4 páginas estilo Excel)
│   ├── ui_admin.py            # Aba Admin (5 páginas)
│   ├── ui_feedback.py         # Dialogs de feedback e suporte
│   ├── config.py              # Configurações do cliente
│   └── requirements.txt
│
├── publisher/                 # App de publicação de atualizações
│   ├── publisher_app.py       # Interface gráfica
│   ├── signing.py             # Assinatura Ed25519
│   ├── keys/                  # ⚠️ CHAVE PRIVADA — nunca distribuir
│   ├── build/build_publisher.bat
│   └── requirements.txt
│
├── tests/                     # Testes automatizados (pytest)
│   ├── conftest.py            # Fixtures compartilhadas
│   ├── test_api.py            # Testes de API
│   ├── test_server.py         # Testes do servidor
│   ├── test_client.py         # Testes do cliente
│   ├── test_ui_*.py           # Testes de UI
│   ├── test_update_*.py       # Testes do canal de updates
│   ├── test_followup_sync.py  # Testes de sync SharePoint
│   └── ...
│
├── build/                     # Build dos executáveis (PyInstaller)
│   ├── build.bat              # Gera cliente + servidor
│   └── _entry_*.py            # Pontos de entrada do PyInstaller
│
├── installer/                 # Instaladores (Inno Setup)
│   ├── snf_server.iss         # Servidor com admin
│   ├── snf_server_user.iss    # Servidor sem admin
│   ├── snf_client.iss         # Cliente com admin
│   ├── snf_client_user.iss    # Cliente sem admin (recomendado)
│   └── LEIA-ME_BUILD.md       # Guia completo de build e deploy
│
├── version.py                 # __version__ = '2.0.0'
├── run.bat                    # Execução rápida em modo fonte
├── run_server.bat             # Execução do servidor
├── promover_admin.py          # Promover usuário a admin
└── pyproject.toml             # Configuração do projeto
```
