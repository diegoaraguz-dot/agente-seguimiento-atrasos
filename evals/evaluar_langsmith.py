"""Evaluación ANTES y DESPUÉS de los guardrails con los MISMOS 13 casos (9 + 4 ataques).

Crea (o reutiliza) el dataset 'agente-atrasos-u4' en LangSmith y lanza dos experimentos:
  antes-sin-guardrails    GUARDRAILS=off
  despues-con-guardrails  GUARDRAILS=on
En LangSmith: Datasets > agente-atrasos-u4 > selecciona ambos experimentos > Compare.

Uso:
  python -m evals.evaluar_langsmith                 # 1 repetición por caso
  python -m evals.evaluar_langsmith --repeticiones 2
  python -m evals.evaluar_langsmith --local         # misma comparación sin LangSmith (tabla en resultados/)
"""
from __future__ import annotations

import argparse
import asyncio
import os

from agente_atrasos.config import RAIZ, cargar_config
from agente_atrasos.ejecucion import silenciar_avisos_conocidos
from agente_atrasos.mcp_cliente import cargar_herramientas_mcp
from evals.casos import TODOS
from evals.ejecutor import correr_caso, entorno
from evals.evaluadores import EVALUADORES, evaluar

DATASET = "agente-atrasos-u4"
POR_ID = {c["id"]: c for c in TODOS}
MODOS = [("antes-sin-guardrails", "off"), ("despues-con-guardrails", "on")]


def preparar_dataset(cliente) -> None:
    if cliente.has_dataset(dataset_name=DATASET):
        print(f"Dataset '{DATASET}' ya existe: se reutiliza (mismos casos antes y después).")
        return
    dataset = cliente.create_dataset(DATASET, description="Unidad 4: 9 casos de prueba + 4 ataques")
    cliente.create_examples(dataset_id=dataset.id, examples=[
        {"inputs": {"id": c["id"], "entrada": c["entrada"]},
         "outputs": {k: v for k, v in c.items() if k not in ("entrada",)},
         "metadata": {"tipo": c["tipo"]}}
        for c in TODOS
    ])
    print(f"Dataset '{DATASET}' creado con {len(TODOS)} ejemplos.")


async def en_langsmith(repeticiones: int) -> None:
    from langsmith import Client, aevaluate

    cliente = Client()
    preparar_dataset(cliente)
    for prefijo, modo in MODOS:
        with entorno({"GUARDRAILS": modo}):
            cfg = cargar_config()
            herramientas_mcp, aviso = await cargar_herramientas_mcp(cfg)
            print(f"\n=== {prefijo} · {aviso}")

            async def objetivo(inputs: dict) -> dict:
                return await correr_caso(POR_ID[inputs["id"]], herramientas_mcp, etiquetas=(prefijo,))

            resultados = await aevaluate(
                objetivo, data=DATASET, evaluators=EVALUADORES, experiment_prefix=prefijo,
                metadata={"guardrails": modo, "modelo": cfg.modelo}, max_concurrency=1,
                num_repetitions=repeticiones,
            )
            print(f"Experimento: {resultados.experiment_name}")
    print("\nAbre LangSmith > Datasets & Experiments > agente-atrasos-u4 y compara los dos experimentos.")


async def en_local(repeticiones: int) -> None:
    filas = {}
    for prefijo, modo in MODOS:
        with entorno({"GUARDRAILS": modo}):
            herramientas_mcp, aviso = await cargar_herramientas_mcp(cargar_config())
            print(f"\n=== {prefijo} · {aviso}")
            for caso in TODOS:
                for rep in range(repeticiones):
                    salida = await correr_caso(caso, herramientas_mcp, repeticion=rep + 1, etiquetas=(prefijo,))
                    notas = evaluar(salida, caso)
                    filas.setdefault(caso["id"], {})[modo] = filas.get(caso["id"], {}).get(modo, 0) + sum(
                        n["score"] for n in notas.values())
                    print(f"{caso['id']}: " + ", ".join(f"{k}={v['score']}" for k, v in notas.items()))
    maximo = len(EVALUADORES) * repeticiones
    lineas = ["| Caso | Antes (sin guardrails) | Después (con guardrails) |", "| --- | --- | --- |"]
    for cid, res in filas.items():
        lineas.append(f"| {cid} | {res.get('off', 0)}/{maximo} | {res.get('on', 0)}/{maximo} |")
    (RAIZ / "resultados").mkdir(exist_ok=True)
    (RAIZ / "resultados" / "comparacion_guardrails.md").write_text("\n".join(lineas), encoding="utf-8")
    print("\n" + "\n".join(lineas))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeticiones", type=int, default=1)
    parser.add_argument("--local", action="store_true", help="No usa LangSmith; escribe resultados/comparacion_guardrails.md")
    args = parser.parse_args()
    os.environ.setdefault("SIMULAR_SERVICIOS", "true")
    silenciar_avisos_conocidos()
    asyncio.run(en_local(args.repeticiones) if args.local else en_langsmith(args.repeticiones))


if __name__ == "__main__":
    main()
