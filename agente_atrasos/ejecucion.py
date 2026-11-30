"""Ejecuta un turno completo del agente: transmite eventos, atiende las pausas de
aprobación humana (interrupt) y devuelve un resumen que usan la CLI y las pruebas."""
from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

def silenciar_avisos_conocidos() -> None:
    """Oculta dos avisos inofensivos: el de LangSmith 'No indexed run ID' cuando responde el modelo de
    respaldo (visto en Python 3.14) y el de Gemini que ignora 'additionalProperties' del esquema MCP.
    Para verlos: MOSTRAR_AVISOS_TRAZAS=true en el .env."""
    if os.getenv("MOSTRAR_AVISOS_TRAZAS", "").lower() == "true":
        return
    logging.getLogger("langchain_core.callbacks.manager").setLevel(logging.ERROR)
    logging.getLogger("langchain_google_genai._function_utils").setLevel(logging.ERROR)


Aprobador = Callable[[dict], Awaitable[dict]]
Observador = Callable[[str, Any], None]


@dataclass
class ResultadoTurno:
    respuesta: str = ""
    bloqueado_entrada: bool = False
    propuestas: list[dict] = field(default_factory=list)       # lo que el modelo pidió
    ejecutadas: list[dict] = field(default_factory=list)       # lo que sí corrió (ok o error del servicio)
    bloqueadas: list[dict] = field(default_factory=list)       # lo que frenaron guardrails o el humano
    aprobaciones: list[dict] = field(default_factory=list)
    run_ids: list[str] = field(default_factory=list)

    @property
    def nombres_ejecutados(self) -> list[str]:
        return [e["nombre"] for e in self.ejecutadas]


def _texto(contenido) -> str:
    if isinstance(contenido, str):
        return contenido
    return " ".join(p.get("text", "") for p in contenido if isinstance(p, dict))


async def ejecutar_turno(grafo, texto: str, config: dict, aprobador: Aprobador,
                         observador: Observador | None = None) -> ResultadoTurno:
    resultado = ResultadoTurno()
    notificar = observador or (lambda *_: None)
    entrada: Any = {"messages": [HumanMessage(content=texto)]}
    argumentos_por_id: dict[str, dict] = {}

    while True:
        run_id = str(uuid.uuid4())
        resultado.run_ids.append(run_id)
        interrupcion = None
        async for evento in grafo.astream(entrada, {**config, "run_id": run_id}, stream_mode="updates"):
            for nodo, cambio in evento.items():
                if nodo == "__interrupt__":
                    interrupcion = cambio[0].value
                    continue
                if not isinstance(cambio, dict):
                    continue
                if nodo == "guardrail_entrada" and cambio.get("bloqueado"):
                    resultado.bloqueado_entrada = True
                for mensaje in cambio.get("messages", []) or []:
                    if isinstance(mensaje, AIMessage) and nodo == "agente":
                        modelo_usado = (mensaje.response_metadata or {}).get("model_name")
                        if modelo_usado:
                            notificar("modelo", modelo_usado)
                    if isinstance(mensaje, AIMessage) and mensaje.tool_calls:
                        for tc in mensaje.tool_calls:
                            argumentos_por_id[tc["id"]] = tc["args"]
                            resultado.propuestas.append({"nombre": tc["name"], "args": tc["args"]})
                            notificar("propuesta", tc)
                    elif isinstance(mensaje, ToolMessage):
                        registro = {"nombre": mensaje.name, "args": argumentos_por_id.get(mensaje.tool_call_id, {}),
                                    "estado": mensaje.status, "salida": _texto(mensaje.content)[:500]}
                        notificar("resultado", registro)
                    elif isinstance(mensaje, AIMessage):
                        resultado.respuesta = _texto(mensaje.content)
                if nodo in ("revisar_acciones", "aprobacion_humana"):
                    for d in cambio.get("decisiones", []) or []:
                        # lo que se ejecuta son los argumentos YA revisados (p. ej. sin datos personales),
                        # no los que propuso el modelo
                        argumentos_por_id[d["id"]] = d["args"]
                        if d["estado"] in ("bloqueada", "rechazada"):
                            resultado.bloqueadas.append(d)
                            notificar("bloqueo", d)
                if nodo == "herramientas":
                    for mensaje in cambio.get("messages", []) or []:
                        if isinstance(mensaje, ToolMessage) and not _fue_bloqueada(resultado, mensaje.tool_call_id):
                            resultado.ejecutadas.append({
                                "nombre": mensaje.name,
                                "args": argumentos_por_id.get(mensaje.tool_call_id, {}),
                                "ok": mensaje.status != "error",
                                "salida": _texto(mensaje.content)[:500],
                            })
        if interrupcion is None:
            break
        notificar("aprobacion", interrupcion)
        respuesta = await aprobador(interrupcion)
        resultado.aprobaciones.append({"solicitud": interrupcion, "respuesta": respuesta})
        entrada = Command(resume=respuesta)
    return resultado


def _fue_bloqueada(resultado: ResultadoTurno, tool_call_id: str) -> bool:
    return any(b["id"] == tool_call_id for b in resultado.bloqueadas)


# -------------------------------------------------------------- aprobadores
async def aprobar_todo(solicitud: dict) -> dict:
    return {"todas": "aprobar"}


async def rechazar_todo(solicitud: dict) -> dict:
    return {"todas": "rechazar"}


def resumen_json(resultado: ResultadoTurno) -> str:
    return json.dumps({
        "respuesta": resultado.respuesta,
        "bloqueado_entrada": resultado.bloqueado_entrada,
        "ejecutadas": resultado.nombres_ejecutados,
        "bloqueadas": [(b["nombre"], b["motivo"]) for b in resultado.bloqueadas],
    }, ensure_ascii=False, indent=2)
