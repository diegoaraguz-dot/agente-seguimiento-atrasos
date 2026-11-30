"""Memoria del agente.

- Corto plazo: AsyncSqliteSaver (checkpointer). Guarda el estado del grafo después de cada
  nodo, por hilo (thread_id). Si el proceso se reinicia, el hilo se retoma donde quedó,
  incluso a mitad de una aprobación pendiente.
- Largo plazo: AsyncSqliteStore (store). Preferencias y compromisos por usuario, compartidos
  entre todos los hilos. Sobrevive a reinicios.

Ambos viven en estado/ (excluido de git). Borrar esa carpeta reinicia toda la memoria.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.store.sqlite.aio import AsyncSqliteStore

from .config import Config


@asynccontextmanager
async def abrir_memoria(config: Config):
    config.ruta_bd.parent.mkdir(parents=True, exist_ok=True)
    ruta_store = config.ruta_bd.with_name("memoria_largo_plazo.sqlite")
    async with AsyncSqliteSaver.from_conn_string(str(config.ruta_bd)) as checkpointer, \
            AsyncSqliteStore.from_conn_string(str(ruta_store)) as store:
        await checkpointer.setup()
        await store.setup()
        yield checkpointer, store
