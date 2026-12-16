# ============================================================
#  client/main.py
#  Ponto de entrada do aplicativo cliente SNF Compras
# ============================================================

import os
import sys
import argparse
import logging
import traceback
from pathlib import Path
from datetime import datetime

# --------------------------------------------------------------
#  CONFIGURAÇÃO DE LOGGING
# --------------------------------------------------------------

LOG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SNF_ConsultaPCs" / "Client" / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

LOG_FILE = LOG_DIR / "app.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8", mode="a"),
        logging.StreamHandler(sys.stdout),
    ],
)

logger = logging.getLogger("snf_client")


# --------------------------------------------------------------
#  TRATAMENTO DE EXCEÇÕES NÃO CAPTURADAS
# --------------------------------------------------------------

def _handle_uncaught_exception(exc_type, exc_value, exc_traceback):
    """Handler global para exceções não capturadas na thread principal."""
    if issubclass(exc_type, KeyboardInterrupt):
        # Não intercepta Ctrl+C
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return

    error_msg = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
    logger.critical("Exceção não capturada:\n%s", error_msg)

    # Tenta mostrar QMessageBox se PyQt6 estiver disponível
    try:
        from PyQt6.QtWidgets import QApplication, QMessageBox

        app = QApplication.instance() or QApplication(sys.argv)
        QMessageBox.critical(
            None,
            "Erro Critico — SDC",
            f"Ocorreu um erro inesperado e o aplicativo será encerrado.\n\n"
            f"Tipo: {exc_type.__name__}\n"
            f"Mensagem: {exc_value}\n\n"
            f"Log salvo em:\n{LOG_FILE}",
        )
    except Exception:
        pass

    sys.exit(1)


sys.excepthook = _handle_uncaught_exception


# --------------------------------------------------------------
#  DETECÇÃO DE AMBIENTE
# --------------------------------------------------------------

def _is_pyinstaller_bundle() -> bool:
    """Retorna True se rodando dentro de um bundle PyInstaller."""
    return getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")


def _get_bundle_dir() -> Path:
    """Retorna diretório base do aplicativo (bundle ou source)."""
    if _is_pyinstaller_bundle():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent


# --------------------------------------------------------------
#  CLI
# --------------------------------------------------------------

def _parse_args() -> argparse.Namespace:
    """Parseia argumentos de linha de comando."""
    parser = argparse.ArgumentParser(
        prog="snf-consulta-pcs",
        description="Cliente SNF Flopam do Brasil — Consulta de Pedidos de Compra",
    )
    parser.add_argument(
        "--server-url",
        type=str,
        default="",
        help="URL do servidor SNF (ex: http://192.168.1.100:8000)",
    )
    parser.add_argument(
        "--theme",
        type=str,
        choices=["light", "dark"],
        default="",
        help="Forca tema claro ou escuro",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Inicia em modo offline (não tenta conectar ao servidor)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__import__('client').__version__}",
    )
    return parser.parse_args()


# --------------------------------------------------------------
#  MAIN
# --------------------------------------------------------------

def main() -> int:
    """Ponto de entrada principal do aplicativo cliente."""
    args = _parse_args()

    logger.info("=" * 60)
    logger.info("SDC v%s iniciando", __import__("client").__version__)
    logger.info("Bundle: %s", _is_pyinstaller_bundle())
    logger.info("Bundle dir: %s", _get_bundle_dir())
    logger.info("Python: %s", sys.version.replace("\n", " "))
    logger.info("Plataforma: %s", sys.platform)
    logger.info("=" * 60)

    # Aplica overrides de CLI no api_client antes de iniciar a UI
    if args.server_url:
        from client.api_client import api

        api.server_url = args.server_url
        logger.info("Server URL override via CLI: %s", args.server_url)

    if args.offline:
        from client.api_client import api

        api._online = False
        api._last_check = float("inf")
        logger.info("Modo offline ativado via CLI")

    # Importa e inicia a UI
    try:
        from client.ui_main import run_app

        return run_app()
    except ImportError as exc:
        logger.error("Falha ao importar UI: %s", exc)
        print(f"\nErro: {exc}", file=sys.stderr)
        print("Verifique se PyQt6 esta instalado:  pip install PyQt6", file=sys.stderr)
        return 1
    except Exception as exc:
        logger.error("Falha ao iniciar aplicativo: %s", exc)
        raise


if __name__ == "__main__":
    sys.exit(main())