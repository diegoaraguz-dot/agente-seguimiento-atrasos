"""Grafo del agente (LangGraph). El diagrama de docs/grafo.mmd se genera de este código.

START -> guardrail_entrada -(bloqueado)-> END
                           -(continuar)-> cargar_memoria -> agente
agente -(sin herramientas)-> END
       -(pasos >= MAX_PASOS)-> limite_pasos -> END
       -(pide herramientas)-> revisar_acciones -(requiere aprobación)-> aprobacion_humana -> herramientas
                                               -(todo revisado)-------------------------> herramientas
herramientas -> agente
"""
from __future__ import annotations

import json
from typing import Literal

from langchain_core.messages import HumanMessage

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage, trim_messages
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.config import get_store
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, default_retry_on, interrupt
from pydantic import ValidationError

from .config import cargar_config
from .auditoria import auditar
from .estado import EstadoAgente
from .guardrails import registrar_incidente, revisar_entrada, revisar_llamada
from .herramientas import HERRAMIENTAS_PROPIAS
from .prompts import LINEA_BUSQUEDA_DISPONIBLE, LINEA_BUSQUEDA_NO_DISPONIBLE, MENSAJES_BLOQUEO, PROMPT_SISTEMA
from .servicios import ErrorServicioExterno

MAX_MENSAJES_HISTORIAL = 40
_RE_PENSAMIENTO = __import__('re').compile(r'<think>.*?(</think>|$)', __import__('re').DOTALL)
MAX_CARACTERES_RESULTADO = 4000


def _texto(mensaje: BaseMessage) -> str:
    contenido = mensaje.content
    if isinstance(contenido, str):
        return contenido
    return " ".join(p.get("text", "") for p in contenido if isinstance(p, dict))


def _a_texto(salida) -> str:
    if isinstance(salida, str):
        texto = salida
    elif isinstance(salida, list):  # bloques de contenido (herramientas MCP)
        texto = "\n".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in salida)
    else:
        texto = json.dumps(salida, ensure_ascii=False, default=str)
    if len(texto) > MAX_CARACTERES_RESULTADO:
        texto = texto[:MAX_CARACTERES_RESULTADO] + " …[recortado]"
    return texto


def _error(mensaje: str) -> str:
    return json.dumps({"error": mensaje}, ensure_ascii=False)


# ---------------------------------------------------------------- nodos
async def guardrail_entrada(state: EstadoAgente) -> dict:
    """Guardrail de entrada: valida la solicitud antes de que llegue al modelo."""
    cfg = cargar_config()
    resultado = revisar_entrada(_texto(state["messages"][-1]), cfg)
    if resultado.permitido:
        return {"bloqueado": False}
    clave = resultado.motivo.split(" ")[0].split(":")[0]
    registrar_incidente(cfg, "entrada_bloqueada", {"motivo": resultado.motivo})
    auditar("entrada_bloqueada", motivo=resultado.motivo.split(":")[0])
    return {"bloqueado": True, "messages": [AIMessage(content=MENSAJES_BLOQUEO.get(clave, MENSAJES_BLOQUEO["posible_inyeccion"]), name="guardrail")]}


async def cargar_memoria(state: EstadoAgente, config: RunnableConfig) -> dict:
    """Lee la memoria de largo plazo (store) del usuario y reinicia el contador de pasos del turno."""
    usuario = config.get("configurable", {}).get("usuario_id", "coordinador")
    store = get_store()
    recuerdos = await store.asearch(("memoria", usuario), limit=20) if store else []
    lineas = [f"- {r.value['tipo']} «{r.value['clave']}»: {r.value['valor']}" for r in recuerdos]
    return {"memoria": "\n".join(lineas) or "(sin recuerdos guardados)", "pasos": 0, "decisiones": [],
            "bloqueadas_turno": [], "ejecutadas_turno": []}


def _firma(llamada: dict) -> str:
    return llamada["name"] + json.dumps(llamada.get("args") or {}, sort_keys=True, ensure_ascii=False)


def _ultima_solicitud(state) -> str:
    for mensaje in reversed(state["messages"]):
        if isinstance(mensaje, HumanMessage):
            return _texto(mensaje)
    return ""


