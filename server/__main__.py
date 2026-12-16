# ============================================================
#  server/__main__.py
#  Ponto de entrada do servidor empacotado (ou manual):
#      python -m server
#  Sobe o uvicorn sem --reload (modo producao/executável).
# ============================================================

import uvicorn

from .config import HOST, PORT


def main() -> None:
    """Inicia o servidor FastAPI em modo producao."""
    uvicorn.run(
        "server.main:app",
        host=HOST,
        port=PORT,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
