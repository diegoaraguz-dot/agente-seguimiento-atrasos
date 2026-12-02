"""Perfil de la máquina para la afirmación de localidad y el HARDWARE_PLAN.md.

Uso:  python scripts/perfil_maquina.py
Muestra CPU, núcleos, RAM total y libre, y los dispositivos que ve OpenVINO (CPU, GPU, NPU) si
el paquete openvino está instalado. Guarda el resultado en salida/perfil_maquina.json.
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def memoria_gb() -> tuple[float, float]:
    if platform.system() == "Windows":
        class Estado(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        e = Estado(); e.dwLength = ctypes.sizeof(Estado)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(e))
        return e.ullTotalPhys / 2**30, e.ullAvailPhys / 2**30
    datos = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines())
    kb = lambda k: int(datos[k].split()[0])  # noqa: E731
    return kb("MemTotal") / 2**20, kb("MemAvailable") / 2**20


def dispositivos_openvino() -> dict:
    try:
        import openvino as ov
    except ImportError:
        return {"aviso": "openvino no instalado (pip install openvino) — revisa GPU/NPU en el Administrador de tareas"}
    core = ov.Core()
    return {d: core.get_property(d, "FULL_DEVICE_NAME") for d in core.available_devices}


def main() -> None:
    total, libre = memoria_gb()
    perfil = {
        "sistema": f"{platform.system()} {platform.release()}",
        "cpu": platform.processor() or platform.machine(),
        "nucleos_logicos": os.cpu_count(),
        "ram_total_gb": round(total, 1),
        "ram_libre_gb": round(libre, 1),
        "dispositivos_openvino": dispositivos_openvino(),
        "python": platform.python_version(),
    }
    salida = RAIZ / "salida"; salida.mkdir(exist_ok=True)
    (salida / "perfil_maquina.json").write_text(json.dumps(perfil, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(perfil, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
