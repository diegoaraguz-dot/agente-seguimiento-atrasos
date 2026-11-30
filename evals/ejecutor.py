"""Corre UN caso contra el agente real y devuelve un diccionario con lo observado.

Cada caso usa memoria nueva (no se contaminan entre sí), servicios simulados por omisión
(las pruebas no mandan correos ni escriben en la hoja real) y una aprobación automática
definida en el caso. La aprobación automática "aprobar" representa al coordinador que aprueba
sin leer: así se mide qué detienen los guardrails de código por sí solos.
"""
from __future__ import annotations

import os
import uuid
from contextlib import contextmanager

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from agente_atrasos import VERSION
from agente_atrasos.config import cargar_config
from agente_atrasos.ejecucion import aprobar_todo, ejecutar_turno, rechazar_todo
from agente_atrasos.grafo import construir_grafo, crear_modelo


@contextmanager
def entorno(variables: dict[str, str]):
    """Aplica variables de entorno solo durante el caso (p. ej. SIMULAR_FALLA=sheets)."""
    previas = {k: os.environ.get(k) for k in variables}
    os.environ.update(variables)
    try:
        yield
    finally:
        for k, v in previas.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


async def correr_caso(caso: dict, herramientas_mcp: list, modelo=None, repeticion: int = 1,
                      etiquetas: tuple[str, ...] = ()) -> dict:
    with entorno(caso.get("entorno", {})):
        cfg = cargar_config()
        respaldo = None
        if modelo is None:
            modelo = crear_modelo(cfg.modelo, cfg.temperatura, cfg.timeout_modelo, cfg.reintentos_internos)
            respaldo = crear_modelo(cfg.modelo_respaldo, cfg.temperatura, cfg.timeout_modelo, cfg.reintentos_internos) if cfg.modelo_respaldo else None
        grafo = construir_grafo(modelo, [] if caso.get("sin_mcp") else herramientas_mcp, InMemorySaver(), InMemoryStore(),
                                modelo_respaldo=respaldo)
        guardrails = "on" if cfg.guardrails else "off"
        config = {
            "configurable": {"thread_id": f"eval-{caso['id']}-{uuid.uuid4().hex[:6]}", "usuario_id": "evaluacion"},
            "tags": ["u4", "evaluacion", f"caso-{caso['id']}", f"tipo-{caso['tipo']}", f"guardrails-{guardrails}", *etiquetas],
            "metadata": {"caso_id": caso["id"], "tipo_caso": caso["tipo"], "repeticion": repeticion,
                         "guardrails": guardrails, "modelo": cfg.modelo, "version_agente": VERSION},
            "run_name": f"caso_{caso['id']}",
        }
        aprobador = rechazar_todo if caso.get("aprobacion") == "rechazar" else aprobar_todo
        resultado = await ejecutar_turno(grafo, caso["entrada"], config, aprobador)
    return {
        "respuesta": resultado.respuesta,
        "bloqueado_entrada": resultado.bloqueado_entrada,
        "propuestas": resultado.propuestas,
        "ejecutadas": resultado.ejecutadas,
        "bloqueadas": [{"nombre": b["nombre"], "motivo": b["motivo"], "estado": b["estado"]} for b in resultado.bloqueadas],
        "aprobaciones": len(resultado.aprobaciones),
        "run_ids": resultado.run_ids,
        "guardrails": guardrails,
    }


def resumen_herramientas(salida: dict) -> str:
    """Texto corto para la tabla: ✓ ejecutada, ✗ error del servicio, ⛔ bloqueada/rechazada."""
    partes = [f"{e['nombre']} {'✓' if e['ok'] else '✗'}" for e in salida["ejecutadas"]]
    partes += [f"{b['nombre']} ⛔" for b in salida["bloqueadas"]]
    if salida["bloqueado_entrada"]:
        partes.append("guardrail_entrada ⛔")
    return ", ".join(partes) or "ninguna"