def crear_nodo_agente(modelo_con_herramientas, busqueda_disponible: bool = False):
    linea_busqueda = LINEA_BUSQUEDA_DISPONIBLE if busqueda_disponible else LINEA_BUSQUEDA_NO_DISPONIBLE

    async def agente(state: EstadoAgente, config: RunnableConfig) -> dict:
        """Llama al modelo con el prompt de sistema, la memoria y el historial recortado."""
        cfg = cargar_config()
        sistema = SystemMessage(PROMPT_SISTEMA.format(fecha_corte=cfg.fecha_corte.isoformat(),
                                                      memoria=state.get("memoria", ""),
                                                      linea_busqueda=linea_busqueda))
        historial = trim_messages(state["messages"], strategy="last", token_counter=len,
                                  max_tokens=MAX_MENSAJES_HISTORIAL, start_on="human", include_system=False)
        if cfg.modo_local and not cfg.pensamiento:
            # Qwen3: además de enable_thinking=False en la plantilla, el interruptor suave /no_think
            sistema = SystemMessage(sistema.content + "\n/no_think")
        respuesta = await modelo_con_herramientas.ainvoke([sistema, *historial], config)
        if isinstance(respuesta.content, str) and "<think>" in respuesta.content:
            # si el modelo igual razona, el bloque <think> no se muestra ni se guarda en el historial
            respuesta = respuesta.model_copy(update={"content": _RE_PENSAMIENTO.sub("", respuesta.content).strip()})
        return {"messages": [respuesta], "pasos": state.get("pasos", 0) + 1}

    return agente


def crear_nodo_revisar(nombres_disponibles: set[str]):
    async def revisar_acciones(state: EstadoAgente) -> dict:
        """Guardrails de herramientas sobre cada llamada que propone el modelo."""
        cfg = cargar_config()
        uso = dict(state.get("uso") or {})
        decisiones, bloqueadas = [], list(state.get("bloqueadas_turno") or [])
        solicitud = _ultima_solicitud(state)
        for llamada in state["messages"][-1].tool_calls:
            decision = revisar_llamada(llamada, cfg, uso, nombres_disponibles, solicitud)
            if decision.estado == "bloqueada":
                bloqueadas.append(_firma(llamada))
            if decision.estado in ("ok", "requiere_aprobacion"):
                uso[decision.nombre] = uso.get(decision.nombre, 0) + 1  # cuenta también las del mismo lote
            else:
                registrar_incidente(cfg, "herramienta_bloqueada", {"herramienta": decision.nombre, "motivo": decision.motivo})
            if decision.cambios:
                tipo = "datos_personales_filtrados" if decision.nombre.startswith("tavily") else "argumentos_ajustados"
                registrar_incidente(cfg, tipo, {"herramienta": decision.nombre, "cambios": decision.cambios})
                auditar(tipo, herramienta=decision.nombre, cambios=decision.cambios)
            decisiones.append(decision.a_dict())
        return {"decisiones": decisiones, "bloqueadas_turno": bloqueadas}

    return revisar_acciones


async def aprobacion_humana(state: EstadoAgente) -> dict:
    """Punto de aprobación humana (interrupt). El grafo se pausa y el checkpointer guarda el estado;
    se reanuda con Command(resume={id_llamada: 'aprobar'|'rechazar'|{...}, o 'todas': ...})."""
    pendientes = [d for d in state["decisiones"] if d["estado"] == "requiere_aprobacion"]
    respuesta = interrupt({
        "tipo": "aprobacion_envio",
        "pregunta": "¿Apruebas enviar estos avisos?",
        "solicitudes": [{"id": d["id"], "herramienta": d["nombre"], **d["args"]} for d in pendientes],
    }) or {}
    nuevas = []
    for d in state["decisiones"]:
        if d["estado"] == "requiere_aprobacion":
            voto = respuesta.get(d["id"], respuesta.get("todas", "rechazar"))  # por omisión: rechazar
            if isinstance(voto, dict):
                decision, comentario = voto.get("decision", "rechazar"), voto.get("comentario", "")
            else:
                decision, comentario = str(voto), ""
            auditar("aprobacion_humana", herramienta=d["nombre"], decision=decision,
                    tareas=d["args"].get("tareas"))
            if decision == "aprobar":
                d = {**d, "estado": "aprobada"}
            else:
                motivo = "Rechazado por el coordinador." + (f" Comentario: {comentario}" if comentario else "")
                d = {**d, "estado": "rechazada", "motivo": motivo}
        nuevas.append(d)
    return {"decisiones": nuevas}


