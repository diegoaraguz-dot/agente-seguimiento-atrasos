"""Estado del grafo. Se guarda solo lo necesario para decidir el siguiente paso;
los datos del Excel NO viven en el estado (se leen con la herramienta cuando hacen falta)."""
from __future__ import annotations

from typing import Annotated

from langgraph.graph import MessagesState


def sumar_uso(actual: dict[str, int] | None, nuevo: dict[str, int] | None) -> dict[str, int]:
    """Reductor: acumula cuántas veces se ejecutó cada herramienta en la sesión (hilo)."""
    total = dict(actual or {})
    for nombre, veces in (nuevo or {}).items():
        total[nombre] = total.get(nombre, 0) + veces
    return total


class EstadoAgente(MessagesState):
    # messages (heredado): historial del hilo; lo persiste el checkpointer (memoria de corto plazo)
    pasos: int                                     # llamadas al modelo en el turno actual -> condición de paro
    memoria: str                                   # recuerdos de largo plazo (store) cargados al iniciar el turno
    bloqueado: bool                                # True si el guardrail de entrada detuvo el turno
    decisiones: list[dict]                         # veredicto de guardrails/aprobación por llamada pendiente
    uso: Annotated[dict[str, int], sumar_uso]      # herramientas ejecutadas en la sesión -> límites de uso
    bloqueadas_turno: list[str]                    # firmas de llamadas ya bloqueadas en el turno -> corte de ciclos
    ejecutadas_turno: list[str]                    # firmas de llamadas ya ejecutadas en el turno (modo local)
