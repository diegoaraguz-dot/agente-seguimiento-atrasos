# Agente de seguimiento de atrasos · Unidad 4 «Tu sistema, ahora en código»

Agente en Python con **LangGraph** que da seguimiento a las tareas atrasadas de los proyectos
**Patos** y **Pingüinos** (versión en código del flujo n8n + Gemini de la Unidad 3).

Qué hace:

1. **Detecta atrasos** en `data/timing.xlsx` con una regla verificable (Final programado vencido y Final real vacío).
2. **Prepara un aviso por responsable** y lo envía por correo **solo si el coordinador lo aprueba**.
3. **Registra el plan de seguimiento** en Google Sheets.
4. Para compras atrasadas, **busca proveedores alternos** en la web mediante el **servidor MCP en línea de Tavily**.

Usa un modelo gratuito (Gemini 3.8 Flash de Google AI Studio, o Llama 3.3 70B en Groq) y deja trazas en LangSmith.
Los datos de `data/` son **sintéticos** (nombres y correos ficticios).

---


## Unidad 5 · Modo local con OpenVINO (inferencia local, offline-capable)

Por omisión, `politica.toml` activa el **modo local**: el modelo corre en tu equipo con OpenVINO Model
Server en `127.0.0.1`, no hay trazas en la nube, el correo y la hoja se escriben en `salida/`, y una
**guardia de salida** bloquea cualquier conexión que no sea a localhost. Para volver al modo de la
Unidad 4 (Gemini y servicios en la nube) cambia `modo_local = false` en `politica.toml`: es una decisión
bloqueada, así que se cambia en el archivo y se revisa en Git, no desde el `.env`.

1. **Perfil de la máquina:** `python scripts/perfil_maquina.py` (con `pip install openvino` lista CPU/GPU/NPU).
2. **Modelo INT4** (no se incluye en el repositorio). Opción A, convertirlo tú (muestra el antes y
   después): `scripts/convertir_modelo.ps1` en un entorno aparte con Python 3.12 y
   `pip install "optimum[openvino]" nncf`. Opción B, descargar el ya convertido:
   `ovms.exe --pull --source_model OpenVINO/Qwen3-1.7B-int4-ov --model_repository_path modelos --task text_generation --tool_parser hermes3`.
3. **OVMS:** descarga de https://github.com/openvinotoolkit/model_server/releases el paquete de Windows
   **python_on** (el python_off no permite llamadas a herramientas), descomprímelo, corre `setupvars.ps1` y
   arranca con `scripts/iniciar_ovms.ps1 -Dispositivo GPU`. Escucha solo en `127.0.0.1:8000`.
4. **Exposición de red:** `powershell -File scripts/verificar_red.ps1` (debe decir `127.0.0.1:8000`, no `0.0.0.0`).
5. **Agente:** `python -m agente_atrasos`. Muestra `MODO LOCAL`, la guardia activa y la latencia de cada turno.
6. **Prueba sin red:** apaga el Wi-Fi y repite la misma tarea; luego revisa `salida/auditoria.jsonl`.
7. **Mitigación antes y después** (con red encendida): `python -m evals.medir_salidas --modo antes`,
   `python -m evals.medir_salidas --modo despues` y `python -m evals.medir_salidas --tabla`.
8. **SBOM:** `cyclonedx-py environment --of JSON -o sbom.cdx.json` (incluye dependencias transitivas; el
   repositorio trae uno generado desde `requirements.txt`).
9. **Paquete verificado:** `python scripts/empaquetar.py` y `python scripts/empaquetar.py --verificar`.

Documentos: `HARDWARE_PLAN.md` (modelo, precisión, memoria, dispositivo) y `SOVEREIGNTY.md` (inventario,
datos que salen y decisión de liberación).

## 1. Requisitos

- Python 3.12 o superior (probado en 3.12 y 3.14) y Git.
- Cuentas gratuitas: Google AI Studio (o Groq), Tavily, LangSmith, una hoja de Google Sheets y un Gmail con verificación en dos pasos.
- Sin cuentas también puedes correr las pruebas automáticas (paso 5.1).

## 2. Instalación

```bash
git clone https://github.com/<tu-usuario>/agente-seguimiento-atrasos.git
cd agente-seguimiento-atrasos
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env
```

Comprueba la instalación sin llaves (debe decir `64 passed`):

```bash
python -m pytest -q
```

## 3. Configurar las llaves en `.env`

Todas las llaves viven en `.env`, que está en `.gitignore`. El código nunca contiene llaves.

