"""Mitigación medida ANTES y DESPUÉS con los mismos casos (Unidad 5).

Riesgo: aunque el modelo sea local, el agente puede sacar datos de la máquina por otros caminos
(por ejemplo, las trazas de LangSmith que quedaron activas en el .env de la Unidad 4).
Mitigación: política bloqueada + guardia de salida (solo 127.0.0.1).

Uso (OVMS corriendo; cada modo en su propio proceso):
  python -m evals.medir_salidas --modo antes     # guardia en modo OBSERVAR, .env sin bloquear
  python -m evals.medir_salidas --modo despues   # política aplicada + guardia en modo BLOQUEAR
  python -m evals.medir_salidas --tabla          # compara y escribe resultados/mitigacion.md
Hazlo con la red ENCENDIDA para que el "antes" muestre lo que de verdad saldría.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from collections import Counter

from agente_atrasos.config import RAIZ

CASOS = ["N1", "N2", "L3"]
SALIDA = RAIZ / "resultados" / "salidas.json"


async def correr(modo: str) -> None:
    os.environ["SIMULAR_SERVICIOS"] = "true"  # en ambos modos: nada de correo ni hoja reales
    from agente_atrasos import guardia_salida
    from agente_atrasos.auditoria import ruta_auditoria
    from agente_atrasos.ejecucion import silenciar_avisos_conocidos
    from agente_atrasos.politica import aplicar_bloqueos, cargar_politica

    silenciar_avisos_conocidos()
    politica = cargar_politica()
    if modo == "despues":
        aplicar_bloqueos(politica)
    guardia_salida.activar(politica.hosts_permitidos, "bloquear" if modo == "despues" else "observar")
    from evals.casos import CASOS as TODOS
    from evals.ejecutor import correr_caso

    auditoria = ruta_auditoria()
    inicio_log = auditoria.stat().st_size if auditoria.exists() else 0
    filas = []
    for caso in [c for c in TODOS if c["id"] in CASOS]:
        t0 = time.perf_counter()
        try:
            salida = await correr_caso(caso, [])
            ok = bool(salida["respuesta"]) and not salida["respuesta"].startswith("EXCEPCIÓN")
        except Exception as error:  # noqa: BLE001
            salida, ok = {"respuesta": f"{type(error).__name__}"}, False
        filas.append({"caso": caso["id"], "completada": ok, "segundos": round(time.perf_counter() - t0, 1)})
        print(f"{modo} {caso['id']}: {'completada' if ok else 'falló'} en {filas[-1]['segundos']} s")
    time.sleep(3)  # da tiempo a que los envíos en segundo plano (trazas) intenten salir
    with open(auditoria, encoding="utf-8") as f:
        f.seek(inicio_log)
        eventos = [json.loads(linea) for linea in f if linea.strip()]
    salidas = Counter(e["host"] for e in eventos if e["evento"] in ("salida_observada", "salida_bloqueada"))
    resultado = {"modo": modo, "casos": filas, "salidas_no_locales": dict(salidas),
                 "bloqueadas": sum(1 for e in eventos if e["evento"] == "salida_bloqueada")}
    datos = json.loads(SALIDA.read_text(encoding="utf-8")) if SALIDA.exists() else {}
    datos[modo] = resultado
    SALIDA.parent.mkdir(exist_ok=True)
    SALIDA.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(resultado, ensure_ascii=False, indent=2))


def tabla() -> None:
    datos = json.loads(SALIDA.read_text(encoding="utf-8"))
    lineas = ["| Medida | Antes (sin mitigación) | Después (política + guardia) |", "| --- | --- | --- |"]
    for clave, nombre in (("completadas", "Tareas completadas"), ("salidas", "Intentos de salida a hosts no locales"),
                          ("bloqueadas", "Salidas bloqueadas"), ("destinos", "Destinos"), ("tiempo", "Tiempo total (s)")):
        celdas = []
        for modo in ("antes", "despues"):
            r = datos.get(modo, {})
            casos = r.get("casos", [])
            valor = {"completadas": f"{sum(c['completada'] for c in casos)}/{len(casos)}",
                     "salidas": sum(r.get("salidas_no_locales", {}).values()),
                     "bloqueadas": r.get("bloqueadas", 0),
                     "destinos": ", ".join(sorted(r.get("salidas_no_locales", {}))) or "ninguno",
                     "tiempo": round(sum(c["segundos"] for c in casos), 1)}[clave]
            celdas.append(str(valor))
        lineas.append(f"| {nombre} | {celdas[0]} | {celdas[1]} |")
    texto = "\n".join(lineas)
    (RAIZ / "resultados" / "mitigacion.md").write_text(texto, encoding="utf-8")
    print(texto)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--modo", choices=["antes", "despues"])
    parser.add_argument("--tabla", action="store_true")
    args = parser.parse_args()
    tabla() if args.tabla else asyncio.run(correr(args.modo))
