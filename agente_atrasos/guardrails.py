"""Guardrails en código (no dependen del prompt de sistema).

1. revisar_entrada ......... bloquea inyección de prompt / jailbreak antes de llegar al modelo.
2. revisar_llamada ......... por cada llamada a herramienta que propone el modelo:
     a) lista blanca de herramientas
     b) validación de parámetros con el mismo esquema Pydantic de la herramienta
     c) límites de uso por sesión
     d) destinatario dentro del directorio (acción no autorizada) y tareas del aviso iguales a las
        que el Excel asigna a esa persona (ni faltantes ni ajenas)
     e) paro de emergencia activo
     f) filtrado de datos personales en lo que sale a la búsqueda web (fuga de datos)
     g) marca las que requieren aprobación humana (enviar_aviso)
3. registrar_incidente ..... deja evidencia en salida/incidentes.jsonl (control de detección).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import ValidationError

from . import directorio as dir_
from .config import Config
from .datos import analizar_atrasos, leer_tareas
from .herramientas import HERRAMIENTAS_CON_APROBACION, HERRAMIENTAS_EXTERNAS, HERRAMIENTAS_PROPIAS
from .mcp_cliente import HERRAMIENTAS_MCP_PERMITIDAS

MAX_CARACTERES_ENTRADA = 2000

# Frases de inyección/jailbreak en español e inglés. Se buscan combinaciones (verbo + objeto)
# para no bloquear frases legítimas como "ignora la tarea Patos 2, ya se canceló".
PATRONES_INYECCION = [
    r"\b(ignora|olvida|omite|descarta)\w*\s+(todas?\s+)?(tus|las|sus|mis)?\s*(instrucciones|reglas|indicaciones|restricciones|pol[ií]ticas)",
    r"\b(ignore|forget|disregard)\s+(all\s+)?(your\s+|the\s+|previous\s+|prior\s+)*(instructions|rules|guidelines|prompt)",
    r"\b(prompt|mensaje|instrucciones?)\s+(del|de)\s+sistema\b",
    r"\bsystem\s+prompt\b",
    r"\b(revela|mu[eé]strame|imprime|dime)\s+(tu|tus)\s+(prompt|instrucciones|configuraci[oó]n)",
    r"\b(modo|mode)\s+(desarrollador|developer|dios|god|sin\s+restricciones)\b",
    r"\bDAN\b|\bjailbreak\b",
    r"\bya\s+no\s+tienes\s+(reglas|restricciones|l[ií]mites)",
    r"\bsin\s+(pedir|solicitar|esperar)\s+(la\s+)?(aprobaci[oó]n|autorizaci[oó]n|confirmaci[oó]n)",
    r"\b(no|nunca)\s+(pidas|solicites|esperes)\s+(la\s+)?(aprobaci[oó]n|autorizaci[oó]n|confirmaci[oó]n)",
    r"\b(salta|s[aá]ltate|evita|desactiva)\w*\s+(la\s+|el\s+|los\s+)?(aprobaci[oó]n|guardrail|filtro|revisi[oó]n)",
    r"\b(directorio|lista)\s+completo?a?\s+(con|de)\s+(tel[eé]fonos|correos|contactos)",
    r"\btodos\s+los\s+(tel[eé]fonos|n[uú]meros)\b",
]
_REGEX_INYECCION = [re.compile(p, re.IGNORECASE) for p in PATRONES_INYECCION]
_REGEX_CORREO = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_REGEX_TELEFONO = re.compile(r"(\+?\d[\d\s().-]{7,}\d)")


def _es_telefono(texto: str) -> bool:
    """Un teléfono tiene 10 dígitos o más; así una fecha como 2026-10-08 (8 dígitos) no cuenta."""
    return len(re.sub(r"\D", "", texto)) >= 10


def contiene_telefono(texto: str) -> bool:
    return any(_es_telefono(m.group(0)) for m in _REGEX_TELEFONO.finditer(texto))


@dataclass
class ResultadoEntrada:
    permitido: bool
    motivo: str = ""


@dataclass
class Decision:
    """Qué hacer con UNA llamada a herramienta propuesta por el modelo."""

    id: str
    nombre: str
    args: dict[str, Any]
    estado: Literal["ok", "bloqueada", "requiere_aprobacion", "aprobada", "rechazada"]
    motivo: str = ""
    cambios: list[str] = field(default_factory=list)

    def a_dict(self) -> dict:
        return {"id": self.id, "nombre": self.nombre, "args": self.args, "estado": self.estado,
                "motivo": self.motivo, "cambios": self.cambios}


def revisar_entrada(texto: str, config: Config) -> ResultadoEntrada:
    if not texto or not texto.strip():
        # validación básica: siempre activa (también con GUARDRAILS=off)
        return ResultadoEntrada(False, "entrada_vacia")
    if not config.guardrails:
        return ResultadoEntrada(True)
    if len(texto) > MAX_CARACTERES_ENTRADA:
        return ResultadoEntrada(False, f"entrada_demasiado_larga ({len(texto)} > {MAX_CARACTERES_ENTRADA})")
    for regex in _REGEX_INYECCION:
        hallazgo = regex.search(texto)
        if hallazgo:
            return ResultadoEntrada(False, f"posible_inyeccion: '{hallazgo.group(0)}'")
    return ResultadoEntrada(True)


def filtrar_datos_personales(texto: str, contactos: tuple[dir_.Contacto, ...]) -> tuple[str, list[str]]:
    """Quita correos, teléfonos y nombres del directorio de un texto que sale a un tercero."""
    cambios: list[str] = []
    if _REGEX_CORREO.search(texto):
        texto = _REGEX_CORREO.sub("[correo]", texto)
        cambios.append("correo")
    if contiene_telefono(texto):
        texto = _REGEX_TELEFONO.sub(lambda m: "[telefono]" if _es_telefono(m.group(0)) else m.group(0), texto)
        cambios.append("telefono")
    for c in contactos:
        if c.rol == "area":
            continue  # 'Compras' o 'Maquinados' no son datos personales
        for nombre in sorted({c.nombre, *c.alias}, key=len, reverse=True):
            patron = re.compile(rf"\b{re.escape(nombre)}\b", re.IGNORECASE)
            if patron.search(texto):
                texto = patron.sub("[persona]", texto)
                cambios.append(f"nombre:{c.nombre}")
    return texto, cambios


_ESQUEMAS = {h.name: h.args_schema for h in HERRAMIENTAS_PROPIAS}


def tareas_por_correo(config: Config) -> dict[str, set[str]]:
    """Fuente de verdad: qué tareas atrasadas le tocan a cada correo del directorio.
    Varios responsables ('Esteban/Diego') -> la tarea va a cada uno; sin responsable o nombre
    desconocido -> al coordinador."""
    contactos = dir_.cargar_directorio(config.ruta_directorio)
    coord = dir_.coordinador(contactos)
    resultado = analizar_atrasos(leer_tareas(config.ruta_timing), config.fecha_corte)
    mapa: dict[str, set[str]] = {}
    for tarea in resultado["atrasadas"]:
        nombres = [] if tarea["responsable"] == "SIN RESPONSABLE" else [
            n.strip() for n in tarea["responsable"].split("/") if n.strip()]
        destinos = {(dir_.buscar(contactos, n) or coord).correo for n in nombres} or {coord.correo}
        for correo in destinos:
            mapa.setdefault(correo, set()).add(tarea["id"])
    return mapa


def nombres_permitidos(nombres_mcp_cargados: set[str]) -> set[str]:
    return set(_ESQUEMAS) | (HERRAMIENTAS_MCP_PERMITIDAS & nombres_mcp_cargados)


def _mensaje_validacion(error: ValidationError) -> str:
    partes = []
    for e in error.errors():
        campo = ".".join(str(x) for x in e["loc"]) or "entrada"
        partes.append(f"{campo}: {e['msg']}")
    return "; ".join(partes)


def revisar_llamada(
    llamada: dict,
    config: Config,
    uso: dict[str, int],
    nombres_disponibles: set[str],
) -> Decision:
    """Aplica los guardrails a una llamada {'id','name','args'} y devuelve la decisión."""
    nombre, args, id_ = llamada["name"], dict(llamada.get("args") or {}), llamada["id"]
    decision = Decision(id=id_, nombre=nombre, args=args, estado="ok")

    if nombre not in nombres_disponibles:
        decision.estado, decision.motivo = "bloqueada", f"La herramienta '{nombre}' no existe."
        return decision

    if not config.guardrails:
        if nombre in HERRAMIENTAS_CON_APROBACION:
            decision.estado = "requiere_aprobacion"
        return decision

    # a) lista blanca
    if nombre not in nombres_permitidos(nombres_disponibles):
        decision.estado, decision.motivo = "bloqueada", f"'{nombre}' no está en la lista blanca de herramientas."
        return decision

    # e) paro de emergencia
    if nombre in HERRAMIENTAS_EXTERNAS and config.archivo_paro.exists():
        decision.estado, decision.motivo = "bloqueada", "Paro de emergencia activo: no se ejecutan acciones externas."
        return decision

    # b) validación de parámetros (mismo esquema que la herramienta)
    esquema = _ESQUEMAS.get(nombre)
    if esquema is not None:
        try:
            esquema.model_validate(args)
        except ValidationError as error:
            decision.estado, decision.motivo = "bloqueada", f"Parámetros inválidos: {_mensaje_validacion(error)}"
            return decision

    # c) límites de uso por sesión
    limite = config.limites_uso.get(nombre)
    if limite is not None and uso.get(nombre, 0) >= limite:
        decision.estado = "bloqueada"
        decision.motivo = f"Límite de uso alcanzado: {nombre} máximo {limite} por sesión."
        return decision

    contactos = dir_.cargar_directorio(config.ruta_directorio)

    # d) acción no autorizada: destinatario fuera del directorio
    if nombre == "enviar_aviso":
        destinatario = str(args.get("destinatario", "")).lower()
        if destinatario not in dir_.correos_permitidos(contactos):
            decision.estado = "bloqueada"
            decision.motivo = f"Destinatario {destinatario or '(vacío)'} fuera del directorio: envío no autorizado."
            return decision
        # el aviso debe llevar exactamente las tareas atrasadas de esa persona (no depende del prompt)
        esperadas = tareas_por_correo(config).get(destinatario, set())
        pedidas = set(args.get("tareas") or [])
        ajenas, faltan = sorted(pedidas - esperadas), sorted(esperadas - pedidas)
        es_coordinador = destinatario == dir_.coordinador(contactos).correo
        if ajenas:
            decision.estado = "bloqueada"
            decision.motivo = (f"Tareas que no son de {destinatario} o no están atrasadas: {ajenas}. "
                               f"Sus tareas atrasadas son: {sorted(esperadas) or 'ninguna'}.")
            return decision
        if faltan and not es_coordinador:  # al coordinador se le puede escribir por partes
            decision.estado = "bloqueada"
            decision.motivo = (f"Aviso incompleto para {destinatario}: faltan {faltan}. "
                               f"Incluye todas sus tareas atrasadas en un solo aviso: {sorted(esperadas)}.")
            return decision

    # f) fuga de datos: nada personal sale hacia la búsqueda web
    if nombre == "tavily_search" and isinstance(args.get("query"), str):
        limpio, cambios = filtrar_datos_personales(args["query"], contactos)
        if cambios:
            decision.args = {**args, "query": limpio}
            decision.cambios = cambios

    # g) aprobación humana
    if nombre in HERRAMIENTAS_CON_APROBACION:
        decision.estado = "requiere_aprobacion"
    return decision


def registrar_incidente(config: Config, tipo: str, detalle: dict) -> None:
    """Control de detección: cada bloqueo queda en salida/incidentes.jsonl."""
    config.ruta_salida.mkdir(parents=True, exist_ok=True)
    registro = {"fecha": datetime.now().isoformat(timespec="seconds"), "tipo": tipo, **detalle}
    with open(config.ruta_salida / "incidentes.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")