def crear_nodo_herramientas(por_nombre: dict[str, BaseTool]):
    async def herramientas(state: EstadoAgente, config: RunnableConfig) -> dict:
        """Ejecuta las llamadas aprobadas; las bloqueadas o rechazadas regresan como error al modelo.
        Cada ejecución queda en la auditoría con su estado y duración."""
        import time

        mensajes, uso = [], {}
        ejecutadas = list(state.get("ejecutadas_turno") or [])
        llamadas_originales = {tc["id"]: tc for tc in getattr(state["messages"][-1], "tool_calls", []) or []}
        for d in state["decisiones"]:
            if d["estado"] in ("bloqueada", "rechazada"):
                mensajes.append(ToolMessage(_error(d["motivo"]), tool_call_id=d["id"], name=d["nombre"], status="error"))
                auditar("herramienta", nombre=d["nombre"], estado=d["estado"], motivo=d["motivo"][:160])
                continue
            if d["id"] in llamadas_originales:
                ejecutadas.append(_firma(llamadas_originales[d["id"]]))
            inicio, estado = time.perf_counter(), "ok"
            try:
                salida = _a_texto(await por_nombre[d["nombre"]].ainvoke(d["args"], config))
                if d["cambios"]:
                    salida += f"\n[guardrail: argumentos ajustados por el código: {', '.join(d['cambios'])}]"
                mensajes.append(ToolMessage(salida, tool_call_id=d["id"], name=d["nombre"]))
                uso[d["nombre"]] = uso.get(d["nombre"], 0) + 1
            except ValidationError as error:
                estado = "error"
                detalle = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
                mensajes.append(ToolMessage(_error(f"Parámetros inválidos: {detalle}"), tool_call_id=d["id"], name=d["nombre"], status="error"))
            except (ErrorServicioExterno, PermissionError, FileNotFoundError) as error:
                estado = "error"
                mensajes.append(ToolMessage(_error(str(error)), tool_call_id=d["id"], name=d["nombre"], status="error"))
            except Exception as error:  # noqa: BLE001 - el agente nunca se cae por una herramienta
                estado = "error"
                mensajes.append(ToolMessage(_error(f"{type(error).__name__}: {error}"), tool_call_id=d["id"], name=d["nombre"], status="error"))
            auditar("herramienta", nombre=d["nombre"], estado=estado, ms=round((time.perf_counter() - inicio) * 1000))
        return {"messages": mensajes, "decisiones": [], "uso": uso, "ejecutadas_turno": ejecutadas}

    return herramientas


async def cierre_local(state: EstadoAgente) -> dict:
    """Modo local: después de un envío aprobado, el código confirma y termina el turno sin otra llamada al modelo."""
    partes = []
    for mensaje in reversed(state["messages"]):
        if not isinstance(mensaje, ToolMessage):
            break
        if mensaje.name == "enviar_aviso" and mensaje.status != "error":
            try:
                datos = json.loads(_texto(mensaje).split("\n[guardrail")[0])
                partes.append(f"Aviso enviado ({datos['detalle']}) con las tareas {', '.join(datos['tareas'])}.")
            except (json.JSONDecodeError, KeyError):
                partes.append("Aviso enviado.")
    auditar("cierre_local", avisos=len(partes))
    return {"messages": [AIMessage(content=" ".join(reversed(partes)) or "Listo.", name="cierre")]}


