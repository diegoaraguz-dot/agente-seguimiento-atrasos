# SOVEREIGNTY · Revisión de soberanía y decisión de liberación (Unidad 5)

## Afirmación
**Inferencia local y offline-capable para la tarea principal** (detectar atrasos, preparar avisos con
aprobación humana y dejar registro). Arquitectura **local-first**: el correo y la hoja reales son opcionales
y, en modo local, se escriben en `salida/`. No se afirma "100 % privado".

## Inventario de componentes
| # | Componente | Dónde corre | En modo local |
| --- | --- | --- | --- |
| 1 | Modelo Qwen3-1.7B INT4 (IR de OpenVINO) | Disco local | Local |
| 2 | OVMS (servidor del modelo) | 127.0.0.1:8000 | Local |
| 3 | OpenVINO Runtime y controladores | Equipo | Local |
| 4 | Agente LangGraph y guardrails | Proceso local | Local |
| 5 | Memoria de corto plazo (SQLite) | `estado/` | Local |
| 6 | Memoria de largo plazo (SQLite) | `estado/` | Local |
| 7 | Datos de entrada sintéticos (Excel y directorio) | `data/` | Local |
| 8 | Log de auditoría JSON | `salida/auditoria.jsonl` | Local |
| 9 | Envío de avisos | Archivo en `salida/correos/` (Gmail opcional) | Local (simulado) |
| 10 | Registro de seguimiento | `salida/seguimiento_simulado.csv` (Sheets opcional) | Local (simulado) |
| 11 | Búsqueda web Tavily (MCP) | Nube | Desactivado por política |
| 12 | Trazas LangSmith | Nube | Desactivado por política |
| 13 | Descarga del modelo (Hugging Face) | Nube | Solo al instalar |
| 14 | Dependencias de Python (PyPI) | Nube | Solo al instalar |

**10 de 14 componentes son locales en ejecución.** Los 4 restantes no se usan en modo local: 2 están
desactivados por la política bloqueada y 2 solo se usan una vez durante la instalación.

## Qué datos salen de la máquina
- En ejecución, en modo local: ninguno esperado; la guardia de salida bloquea y registra cualquier intento
  (medición en `resultados/mitigacion.md`: antes 2 intentos a LangSmith, después 0).
- Al instalar: solicitudes a PyPI y Hugging Face (nombres de paquetes y del modelo, no datos del negocio).
- Por qué un modelo local no basta: en la Unidad 4 el .env tenía `LANGSMITH_TRACING=true`; con un modelo
  local esas trazas seguirían enviando prompts y respuestas a un tercero. Por eso las trazas se bloquean en la
  política y la guardia corta la salida de red.

## Controles
- Política como configuración (`politica.toml`): bloqueado = hosts permitidos, herramientas, aprobación
  humana, servicios simulados, trazas remotas; ajustable = modelo, URL, dispositivo, tiempo de espera, pasos.
- Guardia de salida (solo 127.0.0.1), OVMS enlazado a 127.0.0.1, auditoría sin texto de prompts.
- Paquete sin modelos, `.env`, credenciales ni logs; verificado con SHA-256 (`dist/SHA256SUMS.txt`).
- SBOM CycloneDX: `sbom.cdx.json`.

## Decisión de liberación
**Liberación condicionada, confirmada con la evidencia del 2 dic 2026** (tarea completa en modo avión, 0 salidas no locales tras la mitigación, OVMS solo en 127.0.0.1) — apto para uso piloto en una sola
máquina con datos sintéticos, si la prueba sin red completa la tarea y la medición muestra 0 salidas no
locales. **No apto para datos reales todavía**, porque falta:
1. Cifrado de disco para `estado/` y `salida/` (los datos en reposo están en texto plano).
2. Aprobación de seguridad de TI para instalar OVMS y abrir el puerto local.
3. Prueba con el Excel real (columnas distintas a las sintéticas).