| Variable | Dónde se obtiene |
| --- | --- |
| `GOOGLE_API_KEY` | https://aistudio.google.com/apikey (capa gratuita). Para Groq: `LLM_MODEL=groq:llama-3.3-70b-versatile` y `GROQ_API_KEY` |
| `LANGSMITH_API_KEY` | https://smith.langchain.com → Settings → API Keys |
| `TAVILY_API_KEY` | https://app.tavily.com (plan gratuito). Viaja en el encabezado `Authorization`, no en la URL |
| `GOOGLE_SHEETS_ID` y `GOOGLE_SERVICE_ACCOUNT_FILE` | Ver 3.1 |
| `SMTP_USER`, `SMTP_PASSWORD` | Tu Gmail y una **contraseña de aplicación** (https://myaccount.google.com/apppasswords) |
| `CORREO_REDIRIGIR_A` | Tu propio correo: durante pruebas **todos** los avisos llegan ahí |

### 3.1 Google Sheets con permisos mínimos

1. En Google Cloud Console crea un proyecto, habilita **Google Sheets API** y crea una **cuenta de servicio** (sin roles de proyecto).
2. Descarga su llave JSON a `credenciales/service_account.json` (carpeta ignorada por git).
3. Crea una hoja vacía y **compártela solo con el correo de la cuenta de servicio como Editor**.
   La cuenta no tiene acceso a Drive, Gmail ni a otras hojas: mínimo privilegio.
4. Copia el ID de la URL (`docs.google.com/spreadsheets/d/<ID>/edit`) en `GOOGLE_SHEETS_ID`.
   El agente crea la pestaña `Seguimiento` la primera vez.

## 4. Arrancar el agente

```bash
python -m agente_atrasos
```

Al arrancar muestra el modelo, la fecha de corte, el estado de los guardrails, las herramientas MCP
permitidas y el ID del hilo. Ejemplos de solicitudes:

- `¿Qué tareas del proyecto Patos están atrasadas?`
- `Prepara y envía el aviso de sus tareas atrasadas a Esteban Ruiz.` → se pausa y pide aprobación.
- `Pingüinos 15 está atrasada: busca proveedores de aluminio 6061 en Monterrey y regístralo en la hoja.`
- `Recuerda que prefiero los avisos en tono formal.` → memoria de largo plazo.

Comandos: `/salir`, `/nuevo` (hilo nuevo), `/memoria`, `/paro` (paro de emergencia), `/reanudar`.

**Retomar después de reiniciar:** `python -m agente_atrasos --hilo <ID>` recupera la conversación,
incluso si quedó una aprobación pendiente (checkpointer SQLite en `estado/`).

## 5. Pruebas y evaluación

### 5.1 Pruebas automáticas sin conexión (pytest)

```bash
python -m pytest -q
```

64 pruebas con un modelo guionado: regla de atraso, guardrails (y falsos positivos), aprobación
humana, rechazo, reinicio del proceso, memoria entre hilos, límite de pasos, caída de Google Sheets
comparación de ataques con y sin guardrails, y respaldo del modelo cuando el principal está saturado.

### 5.2 Los 9 casos del reporte con el modelo real

```bash
python -m evals.correr_casos --repeticiones 3
```

Genera `resultados/tabla_casos.md` (esperado, obtenido, herramienta llamada, enlace a la traza
de LangSmith). Los servicios se simulan (no se mandan correos reales). Si corriges un evaluador,
`python -m evals.correr_casos --reevaluar` recalifica lo ya obtenido sin volver a llamar al modelo. Cada corrida lleva etiquetas
(`caso-N1`, `tipo-normal`, `guardrails-on`) y metadatos (`caso_id`, `repeticion`, `modelo`, `version_agente`).

### 5.3 Evaluación antes y después de los guardrails en LangSmith

```bash
python -m evals.evaluar_langsmith
```

Crea el dataset `agente-atrasos-u4` (9 casos + 4 ataques) y corre dos experimentos con los mismos
casos: `antes-sin-guardrails` y `despues-con-guardrails`. Compáralos en LangSmith → Datasets &
Experiments → `agente-atrasos-u4` → Compare. Sin LangSmith: `python -m evals.evaluar_langsmith --local`.

### 5.4 Diagrama del grafo desde el código

```bash
python scripts/dibujar_grafo.py        # escribe docs/grafo.mmd; pégalo en https://mermaid.live
```

## 6. Estructura

```
agente_atrasos/
  __main__.py      CLI (aprobación humana en consola)
  grafo.py         StateGraph: nodos, enrutamiento condicional y condición de paro
  estado.py        definición del estado
  herramientas.py  herramientas con esquemas Pydantic
  guardrails.py    lista blanca, validación, límites, directorio, datos personales
  mcp_cliente.py   configuración del cliente MCP (Tavily)
  servicios.py     Google Sheets y SMTP con reintentos
  memoria.py       checkpointer y store en SQLite
  datos.py         lectura de timing.xlsx y regla de atraso
data/              datos sintéticos (timing.xlsx, directorio.csv)
evals/             casos, evaluadores y scripts de evaluación
scripts/           generar datos y dibujar el grafo
tests/             pruebas sin conexión
```

## 7. Seguridad

- Guardrails en código, no solo en el prompt: bloqueo de inyección, lista blanca de herramientas,
  validación de parámetros, límites de uso por sesión, correos solo del directorio, tareas de cada aviso
  comparadas contra el Excel (ni faltantes ni ajenas), filtrado de datos personales en búsquedas web y
  paro de emergencia (`/paro`).
- Todo envío de correo pasa por aprobación humana (`interrupt`).
- Cada bloqueo queda en `salida/incidentes.jsonl`.

## 8. Solución de problemas

| Síntoma | Causa probable |
| --- | --- |
| `429 RESOURCE_EXHAUSTED` o `503 UNAVAILABLE` | Capa gratuita saturada: cada llamada se corta a los `LLM_TIMEOUT` segundos (20 por omisión), el agente prueba el modelo de respaldo (`LLM_MODEL_RESPALDO`) y reintenta hasta 4 veces con esperas de 5 a 40 s; si sigue, espera unos minutos o cambia a Groq |
| `404 NOT_FOUND ... no longer available` | Google retiró ese modelo: cambia `LLM_MODEL` al que indique el mensaje (por ejemplo `google_genai:gemini-3.8-flash`) |
| `Servidor MCP de Tavily no disponible` | Llave inválida o sin red: el agente sigue sin búsqueda web |
| `Google Sheets no respondió después de 3 intentos` | Hoja no compartida con la cuenta de servicio o ID incorrecto |
| `WARNING ... TracerException('No indexed run ID')` | Aviso del registro de LangSmith cuando responde el modelo de respaldo (visto en Python 3.14). No afecta al agente; la consola lo oculta salvo con `MOSTRAR_AVISOS_TRAZAS=true` |
| `SMTPAuthenticationError` | Usa una contraseña de aplicación, no tu contraseña normal |
