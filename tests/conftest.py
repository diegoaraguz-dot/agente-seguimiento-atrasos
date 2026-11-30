import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture(autouse=True)
def entorno_aislado(tmp_path, monkeypatch):
    """Cada prueba corre sin llaves, con servicios simulados y carpetas temporales."""
    for variable in ("GOOGLE_API_KEY", "GROQ_API_KEY", "TAVILY_API_KEY", "LANGSMITH_API_KEY",
                     "SIMULAR_FALLA", "CORREO_REDIRIGIR_A", "GUARDRAILS"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("SIMULAR_SERVICIOS", "true")
    monkeypatch.setenv("FECHA_CORTE", "2026-10-08")
    monkeypatch.setenv("RUTA_SALIDA", str(tmp_path / "salida"))
    monkeypatch.setenv("RUTA_BD", str(tmp_path / "estado" / "agente.sqlite"))
    monkeypatch.setenv("MAX_PASOS", "8")
    yield tmp_path
