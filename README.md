<div align="center">

# SDC · Sistema Definitivo de Compras

**Consulta de pedidos, gestão de follow-up e automação de processos de suprimentos.**

SNF Flopam do Brasil · Suprimentos

![Versão](https://img.shields.io/badge/VERS%C3%83O-2.0.0-145DA0?style=for-the-badge)
![Plataforma](https://img.shields.io/badge/PLATAFORMA-Windows-0078D4?style=for-the-badge&logo=windows&logoColor=white)
![Uso interno](https://img.shields.io/badge/ACESSO-Uso%20interno-334155?style=for-the-badge)

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![PyQt6](https://img.shields.io/badge/PyQt6-41CD52?style=flat-square&logo=qt&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white)
![SharePoint](https://img.shields.io/badge/SharePoint-038387?style=flat-square&logo=microsoftsharepoint&logoColor=white)
![Ed25519](https://img.shields.io/badge/Ed25519%20%2B%20SHA--256-475569?style=flat-square)

[Visão geral](#visão-geral) · [Funcionalidades](#funcionalidades) · [Arquitetura](#arquitetura) · [Fluxos](#fluxos-operacionais) · [Segurança](#segurança) · [Instalação](#instalação-e-execução) · [Projeto](#estrutura-do-projeto)

</div>

---

## Visão geral

O **Sistema Definitivo de Compras (SDC)** é uma solução interna da SNF Flopam do Brasil desenvolvida para centralizar a consulta, a indexação e o acompanhamento de pedidos de compra.

A aplicação substitui buscas manuais em diretórios de rede e controles paralelos por uma interface desktop integrada a um servidor central. O sistema reúne pesquisa textual de pedidos, acompanhamento de tratativas, sincronização com a planilha de follow-up associada ao SharePoint e distribuição de atualizações com verificação criptográfica.

<table>
<tr>
<td width="33%" valign="top">
<h3>01 · Consultar</h3>
Busca textual com SQLite FTS5 e indexação automatizada dos arquivos de pedidos.
</td>
<td width="33%" valign="top">
<h3>02 · Acompanhar</h3>
Gestão de tratativas, histórico e integração com o controle de follow-up.
</td>
<td width="33%" valign="top">
<h3>03 · Evoluir</h3>
Canal próprio de atualização, com publicação centralizada e assinaturas digitais.
</td>
</tr>
</table>

| Especificação | Descrição |
| :--- | :--- |
| **Versão** | `2.0.0` |
| **Ambiente** | Microsoft Windows — servidor e estações clientes |
| **Arquitetura** | Cliente/servidor com módulo independente de publicação |
| **Comunicação** | HTTP REST e WebSocket; porta de referência `8000` |
| **Persistência** | SQLite, FTS5 e modo WAL |
| **Origem dos pedidos** | Diretórios de rede em `Z:\PURCHASES` |
| **Integrações** | SharePoint, Excel e Outlook |
| **Atualizações** | Canal próprio com Ed25519 e SHA-256 |
| **Licença** | Uso interno da SNF Flopam do Brasil |

## Funcionalidades

| Módulo | Recursos |
| :--- | :--- |
| **Consulta de pedidos** | Pesquisa por informações indexadas de pedidos, acesso aos registros e busca textual por FTS5. |
| **Indexação automática** | Monitoramento dos diretórios de rede com Watchdog e indexação de pastas e PDFs. |
| **Follow-up** | Registro e acompanhamento de tratativas, consulta ao histórico e sincronização com a planilha de controle. |
| **Operação offline** | Cache SQLite local e fila de operações no cliente para cenários de indisponibilidade do servidor. |
| **Integração com Outlook** | Busca nativa por COM e mecanismo de envio de feedback por e-mail. |
| **Administração** | Área administrativa dedicada, configurações e controle de usuários administrativos. |
| **Configurações** | Interface de preferências, temas e indicadores de status. |
| **Atualizações** | Verificação, download e instalação de novas versões por canal próprio. |

---

## Arquitetura

### Visão sistêmica

O SDC é dividido em três componentes independentes: o aplicativo utilizado pelos colaboradores, o servidor responsável pelo processamento e armazenamento central e o Publisher responsável por preparar e publicar atualizações.

```mermaid
flowchart LR
    subgraph USERS["Estações de trabalho"]
        direction TB
        U["Colaboradores"] --> C["SDC Client<br/>PyQt6"]
        C <--> L[("Cache e fila local<br/>SQLite")]
        C <--> O["Outlook<br/>COM"]
    end

    subgraph SERVER["Servidor central"]
        direction TB
        A["API<br/>FastAPI"]
        I["Indexador<br/>Watchdog + FTS5"]
        D[("Banco central<br/>SQLite + WAL")]
        F["Sincronização<br/>de follow-up"]
        R["Canal de<br/>atualizações"]
        A <--> D
        I --> D
        F <--> D
        A <--> F
        A --- R
    end

    subgraph SOURCES["Fontes corporativas"]
        direction TB
        Z["Diretório de rede<br/>Z: / PURCHASES"]
        S["SharePoint<br/>Planilha Excel"]
    end

    subgraph RELEASE["Publicação controlada"]
        direction TB
        P["SDC Publisher"]
        K["Chave privada<br/>Ed25519"]
        K --> P
    end

    C <-->|"REST / WebSocket<br/>Porta 8000"| A
    Z -->|"Leitura"| I
    F <-->|"Sincronização"| S
    P -->|"Pacotes assinados"| R

    classDef client fill:#EAF4FF,stroke:#3978B8,color:#153B63,stroke-width:1.5px;
    classDef backend fill:#E4F5F2,stroke:#168478,color:#114E46,stroke-width:1.5px;
    classDef storage fill:#F1F5F9,stroke:#64748B,color:#334155;
    classDef release fill:#FFF3DF,stroke:#B7791F,color:#784A0A,stroke-width:1.5px;
    class U,C,O client;
    class A,I,F,R backend;
    class L,D,Z,S storage;
    class P,K release;
```

*Diagrama lógico dos componentes. As setas representam integrações e fluxos de dados, não necessariamente conexões diretas entre módulos de código.*

### Responsabilidade dos componentes

| Componente | Responsabilidade principal | Tecnologias |
| :--- | :--- | :--- |
| **SDC Client** | Interface de consulta e follow-up, comunicação com o servidor, cache offline e atualização do aplicativo. | PyQt6, httpx, SQLite |
| **SDC Server** | API, autenticação, indexação de arquivos, persistência central, sincronização e distribuição de atualizações. | FastAPI, Pydantic, Watchdog, SQLite |
| **SDC Publisher** | Preparação, assinatura digital e publicação de versões para o canal de atualizações. | Ed25519, SHA-256 |

### Camadas tecnológicas

| Camada | Tecnologia | Finalidade |
| :--- | :--- | :--- |
| Apresentação | PyQt6 | Interface desktop nativa |
| Comunicação | FastAPI, httpx, REST, WebSocket | Integração cliente/servidor |
| Validação | Pydantic | Schemas e validação de dados |
| Persistência | SQLite + WAL | Armazenamento e concorrência do banco |
| Pesquisa | SQLite FTS5 | Indexação e busca de texto completo |
| Monitoramento | Watchdog | Detecção de alterações nos diretórios |
| Integrações | Excel, SharePoint, Outlook COM | Follow-up e comunicação |
| Segurança de atualização | Ed25519 + SHA-256 | Autenticidade e integridade de pacotes |
| Distribuição | PyInstaller + Inno Setup | Executáveis e instaladores Windows |
| Qualidade | pytest | Testes automatizados |

---

## Fluxos operacionais

### 1. Indexação e consulta de pedidos

O servidor monitora o diretório corporativo de pedidos, processa os registros disponíveis e mantém o índice de pesquisa. O cliente consulta a API em vez de percorrer manualmente todas as pastas de rede a cada pesquisa.

```mermaid
flowchart TD
    A["Diretório de pedidos<br/>Z: / PURCHASES"] --> B["Monitoramento<br/>Watchdog"]
    B --> C["Processamento de<br/>pastas e PDFs"]
    C --> D[("SQLite<br/>Índice FTS5")]
    E["Usuário pesquisa<br/>um pedido"] --> F["Cliente PyQt6"]
    F --> G["API FastAPI"]
    G --> H["Consulta textual"]
    D --> H
    H --> I["Resultados"]
    I --> F
    classDef source fill:#F1F5F9,stroke:#64748B,color:#334155;
    classDef process fill:#E4F5F2,stroke:#168478,color:#114E46;
    classDef user fill:#EAF4FF,stroke:#3978B8,color:#153B63;
    class A,D source;
    class B,C,G,H,I process;
    class E,F user;
```

### 2. Follow-up e continuidade offline

O acompanhamento dos pedidos combina registros locais, comunicação com o servidor e sincronização com a planilha de follow-up. Quando a comunicação está indisponível, o cliente dispõe de cache e fila local; o comportamento de reenvio e resolução de conflitos depende das regras implementadas.

```mermaid
flowchart TD
    A["Consultar pedido ou<br/>registrar tratativa"] --> B{"Servidor<br/>disponível?"}
    B -->|"Sim"| C["Comunicação com a API"]
    C --> D[("Banco central")]
    D <-->|"Sincronização"| E["Excel / SharePoint"]
    B -->|"Não"| F["Operação offline<br/>Cache e fila local"]
    F -.->|"Retorno da conexão"| G["Sincronização de pendências<br/>conforme regras do cliente"]
    G --> C
    classDef online fill:#E4F5F2,stroke:#168478,color:#114E46;
    classDef offline fill:#FFF3DF,stroke:#B7791F,color:#784A0A;
    classDef neutral fill:#EAF4FF,stroke:#3978B8,color:#153B63;
    class C,D,E online;
    class F,G offline;
    class A,B neutral;
```

A integração de follow-up é descrita neste repositório como sincronização com planilha Excel (`.xlsb` ou Excel aberto) associada ao SharePoint. O diagrama não pressupõe acesso direto pela API do Microsoft Graph.

### 3. Publicação e atualização do aplicativo

O Publisher é separado dos clientes e concentra a operação de publicação. A chave privada é mantida no ambiente de publicação; o cliente utiliza a chave pública para validar assinaturas.

```mermaid
sequenceDiagram
    autonumber
    participant P as SDC Publisher
    participant S as Canal no servidor
    participant C as SDC Client
    P->>P: Preparar pacote e calcular SHA-256
    P->>P: Assinar dados da atualização com Ed25519
    P->>S: Publicar versão e dados de verificação
    C->>S: Verificar disponibilidade de versão
    S-->>C: Informações da atualização
    C->>S: Solicitar pacote
    S-->>C: Enviar pacote
    C->>C: Verificar assinatura e integridade
    alt Verificações válidas
        C->>C: Prosseguir com a instalação
    else Falha na validação
        C->>C: Rejeitar a atualização
    end
```

*Fluxo lógico esperado do canal assinado. A ordem exata das validações e o tratamento de falhas devem ser confirmados na implementação de `updater.py` e `update_store.py`.*

---

## Segurança

O SDC utiliza mecanismos distintos para controle de acesso, proteção da operação de publicação e validação criptográfica de atualizações.

| Mecanismo | Finalidade |
| :--- | :--- |
| **Autenticação por usuário Windows** | Identificação do usuário no contexto do sistema. Implementada no módulo `server/auth.py`, conforme a estrutura informada. |
| **Área administrativa** | Separação das funções administrativas das funções de consulta e acompanhamento. |
| **Ed25519** | Verificar a autenticidade dos dados assinados no canal de atualização. |
| **SHA-256** | Verificar a integridade do pacote distribuído. |
| **Chave pública no cliente** | Permitir a verificação das assinaturas sem disponibilizar a chave privada. |
| **Leitura do diretório de pedidos** | Indexação dos arquivos corporativos a partir da origem de rede. |

> [!CAUTION]
> A chave privada de assinatura deve permanecer exclusivamente no ambiente autorizado de publicação. Não deve ser incluída em instaladores, executáveis distribuídos, repositórios Git ou pacotes de atualização. O diretório `publisher/keys/` deve ter acesso restrito; apenas a chave pública é distribuída aos clientes.

> [!IMPORTANT]
> A assinatura de atualizações não substitui a proteção do tráfego da API. A arquitetura informada utiliza HTTP na porta `8000`; para implantação corporativa, recomenda-se avaliar HTTPS/TLS, regras de firewall, autorização no servidor, proteção de dados locais e gerenciamento de chaves. A descrição não pressupõe que essas medidas adicionais já estejam implantadas.

---

## Instalação e execução

O projeto oferece execução em modo fonte, geração de executáveis e instaladores Windows. Antes de implantar, consulte o [guia de build e deploy](installer/LEIA-ME_BUILD.md) e ajuste os parâmetros do ambiente em `server/config.py` e `client/config.py`.

### Requisitos de ambiente

- Windows nas estações clientes e no servidor.
- Acesso de leitura do servidor à origem de pedidos em `Z:\PURCHASES`.
- Comunicação entre as estações e o servidor na porta configurada.
- Acesso autorizado à planilha de follow-up e ao ambiente Excel/SharePoint.
- Excel e/ou Outlook desktop compatíveis com COM nos ambientes que utilizam as integrações correspondentes.
- Python e dependências do respectivo componente para execução em modo fonte ou geração de builds.

### Execução em modo fonte

A partir da raiz do repositório, após preparar o ambiente e suas dependências, utilize os scripts disponibilizados pelo projeto:

```bat
run_server.bat
```

```bat
run.bat
```

| Script | Finalidade |
| :--- | :--- |
| `run_server.bat` | Inicialização do servidor |
| `run.bat` | Execução rápida em modo fonte |
| `build/build.bat` | Geração dos executáveis do cliente e do servidor |
| `publisher/build/build_publisher.bat` | Build do Publisher |
| `promover_admin.py` | Promoção de usuário para o perfil administrativo por responsável autorizado |

### Distribuição Windows

| Instalador Inno Setup | Componente | Modalidade |
| :--- | :--- | :--- |
| `snf_server.iss` | Servidor | Com privilégios administrativos |
| `snf_server_user.iss` | Servidor | Sem privilégios administrativos |
| `snf_client.iss` | Cliente | Com privilégios administrativos |
| `snf_client_user.iss` | Cliente | Sem privilégios administrativos — recomendada para estações clientes |

### Topologia de implantação

```mermaid
flowchart LR
    subgraph HOST["Host do servidor"]
        S["SDC Server"]
        D[("SQLite central")]
        S <--> D
    end
    subgraph NET["Rede corporativa"]
        C1["Estação cliente 01"]
        C2["Estação cliente 02"]
        C3["Outras estações"]
    end
    C1 <-->|"API"| S
    C2 <-->|"API"| S
    C3 <-->|"API"| S
    Z["Compartilhamento de pedidos"] -->|"Leitura"| S
    P["Estação de publicação<br/>SDC Publisher"] -->|"Atualizações assinadas"| S
    classDef host fill:#E4F5F2,stroke:#168478,color:#114E46;
    classDef client fill:#EAF4FF,stroke:#3978B8,color:#153B63;
    classDef release fill:#FFF3DF,stroke:#B7791F,color:#784A0A;
    class S,D host;
    class C1,C2,C3 client;
    class P release;
```

---

## Estrutura do projeto

O repositório separa os componentes executáveis, os testes e os recursos necessários para distribuição.

<details open>
<summary><strong>Servidor e cliente</strong></summary>

```text
snf_compras/
├── server/
│   ├── main.py                # API REST e WebSocket
│   ├── config.py              # Configuração de host, porta e diretórios
│   ├── models.py              # Schemas Pydantic
│   ├── database.py            # SQLite + FTS5 (singleton thread-safe)
│   ├── auth.py                # Autenticação por usuário Windows
│   ├── indexer.py             # Monitoramento e indexação de pastas/PDFs
│   ├── followup_sync.py       # Sincronização com planilha Excel / .xlsb
│   ├── update_store.py        # Canal de atualizações assinadas
│   ├── mailer.py              # Feedback por Outlook COM
│   └── requirements.txt
│
└── client/
    ├── main.py                # Ponto de entrada do aplicativo
    ├── api_client.py          # Cliente HTTP e fallback offline
    ├── updater.py             # Verificação e instalação de atualizações
    ├── update_public_key.pem  # Chave pública de verificação
    ├── database.py            # Cache e fila local SQLite
    ├── outlook_search.py      # Busca nativa no Outlook
    ├── ui_main.py             # Janela principal, temas e status
    ├── ui_consulta.py         # Consulta de pedidos
    ├── ui_followup.py         # Tratativas e histórico
    ├── ui_config.py           # Configurações (4 páginas)
    ├── ui_admin.py            # Administração (5 páginas)
    ├── ui_feedback.py         # Feedback e suporte
    ├── config.py              # Configuração do cliente
    └── requirements.txt
```

</details>

<details>
<summary><strong>Publisher e testes automatizados</strong></summary>

```text
snf_compras/
├── publisher/
│   ├── publisher_app.py       # Interface de publicação
│   ├── signing.py             # Assinatura Ed25519
│   ├── keys/                  # Material privado — acesso restrito
│   ├── build/
│   │   └── build_publisher.bat
│   └── requirements.txt
│
└── tests/
    ├── conftest.py            # Fixtures compartilhadas
    ├── test_api.py            # Testes da API
    ├── test_server.py         # Testes do servidor
    ├── test_client.py         # Testes do cliente
    ├── test_ui_*.py           # Testes da interface
    ├── test_update_*.py       # Testes do canal de atualizações
    ├── test_followup_sync.py  # Testes da sincronização
    └── ...
```

</details>

<details>
<summary><strong>Build, instaladores e arquivos da raiz</strong></summary>

```text
snf_compras/
├── build/
│   ├── build.bat              # Build do cliente e do servidor
│   └── _entry_*.py            # Pontos de entrada do PyInstaller
│
├── installer/
│   ├── snf_server.iss         # Instalador do servidor com admin
│   ├── snf_server_user.iss    # Instalador do servidor sem admin
│   ├── snf_client.iss         # Instalador do cliente com admin
│   ├── snf_client_user.iss    # Instalador do cliente sem admin
│   └── LEIA-ME_BUILD.md       # Guia de build e deploy
│
├── version.py                 # __version__ = '2.0.0'
├── run.bat                    # Execução rápida em modo fonte
├── run_server.bat             # Inicialização do servidor
├── promover_admin.py          # Promoção de usuário a administrador
├── pyproject.toml             # Configuração do projeto
└── README.md                  # Documentação principal
```

</details>

---

## Testes e qualidade

O projeto mantém uma suíte de testes automatizados baseada em `pytest`, organizada por componente e responsabilidade.

| Área | Arquivos de referência |
| :--- | :--- |
| API e servidor | `test_api.py`, `test_server.py` |
| Cliente desktop | `test_client.py`, `test_ui_*.py` |
| Atualizações | `test_update_*.py` |
| Follow-up | `test_followup_sync.py` |
| Fixtures | `conftest.py` |

Com as dependências e o ambiente de testes preparados, a suíte pode ser executada a partir da raiz:

```bash
python -m pytest tests/
```

Não há métricas de cobertura ou resultados de execução publicados neste README.

## Documentação e manutenção

| Recurso | Referência |
| :--- | :--- |
| Build e implantação | [LEIA-ME_BUILD.md](installer/LEIA-ME_BUILD.md) |
| Parâmetros do servidor | [server/config.py](server/config.py) |
| Parâmetros do cliente | [client/config.py](client/config.py) |
| Versão do projeto | [version.py](version.py) |
| Configuração do projeto | [pyproject.toml](pyproject.toml) |

**Desenvolvimento e manutenção:** João Souza — Suprimentos.

## Licença e uso

Software destinado ao uso interno da **SNF Flopam do Brasil**. O acesso ao código-fonte, a distribuição de executáveis e a publicação de novas versões devem seguir as autorizações e políticas internas aplicáveis.

---

<div align="center">

**SDC · Sistema Definitivo de Compras**

SNF Flopam do Brasil | Suprimentos

*Centralização de informações · Eficiência operacional · Evolução contínua*

`v2.0.0`

</div>
