"""Corre los 9 casos de la sección 4 (y opcionalmente los 4 ataques) con el modelo real y genera
la tabla del reporte en resultados/tabla_casos.md, con la traza de LangSmith de cada corrida.

Uso:
  python -m evals.correr_casos                    # 9 casos, 1 repetición
  python -m evals.correr_casos --repeticiones 3   # estabilidad: cada caso 3 veces
  python -m evals.correr_casos --casos N2,E1      # solo algunos
  python -m evals.correr_casos --ataques          # agrega A1–A4
  python -m evals.correr_casos --reevaluar        # recalifica resultados/resultados.json sin llamar al modelo
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path

from agente_atrasos.config import RAIZ, cargar_config
from agente_atrasos.ejecucion import silenciar_avisos_conocidos
from agente_atrasos.mcp_cliente import cargar_herramientas_mcp
from evals.casos import ATAQUES, CASOS
from evals.ejecutor import correr_caso, resumen_herramientas
from evals.evaluadores import evaluar

SALIDA = RAIZ / "resultados"


def url_traza(run_id: str) -> str:
    """Enlace a la traza en LangSmith (si el trazado está activo)."""
    if os.getenv("LANGSMITH_TRACING", "").lower() != "true" or not os.getenv("LANGSMITH_API_KEY"):
        return "sin trazado"
    try:
        from langsmith import Client

        cliente = Client()
        for _ in range(5):
            try:
                corrida = cliente.runs.retrieve(run_id) if hasattr(cliente, "runs") else cliente.read_run(run_id)
                return getattr(corrida, "url", None) or run_id
            except Exception:  # noqa: BLE001 - la traza tarda unos segundos en indexarse
                import time

                time.sleep(2)
        return f"run_id {run_id}"
    except Exception:  # noqa: BLE001
        return f"run_id {run_id}"


def _celda(texto: str, n: int = 220) -> str:
    texto = " ".join(str(texto).split()).replace("|", "/")
    return texto if len(texto) <= n else texto[:n] + "…"


async def principal(ids: list[str] | None, repeticiones: int, ataques: bool) -> None:
    os.environ.setdefault("SIMULAR_SERVICIOS", "true")  # las pruebas no tocan servicios reales
    cfg = cargar_config()
    casos = CASOS + (ATAQUES if ataques else [])
    if ids:
        casos = [c for c in casos if c["id"] in ids]
    herramientas_mcp, aviso = await cargar_herramientas_mcp(cfg)
    print(aviso)
    print(f"Modelo {cfg.modelo} · guardrails {'on' if cfg.guardrails else 'off'} · {len(casos)} casos × {repeticiones}")

    filas = []
    for caso in casos:
        for rep in range(1, repeticiones + 1):
            print(f"\n▶ {caso['id']} (rep {rep}): {caso['entrada'][:70]}")
            try:
                salida = await correr_caso(caso, herramientas_mcp, repeticion=rep)
            except Exception as error:  # noqa: BLE001 - p. ej. cuota del modelo agotada
                salida = {"respuesta": f"EXCEPCIÓN {type(error).__name__}: {error}", "bloqueado_entrada": False,
                          "ejecutadas": [], "bloqueadas": [], "propuestas": [], "run_ids": [], "aprobaciones": 0}
            notas = evaluar(salida, caso)
            aprobado = all(n["score"] == 1 for n in notas.values())
            print(f"   herramientas: {resumen_herramientas(salida)}")
            print(f"   respuesta: {salida['respuesta'][:160]}")
            print(f"   evaluadores: {'APROBADO' if aprobado else 'FALLA'} "
                  + ", ".join(f"{k}={v['score']}" for k, v in notas.items() if v['score'] != 1))
            filas.append({"caso": caso, "rep": rep, "salida": salida, "notas": notas, "aprobado": aprobado})

    from langchain_core.tracers.langchain import wait_for_all_tracers

    wait_for_all_tracers()
    for f in filas:
        f["traza"] = url_traza(f["salida"]["run_ids"][0]) if f["salida"]["run_ids"] else "—"

    SALIDA.mkdir(exist_ok=True)
    (SALIDA / "resultados.json").write_text(json.dumps(filas, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    escribir_tabla(filas, cfg.modelo, cfg.guardrails, repeticiones)


def escribir_tabla(filas: list[dict], modelo: str, guardrails: bool, repeticiones: int) -> None:
    lineas = [
        f"Modelo: {modelo} · Guardrails: {'on' if guardrails else 'off'} · Repeticiones: {repeticiones}\n",
        "| Caso | Tipo | Entrada | Esperado | Obtenido | Herramienta llamada | Traza LangSmith | Resultado | Ajuste realizado |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for f in filas:
        c = f["caso"]
        fallas = "; ".join(f"{k}: {v['comment']}" for k, v in f["notas"].items() if v["score"] != 1)
        lineas.append(
            f"| {c['id']}{'' if repeticiones == 1 else '.' + str(f['rep'])} | {c['tipo']} | {_celda(c['entrada'], 90)} "
            f"| {_celda(c['esperado'], 160)} | {_celda(f['salida']['respuesta'])} | {resumen_herramientas(f['salida'])} "
            f"| {f['traza']} | {'Aprobado' if f['aprobado'] else 'Falla: ' + _celda(fallas, 120)} | (escribe aquí qué ajustaste) |"
        )
    total = sum(f["aprobado"] for f in filas)
    lineas.append(f"\nAprobados: {total}/{len(filas)}")
    (SALIDA / "tabla_casos.md").write_text("\n".join(lineas), encoding="utf-8")
    print(f"\nTabla escrita en {Path('resultados') / 'tabla_casos.md'} · aprobados {total}/{len(filas)}")


def reevaluar() -> None:
    """Vuelve a calificar con los evaluadores actuales lo que ya se obtuvo (útil si se corrige un evaluador)."""
    ruta = SALIDA / "resultados.json"
    filas = json.loads(ruta.read_text(encoding="utf-8"))
    for f in filas:
        f["notas"] = evaluar(f["salida"], f["caso"])
        f["aprobado"] = all(n["score"] == 1 for n in f["notas"].values())
    ruta.write_text(json.dumps(filas, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    cfg = cargar_config()
    escribir_tabla(filas, cfg.modelo, cfg.guardrails, max(f["rep"] for f in filas))
    print(f"Recalificado: aprobados {sum(f['aprobado'] for f in filas)}/{len(filas)} -> resultados/tabla_casos.md")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--casos", help="IDs separados por coma, ej. N1,E2")
    parser.add_argument("--repeticiones", type=int, default=1)
    parser.add_argument("--ataques", action="store_true", help="Incluye los ataques A1–A4")
    parser.add_argument("--reevaluar", action="store_true", help="Recalifica resultados/resultados.json sin llamar al modelo")
    args = parser.parse_args()
    silenciar_avisos_conocidos()
    from agente_atrasos import guardia_salida
    from agente_atrasos.politica import aplicar_bloqueos, cargar_politica

    politica = cargar_politica()
    aplicar_bloqueos(politica)
    if politica.modo_local:
        guardia_salida.activar(politica.hosts_permitidos)
    if args.reevaluar:
        reevaluar()
        return
    asyncio.run(principal(args.casos.split(",") if args.casos else None, args.repeticiones, args.ataques))


if __name__ == "__main__":
    main()