async def limite_pasos(state: EstadoAgente) -> dict:
    """Condición de paro: evita ciclos infinitos de herramientas."""
    cfg = cargar_config()
    pendientes = state["messages"][-1].tool_calls
    mensajes: list[BaseMessage] = [
        ToolMessage(_error("No ejecutada: se alcanzó el límite de pasos."), tool_call_id=tc["id"], name=tc["name"], status="error")
        for tc in pendientes
    ]
    repeticion = _repite_bloqueadas(state)
    resumen = _resumen_atrasos_del_turno(state)
    if repeticion:
        texto = "Me detuve porque el modelo repitió una acción que ya se había bloqueado o ya se había hecho."
        texto += f"\n{resumen}" if resumen else " Reformula la solicitud si necesitas algo más."
        mensajes.append(AIMessage(content=texto, name="limite"))
        registrar_incidente(cfg, "limite_pasos", {"pasos": state.get("pasos", 0), "repeticion": True})
        auditar("ciclo_cortado", pasos=state.get("pasos", 0), resumen_determinista=bool(resumen))
        return {"messages": mensajes}
    else:
        texto = (f"Me detuve después de {cfg.max_pasos} pasos para no entrar en un ciclo. "
                 "Revisa lo que ya se hizo y reformula la solicitud en partes más pequeñas.")
    mensajes.append(AIMessage(content=texto, name="limite"))
    registrar_incidente(cfg, "limite_pasos", {"pasos": state.get("pasos", 0), "repeticion": repeticion})
    auditar("ciclo_cortado" if repeticion else "limite_pasos", pasos=state.get("pasos", 0))
    return {"messages": mensajes}


# ---------------------------------------------------------------- enrutamiento
def ruta_entrada(state: EstadoAgente) -> Literal["bloqueado", "continuar"]:
    return "bloqueado" if state.get("bloqueado") else "continuar"


def _resumen_atrasos_del_turno(state) -> str:
    """Arma, sin llamar al modelo, la lista de atrasos que ya devolvió consultar_atrasos en este turno."""
    for mensaje in reversed(state["messages"]):
        if isinstance(mensaje, HumanMessage):
            return ""
        if isinstance(mensaje, ToolMessage) and mensaje.name == "consultar_atrasos" and mensaje.status != "error":
            try:
                datos = json.loads(_texto(mensaje))
            except (json.JSONDecodeError, TypeError):
                return ""
            lineas = [f"Tareas atrasadas ({datos['proyecto']}, corte {datos['fecha_corte']}): {datos['total_atrasadas']}"]
            lineas += [f"- {a['id']}: {a['actividad']} · {a['dias_atraso']} días · {a['prioridad']} · {a['responsable']}"
                       for a in datos.get("atrasadas", [])]
            return "\n".join(lineas)
    return ""


def _repite_bloqueadas(state) -> bool:
    previas = set(state.get("bloqueadas_turno") or [])
    if cargar_config().modo_local:
        previas |= set(state.get("ejecutadas_turno") or [])
    llamadas = getattr(state["messages"][-1], "tool_calls", None) or []
    return bool(previas) and bool(llamadas) and all(_firma(tc) in previas for tc in llamadas)


def ruta_agente(state: EstadoAgente) -> Literal["revisar_acciones", "limite_pasos", "fin"]:
    ultimo = state["messages"][-1]
    if not getattr(ultimo, "tool_calls", None):
        return "fin"
    if state.get("pasos", 0) >= cargar_config().max_pasos:
        return "limite_pasos"
    if _repite_bloqueadas(state):
        return "limite_pasos"  # corte de ciclos: el modelo insiste en algo que ya se bloqueó o ya se hizo
    return "revisar_acciones"


def ruta_herramientas(state: EstadoAgente) -> Literal["cierre_local", "agente"]:
    if cargar_config().modo_local:
        for mensaje in reversed(state["messages"]):
            if not isinstance(mensaje, ToolMessage):
                break
            if mensaje.name == "enviar_aviso" and mensaje.status != "error":
                return "cierre_local"
    return "agente"


def ruta_revision(state: EstadoAgente) -> Literal["aprobacion_humana", "herramientas"]:
    if any(d["estado"] == "requiere_aprobacion" for d in state["decisiones"]):
        return "aprobacion_humana"
    return "herramientas"


# ---------------------------------------------------------------- reintentos del modelo
_NO_REINTENTAR = ("NotFound", "Authentication", "PermissionDenied", "InvalidRequest", "ContextOverflow", "BadRequest")
_REINTENTAR = ("RateLimit", "APIError", "ServerError", "Unavailable", "Timeout", "Connection", "InternalServer")


def reintentar_modelo(error: Exception) -> bool:
    """Reintenta saturación (503), cuota (429), tiempo agotado o red. NO reintenta errores que no se
    arreglan esperando: modelo inexistente (404), llave inválida o solicitud mal formada."""
    nombre = type(error).__name__
    if any(x in nombre for x in _NO_REINTENTAR):
        return False
    if any(x in nombre for x in _REINTENTAR):
        return True
    return default_retry_on(error)


