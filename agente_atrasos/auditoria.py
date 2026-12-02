"""Log de auditoría estructurado (JSON Lines) en salida/auditoria.jsonl.

Registra QUÉ pasó (evento, herramienta, estado, duración, decisión, latencia) pero no el texto de
los prompts ni el contenido de los correos: así el log se puede revisar o compartir sin exponer datos.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def ruta_auditoria() -> Path:
    base = Path(os.getenv("RUTA_SALIDA") or "salida")
    base = base if base.is_absolute() else RAIZ / base
    return base / "auditoria.jsonl"


def auditar(evento: str, **datos) -> None:
    ruta = ruta_auditoria()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    registro = {"ts": datetime.now().isoformat(timespec="milliseconds"), "evento": evento, **datos}
    with open(ruta, "a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False, default=str) + "\n")
