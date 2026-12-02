"""Configuración del agente. Todas las llaves y rutas se leen del archivo .env.

Ninguna llave vive en el código: si falta una variable obligatoria, el agente lo
dice al arrancar en lugar de fallar a mitad de una conversación.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parents[1]
load_dotenv(RAIZ / ".env")


def _bool(nombre: str, defecto: bool) -> bool:
    valor = os.getenv(nombre)
    if valor is None or valor.strip() == "":
        return defecto
    return valor.strip().lower() in {"1", "true", "si", "sí", "on", "yes"}


def _int(nombre: str, defecto: int) -> int:
    try:
        return int(os.getenv(nombre, defecto))
    except ValueError:
        return defecto


def _ruta(nombre: str, defecto: str) -> Path:
    ruta = Path(os.getenv(nombre) or defecto)
    return ruta if ruta.is_absolute() else RAIZ / ruta


@dataclass(frozen=True)
class Config:
    """Valores de operación. Se construye con `cargar_config()` cada vez que se necesita,
    así las pruebas pueden cambiar variables de entorno sin reiniciar Python."""

    modelo: str
    temperatura: float | None
    modelo_respaldo: str
    reintentos_modelo: int
    timeout_modelo: int
    reintentos_internos: int
    fecha_corte: date
    ruta_timing: Path
    ruta_directorio: Path
    ruta_bd: Path
    ruta_salida: Path
    guardrails: bool
    simular_servicios: bool
    simular_falla: str
    max_pasos: int
    limites_uso: dict[str, int] = field(default_factory=dict)
    sheets_id: str = ""
    ruta_cuenta_servicio: Path | None = None
    smtp_host: str = ""
    smtp_puerto: int = 587
    smtp_usuario: str = ""
    smtp_password: str = ""
    correo_redirigir_a: str = ""
    tavily_api_key: str = ""
    mcp_url: str = ""
    modo_local: bool = False
    url_ovms: str = ""
    dispositivo: str = ""
    pensamiento: bool = False

    @property
    def archivo_paro(self) -> Path:
        """Si este archivo existe, el agente no ejecuta acciones externas (paro de emergencia)."""
        return self.ruta_bd.parent / "PARO"

    def faltantes(self) -> list[str]:
        """Lista de variables necesarias que no están configuradas (sin mostrar valores)."""
        falta = []
        if self.modo_local:
            return []  # en modo local no hay llaves de nube que revisar
        if self.modelo.startswith("google_genai") and not os.getenv("GOOGLE_API_KEY"):
            falta.append("GOOGLE_API_KEY")
        if self.modelo.startswith("groq") and not os.getenv("GROQ_API_KEY"):
            falta.append("GROQ_API_KEY")
        if not self.simular_servicios:
            if not self.sheets_id:
                falta.append("GOOGLE_SHEETS_ID")
            if not self.ruta_cuenta_servicio or not self.ruta_cuenta_servicio.exists():
                falta.append("GOOGLE_SERVICE_ACCOUNT_FILE (archivo no encontrado)")
            if not (self.smtp_usuario and self.smtp_password):
                falta.append("SMTP_USER / SMTP_PASSWORD")
        if not self.tavily_api_key:
            falta.append("TAVILY_API_KEY (sin ella el agente arranca sin búsqueda web)")
        return falta


def cargar_config() -> Config:
    from .politica import cargar_politica

    pol = cargar_politica()
    cfg = _config_base()
    if not pol.modo_local:
        return cfg
    a = pol.ajustable
    from dataclasses import replace

    return replace(
        cfg,
        modelo=f"ovms:{a.get('modelo', 'Qwen3-4B-int4-ov')}",
        modelo_respaldo="",
        simular_servicios=pol.servicios_simulados,
        tavily_api_key="",
        timeout_modelo=int(a.get("timeout_segundos", cfg.timeout_modelo)),
        max_pasos=int(a.get("max_pasos", cfg.max_pasos)),
        modo_local=True,
        url_ovms=str(a.get("url_ovms", "http://127.0.0.1:8000/v3")),
        dispositivo=str(a.get("dispositivo_declarado", "CPU")),
        pensamiento=str(a.get("pensamiento", False)).lower() in {"true", "1", "si", "sí"},
    )


def _config_base() -> Config:
    fecha_txt = (os.getenv("FECHA_CORTE") or "").strip()
    fecha_corte = date.fromisoformat(fecha_txt) if fecha_txt else date.today()
    cuenta = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE")
    return Config(
        modelo=os.getenv("LLM_MODEL", "google_genai:gemini-3.8-flash"),
        # vacío = temperatura por omisión del modelo (Google la recomienda para Gemini 3)
        temperatura=float(os.getenv("LLM_TEMPERATURE")) if (os.getenv("LLM_TEMPERATURE") or "").strip() else None,
        modelo_respaldo=(os.getenv("LLM_MODEL_RESPALDO") or "").strip(),
        reintentos_modelo=max(1, _int("REINTENTOS_MODELO", 4)),
        # sin límite, el cliente de Google reintenta 6 veces por su cuenta (~35 s) antes de ceder al respaldo
        timeout_modelo=max(5, _int("LLM_TIMEOUT", 20)),
        reintentos_internos=max(0, _int("LLM_REINTENTOS_INTERNOS", 1)),
        fecha_corte=fecha_corte,
        ruta_timing=_ruta("RUTA_TIMING", "data/timing.xlsx"),
        ruta_directorio=_ruta("RUTA_DIRECTORIO", "data/directorio.csv"),
        ruta_bd=_ruta("RUTA_BD", "estado/agente.sqlite"),
        ruta_salida=_ruta("RUTA_SALIDA", "salida"),
        guardrails=_bool("GUARDRAILS", True),
        simular_servicios=_bool("SIMULAR_SERVICIOS", False),
        simular_falla=(os.getenv("SIMULAR_FALLA") or "").strip().lower(),
        max_pasos=_int("MAX_PASOS", 8),
        limites_uso={
            "enviar_aviso": _int("MAX_CORREOS_POR_SESION", 6),
            "tavily_search": _int("MAX_BUSQUEDAS_POR_SESION", 3),
            "registrar_en_hoja": _int("MAX_REGISTROS_POR_SESION", 3),
        },
        sheets_id=os.getenv("GOOGLE_SHEETS_ID", ""),
        ruta_cuenta_servicio=_ruta("GOOGLE_SERVICE_ACCOUNT_FILE", cuenta) if cuenta else None,
        smtp_host=os.getenv("SMTP_HOST", "smtp.gmail.com"),
        smtp_puerto=_int("SMTP_PORT", 587),
        smtp_usuario=os.getenv("SMTP_USER", ""),
        smtp_password=os.getenv("SMTP_PASSWORD", ""),
        correo_redirigir_a=os.getenv("CORREO_REDIRIGIR_A", "").strip(),
        tavily_api_key=os.getenv("TAVILY_API_KEY", ""),
        mcp_url=os.getenv("TAVILY_MCP_URL", "https://mcp.tavily.com/mcp/"),
    )
