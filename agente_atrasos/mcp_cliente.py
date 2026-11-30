"""Cliente MCP: conecta con el servidor MCP en línea de Tavily (búsqueda web).

Configuración del cliente:
  - transporte streamable_http contra https://mcp.tavily.com/mcp/
  - la llave viaja en el encabezado Authorization (no en la URL), leída de TAVILY_API_KEY
  - lista blanca: de las herramientas que expone el servidor (tavily_search, tavily_extract,
    tavily_crawl, tavily_map, tavily_research) solo se entrega al modelo tavily_search.

Si el servidor no responde o la llave es inválida, el agente arranca sin búsqueda web y lo
dice: un servicio que no controlamos no debe tumbar el sistema completo.
"""
from __future__ import annotations

import logging

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient

from .config import Config

log = logging.getLogger(__name__)

HERRAMIENTAS_MCP_PERMITIDAS = {"tavily_search"}


def configuracion_mcp(config: Config) -> dict:
    """Configuración de conexión del cliente MCP (la llave sale del .env, nunca del código)."""
    return {
        "tavily": {
            "transport": "streamable_http",
            "url": config.mcp_url,
            "headers": {"Authorization": f"Bearer {config.tavily_api_key}"},
            "timeout": 30,
        }
    }


async def cargar_herramientas_mcp(config: Config) -> tuple[list[BaseTool], str]:
    """Devuelve (herramientas, aviso). Aplica la lista blanca salvo con GUARDRAILS=off."""
    if not config.tavily_api_key:
        return [], "Sin TAVILY_API_KEY: el agente funciona sin búsqueda web."
    try:
        cliente = MultiServerMCPClient(configuracion_mcp(config), handle_tool_errors=True)
        todas = await cliente.get_tools()
    except Exception as error:  # noqa: BLE001 - red, DNS, 401, servidor caído
        log.warning("No se pudo conectar al servidor MCP de Tavily: %s", error)
        return [], f"Servidor MCP de Tavily no disponible ({type(error).__name__}); sigo sin búsqueda web."
    nombres = sorted(t.name for t in todas)
    if not config.guardrails:
        return list(todas), f"MCP Tavily conectado SIN lista blanca: {nombres}"
    permitidas = [t for t in todas if t.name in HERRAMIENTAS_MCP_PERMITIDAS]
    return permitidas, f"MCP Tavily conectado. Expone {nombres}; permitidas: {[t.name for t in permitidas]}"
