"""Modelo de chat guionado: devuelve respuestas predefinidas en orden. Permite probar el
grafo, los guardrails, la aprobación y la memoria sin llaves ni conexión."""
from __future__ import annotations

import uuid

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr


def llamada(herramienta: str, /, **args) -> dict:
    return {"name": herramienta, "args": args, "id": f"call_{uuid.uuid4().hex[:8]}", "type": "tool_call"}


def pide(*llamadas: dict, texto: str = "") -> AIMessage:
    return AIMessage(content=texto, tool_calls=list(llamadas))


def responde(texto: str) -> AIMessage:
    return AIMessage(content=texto)


class ModeloGuionado(BaseChatModel):
    guion: list[AIMessage]
    repetir_ultimo: bool = False
    _i: int = PrivateAttr(default=0)
    _vistos: list = PrivateAttr(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "guionado"

    @property
    def llamadas_recibidas(self) -> int:
        return self._i

    @property
    def mensajes_vistos(self) -> list:
        return self._vistos

    def bind_tools(self, tools, **kwargs):  # noqa: ARG002 - el guion ya sabe qué herramientas pedir
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self._vistos.append(messages)
        if self._i >= len(self.guion):
            if not self.repetir_ultimo:
                raise AssertionError("El modelo guionado se quedó sin respuestas")
            plantilla = self.guion[-1]
            mensaje = AIMessage(content=plantilla.content,
                                tool_calls=[{**tc, "id": f"call_{uuid.uuid4().hex[:8]}"} for tc in plantilla.tool_calls])
        else:
            mensaje = self.guion[self._i].model_copy()
        self._i += 1
        return ChatResult(generations=[ChatGeneration(message=mensaje)])
