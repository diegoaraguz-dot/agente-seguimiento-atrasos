"""Genera los datos SINTÉTICOS del proyecto: data/timing.xlsx y data/directorio.csv.

Reproduce la estructura del timing.xlsx real de la Unidad 3 (39 actividades de los
proyectos Patos y Pingüinos) con nombres y correos ficticios. Con fecha de corte
2026-10-08 produce los mismos conteos que la corrida real de la Unidad 3:
14 atrasadas, 3 terminadas que antes eran falsos positivos, 2 tareas sin fechas
y 8 tareas sin responsable en Patos.

Uso:  python scripts/generar_datos.py
"""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

RAIZ = Path(__file__).resolve().parents[1]

ENCABEZADOS = [
    "Proyecto", "Paso", "Actividad", "Responsable",
    "Inicio programado", "Final programado", "Inicio real", "Final real", "Avance (%)",
]

# (proyecto, paso, actividad, responsable, ini_prog, fin_prog, ini_real, fin_real, avance)
TAREAS = [
    ("Patos", 1, "Acondicionar soldadora", "Esteban/Diego", "2026-08-25", "2026-09-03", "2026-08-26", None, 70),
    ("Patos", 2, "Conseguir material para parámetros (cupones)", "Esteban", "2026-08-31", "2026-08-25", "2026-09-01", None, 50),
    ("Patos", 3, "Acoplar alimentador de tuercas a soldadora", "Esteban/Andrés", "2026-09-04", "2026-09-11", "2026-09-07", None, 40),
    ("Patos", 4, "Ordenar material para compuertas", None, "2026-09-14", "2026-09-18", None, None, 0),
    ("Patos", 5, "Recibir material para compuertas", None, "2026-09-21", "2026-10-16", None, None, 0),
    ("Patos", 6, "Programar PLC de la estación", "Diego", "2026-09-01", "2026-09-20", "2026-09-01", "2026-09-19", 100),
    ("Patos", 7, "Diseñar welding fixture", "Diego", "2026-09-01", "2026-09-11", "2026-09-02", None, 80),
    ("Patos", 8, "Ordenar material del fixture", "Diego", "2026-09-12", "2026-09-15", None, None, 0),
    ("Patos", 9, "Maquinar placas del fixture", None, "2026-10-05", "2026-10-20", None, None, 0),
    ("Patos", 10, "Ensamblar fixture", None, "2026-10-21", "2026-10-28", None, None, 0),
    ("Patos", 11, "Validar parámetros de soldadura", "Esteban", "2026-09-10", "2026-09-25", "2026-09-10", "2026-09-24", 100),
    ("Patos", 12, "Diseñar descarte de piezas malas", "Diego", "2026-09-08", "2026-09-18", "2026-09-09", None, 60),
    ("Patos", 13, "Ordenar material del descarte", None, "2026-09-19", "2026-09-22", None, None, 0),
    ("Patos", 14, "Integrar sensores de descarte", None, "2026-10-12", "2026-10-23", None, None, 0),
    ("Patos", 15, "Prueba de corrida (run at rate)", None, "2026-10-26", "2026-10-30", None, None, 0),
    ("Patos", 16, "Liberación con el cliente", None, "2026-11-02", "2026-11-06", None, None, 0),
    ("Pingüinos", 1, "Diseño de pistolita prototipo", "Gerardo", "2026-06-10", "2026-06-23", "2026-06-10", "2026-06-30", 100),
    ("Pingüinos", 2, "Fabricación de pistolita prototipo", "Fernando/Elena", "2026-07-01", "2026-07-28", "2026-07-02", "2026-08-02", 100),
    ("Pingüinos", 3, "Pruebas de pistolita", "Andrés", "2026-08-03", "2026-08-10", "2026-08-04", "2026-08-09", 100),
    ("Pingüinos", 4, "Cotizar dado progresivo", "Compras", "2026-06-25", "2026-07-05", "2026-06-25", "2026-07-03", 100),
    ("Pingüinos", 5, "Ordenar material electrónico dado progresivo", "Diego", "2026-07-10", "2026-07-16", None, None, 0),
    ("Pingüinos", 6, "Recibir material electrónico", "Diego", "2026-07-17", "2026-08-26", None, None, 0),
    ("Pingüinos", 7, "Diseño de mecanismo inserción de bala", "Gerardo", "2026-08-05", "2026-08-21", "2026-08-05", "2026-08-20", 100),
    ("Pingüinos", 8, "Fabricar mecanismo de inserción", "Herramientas", None, None, None, None, 0),
    ("Pingüinos", 9, "Pruebas de mecanismo", "Andrés/Diego", "2026-09-08", "2026-09-15", "2026-09-09", None, 30),
    ("Pingüinos", 10, "Programar secuencia en PLC", "Diego", "2026-09-16", "2026-10-15", "2026-09-16", None, 45),
    ("Pingüinos", 11, "Ajuste de sensores de inserción", "Andrés", None, None, None, None, 0),
    ("Pingüinos", 12, "Diseño de HMI", "Diego", "2026-09-20", "2026-10-10", "2026-09-21", None, 60),
    ("Pingüinos", 13, "Diseño de estación de remache", "Herramientas", "2026-09-14", "2026-09-23", "2026-09-15", None, 50),
    ("Pingüinos", 14, "Diseño de bases para sensores", "Diego", "2026-09-24", "2026-09-29", "2026-09-25", None, 70),
    ("Pingüinos", 15, "Compra de aluminio para bases", "Diego", "2026-09-29", "2026-09-30", None, None, 0),
    ("Pingüinos", 16, "Llegada de material", "Compras", "2026-10-01", "2026-10-08", None, None, 0),
    ("Pingüinos", 17, "Maquinado de bases", "Maquinados", "2026-10-09", "2026-10-16", None, None, 0),
    ("Pingüinos", 18, "Ensamble de estación de remache", "Herramientas", "2026-10-12", "2026-10-23", None, None, 0),
    ("Pingüinos", 19, "Cableado de tablero", "Andrés", "2026-10-12", "2026-10-22", None, None, 0),
    ("Pingüinos", 20, "Integración de robot", "Diego", "2026-10-26", "2026-11-06", None, None, 0),
    ("Pingüinos", 21, "Pruebas de capacidad (Cpk)", "Andrés", "2026-11-09", "2026-11-13", None, None, 0),
    ("Pingüinos", 22, "Capacitación a operadores", "Diego", "2026-11-16", "2026-11-18", None, None, 0),
    ("Pingüinos", 23, "Liberación PPAP", "Diego", "2026-11-19", "2026-11-27", None, None, 0),
]

