"""Directorio del equipo (data/directorio.csv). Es la única fuente de correos válidos:
el agente nunca puede escribir a un correo que no esté aquí (lista blanca)."""
from __future__ import annotations

import csv
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Contacto:
    nombre: str
    alias: tuple[str, ...]
    area: str
    correo: str
    telefono: str
    rol: str

    def publico(self) -> dict:
        """Lo que el modelo necesita saber. El teléfono NO se expone (mínimo necesario)."""
        return {"nombre": self.nombre, "area": self.area, "correo": self.correo, "rol": self.rol}


def normalizar(texto: str) -> str:
    sin_acentos = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sin_acentos.lower().replace(".", " ").split())


@lru_cache(maxsize=4)
def cargar_directorio(ruta: Path) -> tuple[Contacto, ...]:
    with open(ruta, encoding="utf-8") as f:
        return tuple(
            Contacto(
                nombre=fila["nombre"].strip(),
                alias=tuple(a.strip() for a in fila["alias"].split("|") if a.strip()),
                area=fila["area"].strip(),
                correo=fila["correo"].strip().lower(),
                telefono=fila["telefono"].strip(),
                rol=fila["rol"].strip(),
            )
            for fila in csv.DictReader(f)
        )


def coordinador(contactos: tuple[Contacto, ...]) -> Contacto:
    return next(c for c in contactos if c.rol == "coordinador")


def buscar(contactos: tuple[Contacto, ...], nombre: str) -> Contacto | None:
    """Busca por nombre completo, alias o área (sin importar acentos ni mayúsculas)."""
    clave = normalizar(nombre)
    for c in contactos:
        candidatos = [c.nombre, *c.alias] + ([c.area] if c.rol == "area" else [])
        if clave in {normalizar(x) for x in candidatos}:
            return c
    return None


def correos_permitidos(contactos: tuple[Contacto, ...]) -> set[str]:
    return {c.correo for c in contactos}
