"""Dibuja el grafo DESDE EL CÓDIGO (no a mano) para comprobar que el diagrama coincide 1 a 1.

Uso:  python scripts/dibujar_grafo.py
Genera docs/grafo.mmd (Mermaid). Pégalo en https://mermaid.live para obtener la imagen, o
usa --png si tienes conexión (usa el servicio mermaid.ink).
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel  # noqa: E402

from agente_atrasos.grafo import construir_grafo  # noqa: E402


class _ModeloSinLlaves(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):  # solo para dibujar: no se llama al modelo
        return self


def main() -> None:
    grafo = construir_grafo(_ModeloSinLlaves(responses=[]))
    mermaid = grafo.get_graph().draw_mermaid()
    destino = RAIZ / "docs" / "grafo.mmd"
    destino.parent.mkdir(exist_ok=True)
    destino.write_text(mermaid, encoding="utf-8")
    print(mermaid)
    print(f"Escrito en {destino.relative_to(RAIZ)}")
    if "--png" in sys.argv:
        (RAIZ / "docs" / "grafo.png").write_bytes(grafo.get_graph().draw_mermaid_png())
        print("Escrito docs/grafo.png")


if __name__ == "__main__":
    main()