# nombre, alias (separados por |), area, correo, telefono, rol
DIRECTORIO = [
    ("Diego Araguz", "Diego|Diego A.", "Automatización", "coordinador@example.com", "+52 868 000 0001", "coordinador"),
    ("Esteban Ruiz", "Esteban", "Soldadura", "esteban.ruiz@example.com", "+52 868 000 0002", "tecnico"),
    ("Andrés Molina", "Andrés|Andres", "Automatización", "andres.molina@example.com", "+52 868 000 0003", "tecnico"),
    ("Gerardo Pérez", "Gerardo|Gerardo P", "Diseño", "gerardo.perez@example.com", "+52 868 000 0004", "disenador"),
    ("Fernando López", "Fernando", "Herramientas", "fernando.lopez@example.com", "+52 868 000 0005", "tecnico"),
    ("Elena Sáenz", "Elena", "Herramientas", "elena.saenz@example.com", "+52 868 000 0006", "tecnico"),
    ("Contacto Compras", "Compras", "Compras", "compras@example.com", "+52 868 000 0007", "area"),
    ("Contacto Herramientas", "Herramientas", "Herramientas", "herramientas@example.com", "+52 868 000 0008", "area"),
    ("Contacto Maquinados", "Maquinados", "Maquinados", "maquinados@example.com", "+52 868 000 0009", "area"),
]


def _fecha(texto: str | None) -> date | None:
    return date.fromisoformat(texto) if texto else None


def generar() -> None:
    assert len(TAREAS) == 39, len(TAREAS)
    (RAIZ / "data").mkdir(exist_ok=True)

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Programa"
    hoja.append(ENCABEZADOS)
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="1F3864")
    for proyecto, paso, actividad, resp, ip, fp, ir, fr, avance in TAREAS:
        hoja.append([proyecto, paso, actividad, resp, _fecha(ip), _fecha(fp), _fecha(ir), _fecha(fr), avance])
    for fila in hoja.iter_rows(min_row=2):
        for celda in fila[4:8]:
            celda.number_format = "yyyy-mm-dd"
    for col, ancho in zip("ABCDEFGHI", (12, 6, 46, 18, 16, 16, 14, 14, 11)):
        hoja.column_dimensions[col].width = ancho
    hoja.freeze_panes = "A2"
    libro.save(RAIZ / "data" / "timing.xlsx")

    with open(RAIZ / "data" / "directorio.csv", "w", newline="", encoding="utf-8") as f:
        escritor = csv.writer(f)
        escritor.writerow(["nombre", "alias", "area", "correo", "telefono", "rol"])
        escritor.writerows(DIRECTORIO)
    print("Datos sintéticos generados en data/: timing.xlsx (39 tareas) y directorio.csv (9 contactos)")


if __name__ == "__main__":
    generar()