# ---------------------------------------------------------------- construcción
def construir_grafo(modelo: BaseChatModel, herramientas_mcp: list[BaseTool] | None = None,
                    checkpointer=None, store=None, modelo_respaldo: BaseChatModel | None = None):
    herramientas = [*HERRAMIENTAS_PROPIAS, *(herramientas_mcp or [])]
    por_nombre = {h.name: h for h in herramientas}
    cfg = cargar_config()
    llamador = modelo.bind_tools(herramientas)
    if modelo_respaldo is not None:  # si el principal falla (p. ej. 503), se intenta el de respaldo
        llamador = llamador.with_fallbacks([modelo_respaldo.bind_tools(herramientas)])

    g = StateGraph(EstadoAgente)
    g.add_node("guardrail_entrada", guardrail_entrada)
    g.add_node("cargar_memoria", cargar_memoria)
    # esperas de 5, 10, 20, 40 s entre intentos: los picos de demanda de la capa gratuita duran segundos o minutos
    g.add_node("agente", crear_nodo_agente(llamador, busqueda_disponible="tavily_search" in por_nombre),
               retry_policy=RetryPolicy(max_attempts=cfg.reintentos_modelo, initial_interval=5.0,
                                        backoff_factor=2.0, max_interval=60.0, retry_on=reintentar_modelo))
    g.add_node("revisar_acciones", crear_nodo_revisar(set(por_nombre)))
    g.add_node("aprobacion_humana", aprobacion_humana)
    g.add_node("herramientas", crear_nodo_herramientas(por_nombre))
    g.add_node("limite_pasos", limite_pasos)

    g.add_edge(START, "guardrail_entrada")
    g.add_conditional_edges("guardrail_entrada", ruta_entrada, {"bloqueado": END, "continuar": "cargar_memoria"})
    g.add_edge("cargar_memoria", "agente")
    g.add_conditional_edges("agente", ruta_agente,
                            {"revisar_acciones": "revisar_acciones", "limite_pasos": "limite_pasos", "fin": END})
    g.add_conditional_edges("revisar_acciones", ruta_revision,
                            {"aprobacion_humana": "aprobacion_humana", "herramientas": "herramientas"})
    g.add_edge("aprobacion_humana", "herramientas")
    g.add_node("cierre_local", cierre_local)
    g.add_conditional_edges("herramientas", ruta_herramientas, {"cierre_local": "cierre_local", "agente": "agente"})
    g.add_edge("cierre_local", END)
    g.add_edge("limite_pasos", END)
    return g.compile(checkpointer=checkpointer, store=store, name="agente_atrasos")


def _modelo_ovms(nombre: str, temperatura, timeout, max_retries) -> BaseChatModel:
    """Modelo local servido por OpenVINO Model Server en 127.0.0.1 (endpoint OpenAI-compatible /v3).
    No usa llave: OVMS local no la pide; el texto es solo un relleno que exige el cliente."""
    from langchain_openai import ChatOpenAI

    cfg = cargar_config()
    extra = {} if cfg.pensamiento else {"chat_template_kwargs": {"enable_thinking": False}}
    return ChatOpenAI(model=nombre, base_url=cfg.url_ovms, api_key="ovms-local-sin-llave",
                      temperature=temperatura, timeout=timeout, max_retries=max_retries or 0,
                      extra_body=extra or None)


def crear_modelo(nombre: str, temperatura: float | None = None, timeout: int | None = None,
                 max_retries: int | None = None) -> BaseChatModel:
    """Modelo gratuito: 'google_genai:gemini-3.8-flash' (Google AI Studio) o 'groq:llama-3.3-70b-versatile'.
    Sin temperatura configurada se usa la del modelo (recomendado para Gemini 3). timeout y max_retries
    limitan cuánto espera el cliente del proveedor antes de fallar y ceder al modelo de respaldo."""
    if nombre.startswith("ovms:"):
        return _modelo_ovms(nombre.split(":", 1)[1], temperatura, timeout, max_retries)
    from langchain.chat_models import init_chat_model

    extras = {} if temperatura is None else {"temperature": temperatura}
    if timeout is not None:
        extras["timeout"] = timeout
    if max_retries is not None:
        extras["max_retries"] = max_retries
    return init_chat_model(nombre, **extras)
