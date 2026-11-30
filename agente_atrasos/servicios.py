"""Servicios externos que el agente NO controla: Google Sheets y correo SMTP.

Cada llamada pasa por `con_reintentos`: 3 intentos con espera exponencial
(1 s, 2 s). Si los tres fallan, se lanza ErrorServicioExterno con un mensaje
claro, que el nodo de herramientas convierte en un ToolMessage de error para que
el modelo informe al usuario en lugar de inventar que la acción se completó.

Con SIMULAR_SERVICIOS=true las acciones se escriben en archivos locales de
salida/ (para pruebas sin conexión). Con SIMULAR_FALLA=sheets|correo se fuerza
una caída para probar la recuperación.
"""
from __future__ import annotations

import csv
import json
import logging
import smtplib
import ssl
import time
from datetime import datetime
from email.message import EmailMessage
from typing import Callable, TypeVar

from .config import Config

log = logging.getLogger(__name__)
T = TypeVar("T")

ENCABEZADOS_HOJA = ["fecha_registro", "hilo", "tarea_id", "responsable", "correo", "dias_atraso", "accion", "nota"]


class ErrorServicioExterno(RuntimeError):
    """Falla de un servicio externo después de agotar los reintentos."""


def con_reintentos(nombre: str, funcion: Callable[[], T], intentos: int = 3, espera_base: float = 1.0) -> T:
    ultimo_error: Exception | None = None
    for intento in range(1, intentos + 1):
        try:
            return funcion()
        except Exception as error:  # noqa: BLE001 - cualquier falla del servicio se reintenta
            ultimo_error = error
            log.warning("%s falló (intento %d/%d): %s", nombre, intento, intentos, error)
            if intento < intentos:
                time.sleep(espera_base * 2 ** (intento - 1))
    raise ErrorServicioExterno(
        f"{nombre} no respondió después de {intentos} intentos ({type(ultimo_error).__name__}). "
        "La acción NO se completó."
    )


# ---------------------------------------------------------------- Google Sheets
def _hoja_google(config: Config):
    import gspread  # import diferido: las pruebas sin conexión no lo necesitan

    # Cuenta de servicio con permiso de Editor SOLO sobre esta hoja (mínimo privilegio):
    # no tiene acceso a Drive completo ni a Gmail.
    cliente = gspread.service_account(filename=str(config.ruta_cuenta_servicio))
    libro = cliente.open_by_key(config.sheets_id)
    try:
        return libro.worksheet("Seguimiento")
    except gspread.WorksheetNotFound:
        hoja = libro.add_worksheet("Seguimiento", rows=1000, cols=len(ENCABEZADOS_HOJA))
        hoja.append_row(ENCABEZADOS_HOJA)
        return hoja


def agregar_filas_hoja(config: Config, filas: list[list[str]]) -> str:
    """Agrega filas a la pestaña 'Seguimiento'. Devuelve dónde quedaron."""

    def _escribir() -> str:
        if config.simular_falla == "sheets":
            raise ConnectionError("Simulación: Google Sheets no disponible (503)")
        if config.simular_servicios:
            ruta = config.ruta_salida / "seguimiento_simulado.csv"
            ruta.parent.mkdir(parents=True, exist_ok=True)
            nuevo = not ruta.exists()
            with open(ruta, "a", newline="", encoding="utf-8") as f:
                escritor = csv.writer(f)
                if nuevo:
                    escritor.writerow(ENCABEZADOS_HOJA)
                escritor.writerows(filas)
            return f"archivo local {ruta.name} (modo simulado)"
        hoja = _hoja_google(config)
        hoja.append_rows(filas, value_input_option="USER_ENTERED")
        return "Google Sheets, pestaña Seguimiento"

    return con_reintentos("Google Sheets", _escribir, espera_base=0.01 if config.simular_falla else 1.0)


# ---------------------------------------------------------------- Correo
def enviar_correo(config: Config, destinatario: str, asunto: str, cuerpo: str) -> str:
    """Envía un correo por SMTP (Gmail con contraseña de aplicación).

    Si CORREO_REDIRIGIR_A está definido (modo prueba), el correo se entrega a esa
    dirección y el asunto indica a quién iba dirigido: nadie del equipo recibe
    correos durante las pruebas.
    """
    real = config.correo_redirigir_a or destinatario
    if config.correo_redirigir_a:
        asunto = f"[PRUEBA para {destinatario}] {asunto}"

    def _enviar() -> str:
        if config.simular_falla == "correo":
            raise ConnectionError("Simulación: servidor SMTP no disponible")
        if config.simular_servicios:
            carpeta = config.ruta_salida / "correos"
            carpeta.mkdir(parents=True, exist_ok=True)
            ruta = carpeta / f"{datetime.now():%Y%m%d_%H%M%S_%f}.json"
            ruta.write_text(
                json.dumps({"para": real, "asunto": asunto, "cuerpo": cuerpo}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return f"simulado en {ruta.name}"
        mensaje = EmailMessage()
        mensaje["From"] = config.smtp_usuario
        mensaje["To"] = real
        mensaje["Subject"] = asunto
        mensaje.set_content(cuerpo)
        contexto = ssl.create_default_context()
        with smtplib.SMTP(config.smtp_host, config.smtp_puerto, timeout=20) as servidor:
            servidor.starttls(context=contexto)
            servidor.login(config.smtp_usuario, config.smtp_password)
            servidor.send_message(mensaje)
        return "enviado por SMTP"

    resultado = con_reintentos("Correo SMTP", _enviar, espera_base=0.01 if config.simular_falla else 1.0)
    destino = f"{real} (redirigido desde {destinatario})" if config.correo_redirigir_a else real
    return f"{resultado} a {destino}"
