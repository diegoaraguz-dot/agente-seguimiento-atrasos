"""Pruebas del modo local (Unidad 5): política bloqueada/ajustable, guardia de salida, auditoría y
modelo servido por OVMS. No necesitan OVMS ni red."""
import json
import socket

import pytest

from agente_atrasos import guardia_salida
from agente_atrasos.auditoria import ruta_auditoria
from agente_atrasos.config import cargar_config
from agente_atrasos.guardrails import revisar_llamada
from agente_atrasos.politica import aplicar_bloqueos, cargar_politica

POLITICA = """
[bloqueada]
modo_local = true
hosts_permitidos = ["127.0.0.1", "localhost", "::1"]
herramientas_permitidas = ["consultar_atrasos", "buscar_contacto", "enviar_aviso"]
aprobacion_humana = ["enviar_aviso"]
servicios_simulados = true
trazas_remotas = false

[ajustable]
modelo = "Qwen3-4B-int4-ov"
url_ovms = "http://127.0.0.1:8000/v3"
dispositivo_declarado = "GPU"
timeout_segundos = 90
max_pasos = 6
"""


@pytest.fixture
def politica_local(tmp_path, monkeypatch):
    ruta = tmp_path / "politica.toml"
    ruta.write_text(POLITICA, encoding="utf-8")
    monkeypatch.setenv("POLITICA", str(ruta))
    yield ruta
    guardia_salida.desactivar()


def test_config_local_usa_ovms_y_ajustables(politica_local, monkeypatch):
    monkeypatch.delenv("MAX_PASOS", raising=False)  # sin .env, manda el valor ajustable de la política
    cfg = cargar_config()
    assert cfg.modo_local and cfg.modelo == "ovms:Qwen3-4B-int4-ov"
    assert cfg.url_ovms == "http://127.0.0.1:8000/v3" and cfg.dispositivo == "GPU"
    assert cfg.simular_servicios and cfg.tavily_api_key == "" and cfg.modelo_respaldo == ""
    assert cfg.timeout_modelo == 90 and cfg.max_pasos == 6


def test_ajustable_acepta_env_pero_bloqueado_no(politica_local, monkeypatch):
    monkeypatch.setenv("DISPOSITIVO", "NPU")
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("SIMULAR_SERVICIOS", "false")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-secreta")
    pol = cargar_politica()
    intentos = aplicar_bloqueos(pol)
    import os

    assert cargar_config().dispositivo == "NPU"                      # ajustable: el .env manda
    assert os.environ["LANGSMITH_TRACING"] == "false"                # bloqueado: la política manda
    assert os.environ["SIMULAR_SERVICIOS"] == "true" and os.environ["TAVILY_API_KEY"] == ""
    assert any("LANGSMITH_TRACING" in i for i in intentos)
    assert all("tvly-secreta" not in i for i in intentos)              # nunca se imprime una llave


def test_guardia_bloquea_salida_y_permite_localhost(politica_local):
    guardia_salida.activar(cargar_politica().hosts_permitidos)
    with pytest.raises(PermissionError):
        socket.getaddrinfo("smtp.gmail.com", 587)
    with pytest.raises(PermissionError):
        socket.create_connection(("api.smith.langchain.com", 443), timeout=1)
    assert socket.getaddrinfo("127.0.0.1", 8000)                     # localhost sí
    servidor = socket.socket(); servidor.bind(("127.0.0.1", 0)); servidor.listen(1)
    cliente = socket.create_connection(servidor.getsockname(), timeout=2)
    cliente.close(); servidor.close()
    eventos = [json.loads(l) for l in ruta_auditoria().read_text(encoding="utf-8").splitlines()]
    bloqueos = [e for e in eventos if e["evento"] == "salida_bloqueada"]
    assert {b["host"] for b in bloqueos} >= {"smtp.gmail.com", "api.smith.langchain.com"}


def test_politica_bloquea_herramienta_no_listada(politica_local):
    d = revisar_llamada({"id": "1", "name": "registrar_en_hoja", "args": {"filas": []}}, cargar_config(), {},
                        {"registrar_en_hoja", "consultar_atrasos"})
    assert d.estado == "bloqueada" and "política" in d.motivo


def test_modelo_ovms_apunta_a_localhost_sin_llave(politica_local):
    from agente_atrasos.grafo import crear_modelo

    cfg = cargar_config()
    modelo = crear_modelo(cfg.modelo, None, cfg.timeout_modelo, 0)
    assert modelo.model_name == "Qwen3-4B-int4-ov"
    assert str(modelo.openai_api_base).startswith("http://127.0.0.1:8000")
    assert modelo.extra_body == {"chat_template_kwargs": {"enable_thinking": False}}


async def test_auditoria_registra_turno_sin_contenido(politica_local):
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.store.memory import InMemoryStore
    from modelo_falso import ModeloGuionado, llamada, pide, responde

    from agente_atrasos.ejecucion import aprobar_todo, ejecutar_turno
    from agente_atrasos.grafo import construir_grafo

    modelo = ModeloGuionado(guion=[pide(llamada("consultar_atrasos", proyecto="Patos")), responde("8 atrasadas.")])
    grafo = construir_grafo(modelo, [], InMemorySaver(), InMemoryStore())
    await ejecutar_turno(grafo, "¿Qué tareas de Patos están atrasadas?", {"configurable": {"thread_id": "a"}}, aprobar_todo)
    texto = ruta_auditoria().read_text(encoding="utf-8")
    eventos = [json.loads(l) for l in texto.splitlines()]
    assert any(e["evento"] == "herramienta" and e["nombre"] == "consultar_atrasos" and e["estado"] == "ok" for e in eventos)
    assert "¿Qué tareas" not in texto                                 # el prompt no se guarda


