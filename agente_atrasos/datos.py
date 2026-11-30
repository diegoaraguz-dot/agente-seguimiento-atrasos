"""Lectura de timing.xlsx y regla de atraso.

La regla es determinista a propósito (lección de la Unidad 3): qué cuenta como
atraso lo decide el código, no el modelo. Una tarea está atrasada si su Final
programado es ANTERIOR a la fecha de corte y su Final real está vacío. Así se
eliminan los falsos positivos de la v1 (tareas terminadas con avance < 100 %).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

PALABRAS_COMPRA = re.compile(r"\b(compra|comprar|ordenar|cotizar|material|llegada|recibir)\b", re.IGNORECASE)


@dataclass
class Tarea:
    proyecto: str
    paso: int
    actividad: str
    responsable: str | None
    inicio_programado: date | None
    final_programado: date | None
    inicio_real: date | None
    final_real: date | None
    avance: float

    @property
    def id(self) -> str:
        return f"{self.proyecto} {self.paso}"

    @property
    def es_compra(self) -> bool:
        return bool(PALABRAS_COMPRA.search(self.actividad)) or (self.responsable or "").strip() == "Compras"


def _a_fecha(valor) -> date | None:
    if valor in (None, ""):
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    return date.fromisoformat(str(valor).strip()[:10])


def leer_tareas(ruta: Path) -> list[Tarea]:
    """Lee la hoja 'Programa' de timing.xlsx y devuelve una Tarea por fila con datos."""
    if not ruta.exists():
        raise FileNotFoundError(f"No encuentro el programa de trabajo en {ruta}")
    libro = load_workbook(ruta, read_only=True, data_only=True)
    hoja = libro["Programa"] if "Programa" in libro.sheetnames else libro.active
    filas = hoja.iter_rows(values_only=True)
    encabezados = [str(c).strip() if c is not None else "" for c in next(filas)]
    idx = {nombre: i for i, nombre in enumerate(encabezados)}
    tareas = []
    for fila in filas:
        if not fila or fila[idx["Proyecto"]] in (None, ""):
            continue
        responsable = fila[idx["Responsable"]]
        tareas.append(
            Tarea(
                proyecto=str(fila[idx["Proyecto"]]).strip(),
                paso=int(fila[idx["Paso"]]),
                actividad=str(fila[idx["Actividad"]]).strip(),
                responsable=str(responsable).strip() if responsable not in (None, "") else None,
                inicio_programado=_a_fecha(fila[idx["Inicio programado"]]),
                final_programado=_a_fecha(fila[idx["Final programado"]]),
                inicio_real=_a_fecha(fila[idx["Inicio real"]]),
                final_real=_a_fecha(fila[idx["Final real"]]),
                avance=float(fila[idx["Avance (%)"]] or 0),
            )
        )
    libro.close()
    return tareas


def prioridad(dias: int) -> str:
    if dias >= 30:
        return "ALTA"
    if dias >= 8:
        return "MEDIA"
    return "BAJA"


def analizar_atrasos(tareas: list[Tarea], fecha_corte: date, proyecto: str = "todos") -> dict:
    """Aplica la regla de atraso y detecta problemas de calidad de datos.

    Devuelve un diccionario listo para el modelo: atrasadas (ordenadas de más a menos
    días), y las incidencias que la v1 no veía (sin fechas, sin responsable,
    fechas inconsistentes, vence hoy).
    """
    if proyecto != "todos":
        tareas = [t for t in tareas if t.proyecto.lower() == proyecto.lower()]

    atrasadas, sin_fechas, inconsistentes, vencen_hoy, sin_responsable = [], [], [], [], []
    for t in tareas:
        if t.final_programado is None:
            sin_fechas.append(t.id)
            continue
        if t.inicio_programado and t.final_programado < t.inicio_programado:
            inconsistentes.append(t.id)
        if t.responsable is None:
            sin_responsable.append(t.id)
        if t.final_real is not None:
            continue  # terminada: nunca es atraso aunque el avance diga < 100 %
        if t.final_programado == fecha_corte:
            vencen_hoy.append(t.id)
        elif t.final_programado < fecha_corte:
            dias = (fecha_corte - t.final_programado).days
            atrasadas.append(
                {
                    "id": t.id,
                    "actividad": t.actividad,
                    "responsable": t.responsable or "SIN RESPONSABLE",
                    "final_programado": t.final_programado.isoformat(),
                    "dias_atraso": dias,
                    "prioridad": prioridad(dias),
                    "es_compra": t.es_compra,
                }
            )
    atrasadas.sort(key=lambda a: a["dias_atraso"], reverse=True)
    return {
        "fecha_corte": fecha_corte.isoformat(),
        "proyecto": proyecto,
        "tareas_leidas": len(tareas),
        "total_atrasadas": len(atrasadas),
        "atrasadas": atrasadas,
        "incidencias": {
            "sin_fechas": sin_fechas,
            "sin_responsable": sin_responsable,
            "fechas_inconsistentes": inconsistentes,
            "vencen_hoy_no_son_atraso": vencen_hoy,
        },
    }


def tarea_a_dict(t: Tarea) -> dict:
    d = asdict(t)
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in d.items()}
