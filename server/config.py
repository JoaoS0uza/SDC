# ============================================================
#  config.py
#  Configuracoes do Servidor SNF Compras
# ============================================================

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Caminho base do servidor.
# Empacotado (PyInstaller): dados e logs em ProgramData, gravavel sem
# admin e persistente entre atualizacoes do app.
# Em desenvolvimento: pastas locais ao lado do codigo, como antes.
if getattr(sys, "frozen", False):
    BASE_DIR = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "SNF_ConsultaPCs" / "Server"
else:
    BASE_DIR = Path(__file__).parent.parent.resolve()
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"

# Garante que as pastas existam
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

# Banco de dados SQLite (local no servidor, disco C:)
DB_PATH = str(DATA_DIR / "po_storage.db")

# Configuracoes de rede
HOST = "0.0.0.0"  # Escuta em todas as interfaces
PORT = 8000

# Origens permitidas (CORS) - rede interna
# Em producao, ajuste para a subnet da sua empresa (ex: "http://192.168.1.*")
ALLOWED_ORIGINS = ["*"]  # Permite qualquer origem na rede interna

# Diretório mãe das pastas de ano. As pastas são descobertas dinamicamente
# por server.indexer.discover_year_folders() — qualquer pasta seguindo o
# padrão "PURCHASE ORDER NNNN" entra automaticamente (2027, 2028...),
# sem mudança de configuração. Usa barras normais (/) — funciona melhor.
BASE_ORDERS_DIR = "Z:/PURCHASES/001 - PURCHASE ORDERS"

# Horários da varredura incremental automática (todos os dias).
# Substitui o antigo REINDEX_INTERVAL, que nunca chegou a ser implementado.
SCHEDULED_REINDEX_TIMES = ("00:00", "12:00")

# Data de corte do follow-up: linhas anteriores no Excel são descartadas
# no sync. Editável por variável de ambiente, sem mudança de código.
FOLLOWUP_CUTOFF_DATE = os.environ.get("SDC_FOLLOWUP_CUTOFF", "2025-06-01")

# Portal de tratativas por setor — autenticação contra o AD (simple bind)
AD_SERVER = os.environ.get("SDC_AD_SERVER", "ldap://BR-CA-DC2.flopamdobrasil.com.br")
AD_DOMAIN = os.environ.get("SDC_AD_DOMAIN", "flopamdobrasil.com.br")

# SharePoint (para sync de follow-up)
DEFAULT_SHAREPOINT_URL = "https://snfgroup-my.sharepoint.com/personal/tmoreira_flopamdobrasil_com_br/Documents/PLANILHA DE MONITORAMENTO MONITORAMENTO SOLICITAÃ‡ÃƒO COMPRAS - 2026.xlsb"

# Caminho local do arquivo .xlsb (fallback quando SharePoint online falha)
# Ex: sincronizado pelo OneDrive na maquina do servidor
LOCAL_EXCEL_PATH = os.environ.get("SNF_EXCEL_PATH", "")

# Credenciais SharePoint (lidas de variaveis de ambiente - NUNCA hardcoded)
# Configure no sistema: [Environment]::SetEnvironmentVariable("SNF_SP_USER", "seu_email", "User")
#                        [Environment]::SetEnvironmentVariable("SNF_SP_PASS", "sua_senha", "User")
SHAREPOINT_USER = os.environ.get("SNF_SP_USER", "")
SHAREPOINT_PASS = os.environ.get("SNF_SP_PASS", "")

# Estrategia de leitura do follow-up
# "open_excel"  -> tenta ler de instancia aberta do Excel primeiro (padrao)
# "local_file"  -> le apenas do caminho local (pyxlsb)
# "sharepoint"  -> tenta download do SharePoint (REST ou Excel COM)
FOLLOWUP_STRATEGY = os.environ.get("SNF_FOLLOWUP_STRATEGY", "open_excel")

# Intervalo de reindexacao automatica (segundos)
REINDEX_INTERVAL = 3600  # 1 hora

# Limite de resultados por busca
SEARCH_LIMIT = 500


def setup_logging() -> None:
    """Configura logging do servidor: console + arquivo rotativo.

    Sem esta configuração, os logs do servidor (indexação, watchdog,
    reindexações) iam apenas para o console — que se perde quando a
    janela é fechada, deixando o sistema sem histórico diagnóstico.
    """
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return  # já configurado (evita handlers duplicados em reimport)
    root.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    file_handler = RotatingFileHandler(
        LOGS_DIR / "server.log",
        maxBytes=10 * 1024 * 1024,  # 10 MB
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)