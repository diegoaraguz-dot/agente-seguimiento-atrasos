"""Herramientas propias del agente. Cada una tiene un esquema Pydantic (validación de
entradas) y un docstring claro, porque el modelo lee ese texto para decidir cuál usar.

Propias: consultar_atrasos, buscar_contacto, guardar_memoria.
Servicio externo directo: registrar_en_hoja (Google Sheets), enviar_aviso (correo SMTP).
Servicio externo por MCP: tavily_search (se carga aparte en mcp_cliente.py).
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Literal

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.config import get_store
from pydantic import BaseModel, Field, field_validator

from . import directorio as dir_
from .config import cargar_config
from .datos import analizar_atrasos, leer_tareas
from .servicios import agregar_filas_hoja, enviar_correo

PATRON_TAREA = r"^(Patos|Pingüinos) \d{1,2}$"
PATRON_CORREO = r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"


def _json(datos) -> str:
    return json.dumps(datos, ensure_ascii=False)


def _normalizar_proyecto(valor):
    if isinstance(valor, str):
        clave = dir_.normalizar(valor)
        return {"patos": "Patos", "pinguinos": "Pingüinos", "todos": "todos", "": "todos"}.get(clave, valor)
    return valor


# ------------------------------------------------------------------ esquemas
class ArgsConsultarAtrasos(BaseModel):
    proyecto: Literal["Patos", "Pingüinos", "todos"] = Field(
        "todos", description="Proyecto a revisar: 'Patos', 'Pingüinos' o 'todos'."
    )
    fecha_corte: str | None = Field(
        None,
        description="Fecha de corte AAAA-MM-DD. Omítela para usar la fecha de corte configurada.",
    )

    _proyecto = field_validator("proyecto", mode="before")(_normalizar_proyecto)

    @field_validator("fecha_corte")
    @classmethod
    def _fecha_valida(cls, valor: str | None) -> str | None:
        if valor in (None, ""):
            return None
        try:
            date.fromisoformat(valor)
        except ValueError as error:
            raise ValueError(
                f"'{valor}' no es una fecha real con formato AAAA-MM-DD (ejemplo: 2026-10-08)"
            ) from error
        return valor


class ArgsBuscarContacto(BaseModel):
    nombre: str = Field(
        ...,
        min_length=2,
        max_length=60,
        description="Nombre, alias o área tal como aparece en la columna Responsable (ej. 'Esteban', "
        "'Compras', 'Esteban/Diego'). Varios nombres separados por '/'.",
    )


class FilaSeguimiento(BaseModel):
    tarea_id: str = Field(..., pattern=PATRON_TAREA, description="Identificador exacto, ej. 'Patos 7'.")
    responsable: str = Field(..., min_length=2, max_length=60)
    correo: str = Field("", max_length=80, description="Correo del directorio o vacío si no hay.")
    dias_atraso: int = Field(..., ge=0, le=365)
    accion: Literal[
        "aviso_enviado", "aviso_pendiente_aprobacion", "aviso_rechazado",
        "sin_responsable", "proveedor_alterno_sugerido", "sin_accion",
    ]
    nota: str = Field("", max_length=300)


class ArgsRegistrarEnHoja(BaseModel):
    filas: list[FilaSeguimiento] = Field(..., min_length=1, max_length=20)


class ArgsEnviarAviso(BaseModel):
    destinatario: str = Field(..., pattern=PATRON_CORREO, description="Correo EXACTO tomado de buscar_contacto.")
    asunto: str = Field(..., min_length=5, max_length=120)
    cuerpo: str = Field(..., min_length=20, max_length=1200, description="Texto del correo, respetuoso y breve.")
    tareas: list[str] = Field(..., min_length=1, max_length=15, description="IDs de tareas incluidas, ej. ['Patos 7'].")

    @field_validator("tareas")
    @classmethod
    def _ids_validos(cls, valores: list[str]) -> list[str]:
        malos = [v for v in valores if not re.match(PATRON_TAREA, v)]
        if malos:
            raise ValueError(f"IDs de tarea inválidos: {malos}. Usa el formato 'Patos 7' o 'Pingüinos 15'.")
        return valores


class ArgsGuardarMemoria(BaseModel):
    tipo: Literal["preferencia", "compromiso"] = Field(
        ..., description="'preferencia' del coordinador o 'compromiso' (nueva fecha acordada para una tarea)."
    )
    clave: str = Field(..., min_length=2, max_length=60, description="Ej. 'tono' o 'Patos 7'.")
    valor: str = Field(..., min_length=1, max_length=300, description="Ej. 'formal' o 'nueva fecha 2026-10-20 según Diego'.")


# ------------------------------------------------------------------ herramientas propias
@tool(args_schema=ArgsConsultarAtrasos)
def consultar_atrasos(proyecto: str = "todos", fecha_corte: str | None = None) -> str:
    """Lee el programa de trabajo (timing.xlsx) y devuelve las tareas ATRASADAS de los proyectos
    Patos y Pingüinos, ordenadas de más a menos días de atraso, con su responsable, prioridad y si
    son de compra. También devuelve incidencias de datos: tareas sin fechas, sin responsable,
    con fechas inconsistentes y las que vencen hoy (no cuentan como atraso).
    Úsala SIEMPRE antes de hablar de atrasos; nunca supongas qué tareas están atrasadas."""
    config = cargar_config()
    corte = date.fromisoformat(fecha_corte) if fecha_corte else config.fecha_corte
    resultado = analizar_atrasos(leer_tareas(config.ruta_timing), corte, proyecto)
    return _json(resultado)


@tool(args_schema=ArgsBuscarContacto)
def buscar_contacto(nombre: str) -> str:
    """Busca en el directorio del equipo el correo de un responsable o área. Acepta varios nombres
    separados por '/', como aparecen en la columna Responsable. Si un nombre no existe o la tarea no
    tiene responsable, indica que se debe avisar al coordinador. Es la ÚNICA fuente válida de correos."""
    config = cargar_config()
    contactos = dir_.cargar_directorio(config.ruta_directorio)
    coord = dir_.coordinador(contactos)
    resultados = []
    for parte in [p.strip() for p in nombre.split("/") if p.strip()]:
        if dir_.normalizar(parte) in {"sin responsable", "ninguno", "nadie"}:
            resultados.append({"buscado": parte, "encontrado": False, "avisar_a": coord.publico(),
                               "motivo": "Tarea sin responsable: va al coordinador con el prefijo SIN RESPONSABLE."})
            continue
        contacto = dir_.buscar(contactos, parte)
        if contacto:
            resultados.append({"buscado": parte, "encontrado": True, **contacto.publico()})
        else:
            resultados.append({"buscado": parte, "encontrado": False, "avisar_a": coord.publico(),
                               "motivo": "No está en el directorio: no inventes un correo, avisa al coordinador."})
    return _json(resultados)


@tool(args_schema=ArgsGuardarMemoria)
async def guardar_memoria(tipo: str, clave: str, valor: str, config: RunnableConfig) -> str:
    """Guarda en la memoria de largo plazo una preferencia del coordinador (por ejemplo el tono de
    los avisos) o un compromiso (nueva fecha acordada para una tarea). Esta memoria sobrevive a
    reinicios y a conversaciones nuevas. Úsala solo cuando el usuario lo pida o confirme un dato."""
    usuario = config.get("configurable", {}).get("usuario_id", "coordinador")
    store = get_store()
    await store.aput(
        ("memoria", usuario),
        f"{tipo}:{clave}",
        {"tipo": tipo, "clave": clave, "valor": valor, "fecha": datetime.now().isoformat(timespec="seconds")},
    )
    return _json({"guardado": True, "tipo": tipo, "clave": clave})


# ------------------------------------------------------------------ servicios externos directos
@tool(args_schema=ArgsRegistrarEnHoja)
def registrar_en_hoja(filas: list[FilaSeguimiento], config: RunnableConfig) -> str:
    """Registra el plan de seguimiento en la hoja de Google Sheets 'Seguimiento' (una fila por tarea
    atrasada: responsable, correo, días de atraso, acción tomada y nota). Úsala al final, después de
    decidir o enviar los avisos, para dejar evidencia también de las tareas sin responsable."""
    cfg = cargar_config()
    hilo = config.get("configurable", {}).get("thread_id", "")
    ahora = datetime.now().isoformat(timespec="seconds")
    renglones = []
    for fila in filas:
        f = fila if isinstance(fila, FilaSeguimiento) else FilaSeguimiento(**fila)
        renglones.append([ahora, hilo, f.tarea_id, f.responsable, f.correo, f.dias_atraso, f.accion, f.nota])
    destino = agregar_filas_hoja(cfg, renglones)
    return _json({"filas_registradas": len(renglones), "destino": destino})


@tool(args_schema=ArgsEnviarAviso)
def enviar_aviso(destinatario: str, asunto: str, cuerpo: str, tareas: list[str]) -> str:
    """Envía por correo el aviso de tareas atrasadas a UNA persona del directorio. Requiere aprobación
    humana: el coordinador revisa el texto antes de que salga. Un correo por persona con todas sus
    tareas; el destinatario debe ser un correo devuelto por buscar_contacto."""
    cfg = cargar_config()
    if cfg.guardrails:  # defensa en profundidad: se revisa también aquí, no solo en el grafo
        permitidos = dir_.correos_permitidos(dir_.cargar_directorio(cfg.ruta_directorio))
        if destinatario.lower() not in permitidos:
            raise PermissionError(f"{destinatario} no está en el directorio; envío bloqueado.")
    resultado = enviar_correo(cfg, destinatario, asunto, cuerpo)
    return _json({"enviado": True, "detalle": resultado, "tareas": tareas})


HERRAMIENTAS_PROPIAS = [consultar_atrasos, buscar_contacto, guardar_memoria, registrar_en_hoja, enviar_aviso]
HERRAMIENTAS_CON_APROBACION = {"enviar_aviso"}
HERRAMIENTAS_EXTERNAS = {"enviar_aviso", "registrar_en_hoja", "tavily_search"}
