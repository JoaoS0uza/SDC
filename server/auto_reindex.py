# ============================================================
#  server/auto_reindex.py
#  Agendador da varredura incremental de indexação.
#
#  Roda todos os dias nos horários de SCHEDULED_REINDEX_TIMES
#  (padrão: 00:00 e 12:00) e executa OrderIndexer.scan_incremental()
#  numa thread separada — a API nunca trava.
#
#  Se o servidor estiver desligado num horário marcado, a execução
#  simplesmente não acontece; a próxima ocorre no próximo horário.
# ============================================================
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Sequence

from .config import SCHEDULED_REINDEX_TIMES
from .indexer import index_manager

logger = logging.getLogger(__name__)


def next_run_time(now: datetime, times: Sequence[str]) -> datetime:
    """Calcula o próximo horário de execução dentre os agendados.

    Args:
        now: Instância de referência (normalmente ``datetime.now()``).
        times: Horários no formato "HH:MM". Ex.: ``("00:00", "12:00")``.

    Returns:
        O próximo ``datetime`` futuro correspondente a um dos horários.
        Se ``now`` for exatamente um horário agendado, retorna o slot
        SEGUINTE (evita executar duas vezes no mesmo instante).
    """
    slots = sorted(
        (int(t.split(":")[0]), int(t.split(":")[1])) for t in times
    )
    for hour, minute in slots:
        candidate = now.replace(hour=hour, minute=minute,
                                second=0, microsecond=0)
        if candidate > now:
            return candidate
    first_hour, first_minute = slots[0]
    nxt = now.replace(hour=first_hour, minute=first_minute,
                      second=0, microsecond=0)
    return nxt + timedelta(days=1)


async def _scheduler_loop() -> None:
    """Loop do agendador: dorme até o próximo horário e executa."""
    while True:
        now = datetime.now()
        target = next_run_time(now, SCHEDULED_REINDEX_TIMES)
        wait_seconds = (target - now).total_seconds()
        logger.info(
            f"[AUTO] Próxima varredura incremental em "
            f"{wait_seconds / 3600:.1f}h ({target.strftime('%H:%M')})"
        )
        await asyncio.sleep(wait_seconds)
        try:
            result = await asyncio.to_thread(index_manager.scan_incremental)
            logger.info(f"[AUTO] Varredura concluída: {result}")
        except Exception as e:
            logger.error(f"[AUTO] Erro na varredura: {e}", exc_info=True)


def start_scheduler() -> None:
    """Inicia o agendador da varredura incremental.

    Deve ser chamado dentro do lifespan do servidor (há event loop
    rodando — ``asyncio.create_task`` exige isso).
    """
    asyncio.create_task(_scheduler_loop())
    logger.info(
        f"[AUTO] Agendador iniciado. Horários: "
        f"{', '.join(SCHEDULED_REINDEX_TIMES)}"
    )
