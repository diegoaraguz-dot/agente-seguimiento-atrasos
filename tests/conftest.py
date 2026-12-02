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
                     "SIMULAR_FALLA", "CORREO_REDIRIGIR_A", "GUARDRAILS",
                     # ajustables de la Unidad 5: el .env del equipo no debe cambiar el resultado de las pruebas
                     "OVMS_MODELO", "OVMS_URL", "DISPOSITIVO", "LLM_TIMEOUT", "LLM_TEMPERATURE",
                     "LLM_MODEL_RESPALDO", "REINTENTOS_MODELO", "LLM_REINTENTOS_INTERNOS"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("SIMULAR_SERVICIOS", "true")
    monkeypatch.setenv("FECHA_CORTE", "2026-10-08")
    monkeypatch.setenv("RUTA_SALIDA", str(tmp_path / "salida"))
    monkeypatch.setenv("RUTA_BD", str(tmp_path / "estado" / "agente.sqlite"))
    monkeypatch.setenv("MAX_PASOS", "8")
    # las pruebas de la Unidad 4 corren sin politica.toml; las del modo local usan su propia política
    monkeypatch.setenv("POLITICA", str(tmp_path / "sin_politica.toml"))
    yield tmp_path
