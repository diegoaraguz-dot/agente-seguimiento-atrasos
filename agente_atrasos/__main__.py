"""CLI del agente:  python -m agente_atrasos [--hilo ID] [--usuario NOMBRE]

Comandos dentro de la conversación:
  /salir            termina (la memoria queda guardada en estado/)
  /nuevo            empieza un hilo nuevo (la memoria de largo plazo se conserva)
  /memoria          muestra la memoria de largo plazo del usuario
  /paro             activa el paro de emergencia (bloquea acciones externas)
  /reanudar         desactiva el paro de emergencia
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import uuid

from . import guardia_salida
from .auditoria import auditar
from .config import cargar_config
from .politica import aplicar_bloqueos, cargar_politica
from .ejecucion import ejecutar_turno, silenciar_avisos_conocidos
from .grafo import construir_grafo, crear_modelo
from .mcp_cliente import cargar_herramientas_mcp
from .memoria import abrir_memoria

from . import VERSION


def _corto(valor, n: int = 160) -> str:
    texto = json.dumps(valor, ensure_ascii=False) if not isinstance(valor, str) else valor
    return texto if len(texto) <= n else texto[:n] + "…"


MODELO_PRINCIPAL = ""


def observador(tipo: str, datos) -> None:
    if tipo == "modelo":
        if MODELO_PRINCIPAL and not str(datos).endswith(MODELO_PRINCIPAL) and MODELO_PRINCIPAL not in str(datos):
            print(f"  [respaldo] respondió {datos} (el modelo principal falló o está saturado)")
        return
    if tipo == "propuesta":
        print(f"  [herramienta] {datos['name']}({_corto(datos['args'])})")
    elif tipo == "resultado":
        marca = "error" if datos["estado"] == "error" else "ok"
        print(f"  [{marca}] {datos['nombre']} -> {_corto(datos['salida'])}")
    elif tipo == "bloqueo":
        print(f"  [bloqueada] {datos['nombre']}: {datos['motivo']}")


ESPERA_HUMANA = {"segundos": 0.0}


async def aprobador_consola(solicitud: dict) -> dict:
    import time

    inicio_espera = time.perf_counter()
    print("\n=== APROBACIÓN HUMANA REQUERIDA ===")
    respuesta = {}
    for s in solicitud["solicitudes"]:
        print(f"\nPara: {s.get('destinatario')}\nAsunto: {s.get('asunto')}\nTareas: {s.get('tareas')}\n---\n{s.get('cuerpo')}\n---")
        opcion = (await asyncio.to_thread(input, "¿Enviar? [a]probar / [r]echazar / [c]omentar y rechazar: ")).strip().lower()
        if opcion.startswith("a"):
            respuesta[s["id"]] = "aprobar"
        elif opcion.startswith("c"):
            comentario = await asyncio.to_thread(input, "Comentario para el agente: ")
            respuesta[s["id"]] = {"decision": "rechazar", "comentario": comentario}
        else:
            respuesta[s["id"]] = "rechazar"
    print("===================================\n")
    ESPERA_HUMANA["segundos"] += time.perf_counter() - inicio_espera
    return respuesta


async def principal(hilo: str | None, usuario: str) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    silenciar_avisos_conocidos()
    politica = cargar_politica()
    intentos = aplicar_bloqueos(politica)  # antes de cualquier cliente de red
    if politica.modo_local:
        guardia_salida.activar(politica.hosts_permitidos)
    cfg = cargar_config()
    global MODELO_PRINCIPAL
    MODELO_PRINCIPAL = cfg.modelo.split(":")[-1]
    print(f"Agente de seguimiento de atrasos v{VERSION} · modelo {cfg.modelo} · fecha de corte {cfg.fecha_corte}")
    if cfg.modo_local:
        print(f"MODO LOCAL · inferencia en OVMS {cfg.url_ovms} · dispositivo declarado {cfg.dispositivo}")
        print(f"Guardia de salida activa: solo {', '.join(politica.hosts_permitidos)} · política {politica.origen}")
        for intento in intentos:
            print(f"  [política] {intento}")
            auditar("politica_override_ignorado", detalle=intento)
    auditar("inicio", version=VERSION, modelo=cfg.modelo, modo_local=cfg.modo_local, dispositivo=cfg.dispositivo,
            url_ovms=cfg.url_ovms, guardia_salida=guardia_salida.activa(), servicios_simulados=cfg.simular_servicios)
    print(f"Guardrails: {'activos' if cfg.guardrails else 'DESACTIVADOS'} · servicios {'simulados' if cfg.simular_servicios else 'reales'}"
          + (f" · respaldo {cfg.modelo_respaldo}" if cfg.modelo_respaldo else ""))
    faltan = cfg.faltantes()
    if faltan:
        print("Aviso de configuración (revisa tu .env):", ", ".join(faltan))
    if cfg.correo_redirigir_a:
        print("Modo prueba de correo: todos los avisos se redirigen a la dirección de CORREO_REDIRIGIR_A")

    herramientas_mcp, aviso_mcp = await cargar_herramientas_mcp(cfg)
    print(aviso_mcp)

    try:
        modelo = crear_modelo(cfg.modelo, cfg.temperatura, cfg.timeout_modelo, cfg.reintentos_internos)
        respaldo = crear_modelo(cfg.modelo_respaldo, cfg.temperatura, cfg.timeout_modelo, cfg.reintentos_internos) if cfg.modelo_respaldo else None
    except Exception as error:  # noqa: BLE001 - típico: falta la llave del modelo en .env
        print(f"No pude crear el modelo {cfg.modelo}: {str(error).splitlines()[0][:200]}")
        print("Revisa GOOGLE_API_KEY (o GROQ_API_KEY y LLM_MODEL) en tu archivo .env y vuelve a intentar.")
        sys.exit(1)

    async with abrir_memoria(cfg) as (checkpointer, store):
        grafo = construir_grafo(modelo, herramientas_mcp, checkpointer, store, modelo_respaldo=respaldo)
        hilo = hilo or f"hilo-{uuid.uuid4().hex[:8]}"
        print(f"Hilo: {hilo}  (para retomarlo después de reiniciar: python -m agente_atrasos --hilo {hilo})")
        estado_previo = await grafo.aget_state({"configurable": {"thread_id": hilo}})
        if estado_previo.values.get("messages"):
            print(f"Hilo retomado con {len(estado_previo.values['messages'])} mensajes guardados.")
        print("Escribe tu solicitud (/salir para terminar).\n")

        while True:
            try:
                texto = await asyncio.to_thread(input, "tú> ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            comando = texto.strip().lower()
            if comando in {"/salir", "/exit"}:
                break
            if comando == "/nuevo":
                hilo = f"hilo-{uuid.uuid4().hex[:8]}"
                print(f"Hilo nuevo: {hilo}")
                continue
            if comando == "/memoria":
                for r in await store.asearch(("memoria", usuario), limit=50):
                    print(f"  {r.key}: {r.value['valor']} ({r.value['fecha']})")
                continue
            if comando == "/paro":
                cfg.archivo_paro.parent.mkdir(parents=True, exist_ok=True)
                cfg.archivo_paro.touch()
                print("Paro de emergencia ACTIVO: no se enviarán correos ni se escribirá en servicios externos.")
                continue
            if comando == "/reanudar":
                cfg.archivo_paro.unlink(missing_ok=True)
                print("Paro de emergencia desactivado.")
                continue

            config = {
                "configurable": {"thread_id": hilo, "usuario_id": usuario},
                "tags": ["u4", "cli", f"guardrails-{'on' if cfg.guardrails else 'off'}"],
                "metadata": {"version_agente": VERSION, "modelo": cfg.modelo, "usuario": usuario,
                             "fecha_corte": cfg.fecha_corte.isoformat()},
                "run_name": "agente_atrasos",
            }
            import time

            inicio = time.perf_counter()
            ESPERA_HUMANA["segundos"] = 0.0
            try:
                resultado = await ejecutar_turno(grafo, texto, config, aprobador_consola, observador)
            except Exception as error:  # noqa: BLE001 - p. ej. cuota del modelo agotada tras reintentos
                auditar("turno", hilo=hilo, estado="error", error=type(error).__name__,
                        segundos=round(time.perf_counter() - inicio, 2))
                print(f"agente> No pude completar el turno ({type(error).__name__}: {error}). El hilo quedó guardado.")
                continue
            espera = round(ESPERA_HUMANA["segundos"], 2)
            segundos = round(time.perf_counter() - inicio - espera, 2)
            auditar("turno", hilo=hilo, estado="ok", segundos=segundos, espera_humana=espera,
                    herramientas=resultado.nombres_ejecutados,
                    bloqueadas=[b["nombre"] for b in resultado.bloqueadas], modelo=cfg.modelo)
            print(f"agente> {resultado.respuesta}")
            print(f"  [latencia] {segundos} s · {cfg.modelo}" + (f" en {cfg.dispositivo}" if cfg.modo_local else "")
                  + (f" (+{espera} s esperando tu aprobación)" if espera else "") + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Agente de seguimiento de tareas atrasadas (LangGraph)")
    parser.add_argument("--hilo", help="ID de un hilo existente para retomarlo")
    parser.add_argument("--usuario", default="coordinador", help="Usuario para la memoria de largo plazo")
    args = parser.parse_args()
    try:
        asyncio.run(principal(args.hilo, args.usuario))
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
