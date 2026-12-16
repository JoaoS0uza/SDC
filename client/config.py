# ============================================================
#  client/config.py
#  Configurações centralizadas do cliente SNF Compras.
# ============================================================

import os
from typing import Final

# Pasta padrão de destino para cópias de pedidos selecionados.
# Centralizado para evitar duplicação entre módulos de UI.
DEFAULT_DEST_DIR: Final[str] = (
    r"Z:\PURCHASES\001 - PURCHASE ORDERS"
    r"\App - Consulta de PCs recentes\Resultado"
)

# Diretório base para dados do cliente (cache, fila, configurações).
LOCAL_APP_DIR: Final[str] = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "SNF_ConsultaPCs",
    "Client",
)

# Caminho para o arquivo de configurações do servidor na rede.
SERVER_CONFIG_PATH: Final[str] = (
    r"Z:\PURCHASES\001 - PURCHASE ORDERS\App\server_config.json"
)

# URL padrão do servidor quando a descoberta automática falha.
DEFAULT_SERVER_URL: Final[str] = "http://localhost:8000"