def test_modo_observar_registra_sin_bloquear(politica_local):
    guardia_salida.activar(cargar_politica().hosts_permitidos, "observar")
    try:
        socket.getaddrinfo("api.smith.langchain.com", 443)
    except OSError:
        pass  # sin red en la prueba: lo importante es que la guardia NO lanzó PermissionError
    eventos = [json.loads(l) for l in ruta_auditoria().read_text(encoding="utf-8").splitlines()]
    assert any(e["evento"] == "salida_observada" and e["host"] == "api.smith.langchain.com" for e in eventos)
    assert not any(e["evento"] == "salida_bloqueada" for e in eventos)


async def test_bloque_think_se_quita_y_se_pide_no_think(politica_local):
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.store.memory import InMemoryStore
    from modelo_falso import ModeloGuionado, responde

    from agente_atrasos.ejecucion import aprobar_todo, ejecutar_turno
    from agente_atrasos.grafo import construir_grafo

    modelo = ModeloGuionado(guion=[responde("<think>razonamiento largo</think>Hay 8 tareas atrasadas en Patos.")])
    grafo = construir_grafo(modelo, [], InMemorySaver(), InMemoryStore())
    r = await ejecutar_turno(grafo, "Hola", {"configurable": {"thread_id": "t"}}, aprobar_todo)
    assert r.respuesta == "Hay 8 tareas atrasadas en Patos."
    assert modelo.mensajes_vistos[0][0].content.endswith("/no_think")


def test_modo_local_completa_aviso_con_directorio_y_excel(politica_local):
    llamada = {"id": "1", "name": "enviar_aviso",
               "args": {"destinatario": "Andrés Molina", "asunto": "Aviso", "cuerpo": "Hola"}}
    d = revisar_llamada(llamada, cargar_config(), {}, {"enviar_aviso"}, "Prepara y envía el aviso a Andrés Molina")
    assert d.estado == "requiere_aprobacion", d.motivo
    assert d.args["destinatario"] == "andres.molina@example.com"
    assert d.args["tareas"] == ["Patos 3", "Pingüinos 9"]  # de más a menos días
    assert "Patos 3" in d.args["cuerpo"] and "Pingüinos 9" in d.args["cuerpo"]
    assert any("directorio" in c for c in d.cambios) and any("Excel" in c for c in d.cambios)


def test_modo_local_no_inventa_destinatarios(politica_local):
    llamada = {"id": "1", "name": "enviar_aviso",
               "args": {"destinatario": "Juan Desconocido", "asunto": "Aviso", "cuerpo": "Hola, tienes tareas.", "tareas": ["Patos 1"]}}
    d = revisar_llamada(llamada, cargar_config(), {}, {"enviar_aviso"}, "Envía el aviso a Juan")
    assert d.estado == "bloqueada" and "destinatario" in d.motivo


async def test_modo_local_cierra_tras_envio_aprobado_sin_mas_llamadas(politica_local):
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.store.memory import InMemoryStore
    from modelo_falso import ModeloGuionado, llamada, pide, responde

    from agente_atrasos.ejecucion import aprobar_todo, ejecutar_turno
    from agente_atrasos.grafo import construir_grafo

    modelo = ModeloGuionado(guion=[pide(llamada("buscar_contacto", nombre="Andrés Molina")),
                                   pide(llamada("enviar_aviso", destinatario="Andrés Molina", asunto="Aviso", cuerpo="Hola")),
                                   pide(llamada("consultar_atrasos", proyecto="todos"))], repetir_ultimo=True)
    grafo = construir_grafo(modelo, [], InMemorySaver(), InMemoryStore())
    r = await ejecutar_turno(grafo, "Prepara y envía el aviso a Andrés Molina", {"configurable": {"thread_id": "c"}}, aprobar_todo)
    assert modelo.llamadas_recibidas == 2                      # sin vueltas después del envío
    assert "Aviso enviado" in r.respuesta and "Patos 3, Pingüinos 9" in r.respuesta


async def test_modo_local_corta_repeticion_exitosa(politica_local):
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.store.memory import InMemoryStore
    from modelo_falso import ModeloGuionado, llamada, pide

    from agente_atrasos.ejecucion import aprobar_todo, ejecutar_turno
    from agente_atrasos.grafo import construir_grafo

    modelo = ModeloGuionado(guion=[pide(llamada("consultar_atrasos", proyecto="Patos"))], repetir_ultimo=True)
    grafo = construir_grafo(modelo, [], InMemorySaver(), InMemoryStore())
    r = await ejecutar_turno(grafo, "¿Qué hay atrasado en Patos?", {"configurable": {"thread_id": "r"}}, aprobar_todo)
    assert modelo.llamadas_recibidas == 2 and "Tareas atrasadas (Patos" in r.respuesta
