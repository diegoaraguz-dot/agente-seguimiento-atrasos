"""Política como configuración: lee politica.toml y separa lo BLOQUEADO de lo AJUSTABLE.

Lo bloqueado no se puede cambiar con variables de entorno ni desde la conversación. Si el .env
intenta contradecirlo (por ejemplo LANGSMITH_TRACING=true en modo local), se fuerza el valor de la
política y el intento queda registrado en la auditoría.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Politica:
    modo_local: bool = False
    hosts_permitidos: tuple[str, ...] = ()
    herramientas_permitidas: tuple[str, ...] = ()
    aprobacion_humana: tuple[str, ...] = ("enviar_aviso",)
    servicios_simulados: bool = False
    trazas_remotas: bool = True
    ajustable: dict = field(default_factory=dict)
    origen: str = "(sin politica.toml)"


def ruta_politica() -> Path:
    ruta = Path(os.getenv("POLITICA") or (RAIZ / "politica.toml"))
    return ruta if ruta.is_absolute() else RAIZ / ruta


def cargar_politica() -> Politica:
    ruta = ruta_politica()
    if not ruta.exists():
        return Politica()  # sin política: comportamiento de la Unidad 4 (servicios en la nube)
    datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
    b, a = datos.get("bloqueada", {}), dict(datos.get("ajustable", {}))
    # lo ajustable sí acepta valores del .env
    for clave, variable in (("modelo", "OVMS_MODELO"), ("url_ovms", "OVMS_URL"),
                            ("dispositivo_declarado", "DISPOSITIVO"), ("timeout_segundos", "LLM_TIMEOUT"),
                            ("max_pasos", "MAX_PASOS")):
        if os.getenv(variable):
            a[clave] = os.getenv(variable)
    return Politica(
        modo_local=bool(b.get("modo_local", False)),
        hosts_permitidos=tuple(b.get("hosts_permitidos", [])),
        herramientas_permitidas=tuple(b.get("herramientas_permitidas", [])),
        aprobacion_humana=tuple(b.get("aprobacion_humana", ["enviar_aviso"])),
        servicios_simulados=bool(b.get("servicios_simulados", False)),
        trazas_remotas=bool(b.get("trazas_remotas", True)),
        ajustable=a,
        origen=str(ruta),
    )


def aplicar_bloqueos(politica: Politica) -> list[str]:
    """Fuerza en el entorno lo que la política bloquea. Devuelve los intentos de contradecirla."""
    if not politica.modo_local:
        return []
    intentos = []
    forzados = {
        "LANGSMITH_TRACING": "true" if politica.trazas_remotas else "false",
        "SIMULAR_SERVICIOS": "true" if politica.servicios_simulados else "false",
        "TAVILY_API_KEY": "",            # sin MCP en la nube en modo local
        "LLM_MODEL_RESPALDO": "",        # sin respaldo en la nube en modo local
    }
    for variable, valor in forzados.items():
        actual = os.environ.get(variable)
        if actual not in (None, "", valor):
            intentos.append(f"{variable}={'***' if 'KEY' in variable else actual} ignorado por la política")
        os.environ[variable] = valor
    return intentos
