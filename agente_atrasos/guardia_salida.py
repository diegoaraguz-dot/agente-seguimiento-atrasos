"""Guardia de salida: en modo local, el proceso solo puede abrir conexiones a los hosts permitidos
(127.0.0.1 / localhost). Cualquier otro destino se bloquea ANTES de resolver el nombre (no sale ni
la consulta DNS) y queda en la auditoría.

Limitación conocida: en Windows, asyncio puede conectar por IP sin pasar por socket.connect; por eso
también se bloquea la resolución de nombres (getaddrinfo), que es por donde pasan los clientes HTTP,
SMTP y gspread. Una conexión hecha a una IP literal desde código asíncrono podría no ser detectada.
"""
from __future__ import annotations

import ipaddress
import socket

from .auditoria import auditar

_ORIGINALES: dict = {}
_PERMITIDOS: set[str] = set()
_MODO = {"valor": "bloquear"}  # "bloquear" (mitigación) u "observar" (medición de antes: registra y deja pasar)


def _permitido(host) -> bool:
    if host is None:
        return True
    host = host.decode() if isinstance(host, bytes) else str(host)
    if host.lower() in _PERMITIDOS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _bloquear(host, puerto=None):
    if _MODO["valor"] == "observar":
        auditar("salida_observada", host=str(host), puerto=puerto)
        return
    auditar("salida_bloqueada", host=str(host), puerto=puerto)
    raise PermissionError(f"Guardia de salida: conexión a {host} bloqueada por la política (solo localhost)")


def _getaddrinfo(host, port, *args, **kwargs):
    if not _permitido(host):
        _bloquear(host, port)
    return _ORIGINALES["getaddrinfo"](host, port, *args, **kwargs)


def _connect(self, address):
    if isinstance(address, tuple) and not _permitido(address[0]):
        _bloquear(address[0], address[1])
    return _ORIGINALES["connect"](self, address)


def _connect_ex(self, address):
    if isinstance(address, tuple) and not _permitido(address[0]):
        _bloquear(address[0], address[1])
    return _ORIGINALES["connect_ex"](self, address)


def activar(hosts_permitidos, modo: str = "bloquear") -> None:
    if _ORIGINALES:
        return
    _MODO["valor"] = modo
    _PERMITIDOS.clear()
    _PERMITIDOS.update(h.lower() for h in hosts_permitidos)
    _ORIGINALES.update(getaddrinfo=socket.getaddrinfo, connect=socket.socket.connect,
                       connect_ex=socket.socket.connect_ex)
    socket.getaddrinfo = _getaddrinfo
    socket.socket.connect = _connect
    socket.socket.connect_ex = _connect_ex
    auditar("guardia_salida_activa", hosts_permitidos=sorted(_PERMITIDOS), modo=modo)


def desactivar() -> None:
    if not _ORIGINALES:
        return
    socket.getaddrinfo = _ORIGINALES["getaddrinfo"]
    socket.socket.connect = _ORIGINALES["connect"]
    socket.socket.connect_ex = _ORIGINALES["connect_ex"]
    _ORIGINALES.clear()


def activa() -> bool:
    return bool(_ORIGINALES)
