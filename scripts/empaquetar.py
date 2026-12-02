"""Empaqueta el agente en un zip SIN modelos, .env, credenciales ni logs, y genera su SHA-256.

Uso:
  python scripts/empaquetar.py              # crea dist/agente-atrasos-<versión>.zip y SHA256SUMS.txt
  python scripts/empaquetar.py --verificar  # recalcula el hash y lo compara con SHA256SUMS.txt
"""
from __future__ import annotations

import hashlib
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from agente_atrasos import VERSION  # noqa: E402

EXCLUIR_CARPETAS = {".venv", "venv", ".git", "__pycache__", ".pytest_cache", "credenciales", "estado",
                    "salida", "resultados", "modelos", "models", "dist", "ovms"}
EXCLUIR_ARCHIVOS = {".env"}
EXCLUIR_SUFIJOS = {".bin", ".gguf", ".safetensors", ".onnx", ".pyc"}  # pesos de modelos y compilados


def incluido(ruta: Path) -> bool:
    partes = set(ruta.relative_to(RAIZ).parts)
    return (not partes & EXCLUIR_CARPETAS and ruta.name not in EXCLUIR_ARCHIVOS
            and ruta.suffix not in EXCLUIR_SUFIJOS and not ruta.name.startswith("~$"))


def sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def empaquetar() -> None:
    dist = RAIZ / "dist"; dist.mkdir(exist_ok=True)
    destino = dist / f"agente-atrasos-{VERSION}.zip"
    archivos = sorted(p for p in RAIZ.rglob("*") if p.is_file() and incluido(p))
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        for p in archivos:
            info = zipfile.ZipInfo(str(p.relative_to(RAIZ)).replace("\\", "/"), date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, p.read_bytes())  # fecha fija: mismo contenido -> mismo hash (reproducible)
    resumen = sha256(destino)
    (dist / "SHA256SUMS.txt").write_text(f"{resumen}  {destino.name}\n", encoding="utf-8")
    print(f"{len(archivos)} archivos -> {destino.relative_to(RAIZ)}\nSHA-256 {resumen}")


def verificar() -> None:
    dist = RAIZ / "dist"
    esperado, nombre = (dist / "SHA256SUMS.txt").read_text(encoding="utf-8").split()
    real = sha256(dist / nombre)
    print(f"{nombre}: {'OK' if real == esperado else 'NO COINCIDE'} ({real})")
    sys.exit(0 if real == esperado else 1)


if __name__ == "__main__":
    verificar() if "--verificar" in sys.argv else empaquetar()
