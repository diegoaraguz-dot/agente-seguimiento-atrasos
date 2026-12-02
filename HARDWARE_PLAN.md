# HARDWARE_PLAN · Agente de seguimiento de atrasos en modo local (Unidad 5)

## 1. Perfil de la máquina (Administrador de tareas, 30 nov 2026)
| Recurso | Valor |
| --- | --- |
| CPU | Intel Core i5-1334U (13.ª gen.): 10 núcleos (2 P + 8 E), 12 hilos, base 1.30 GHz, L3 12 MB |
| GPU | Intel Iris Xe Graphics (controlador 32.0.101.7088); memoria compartida hasta 5.8 GB de la RAM (0.6 GB en uso) |
| NPU | No tiene (la NPU llegó con Core Ultra) |
| RAM | 12 GB DDR4-2667 en 2 de 2 ranuras; disponible 3.3 GB con el uso normal (8.4 GB en uso) |

La restricción es la memoria: la GPU integrada usa la misma RAM, y solo quedan 3.3 GB libres con las
aplicaciones de trabajo abiertas.

## 2. Modelo (el más pequeño que completa la tarea)
- **Elegido: Qwen3-1.7B** (model card: https://huggingface.co/Qwen/Qwen3-1.7B), misma familia y plantilla
  de llamadas a herramientas que los Qwen3 documentados por OVMS (parser `hermes3`).
- **Alternativa medida: Qwen3-4B.** Mejor razonamiento, pero ≈ 4.5 GB en ejecución: solo cabe cerrando el
  navegador y otras aplicaciones, y su conversión desde BF16 (~8 GB) no cabe en esta RAM.
- **Precisión:** INT4 simétrico, grupos de 128, ratio 1.0, con NNCF vía `optimum-cli`
  (`scripts/convertir_modelo.ps1`). El original BF16 de 1.7B (~3.4 GB) sí se puede convertir en este equipo.
- **Sin razonamiento extendido** (`pensamiento = false`): menos tokens generados y menos latencia.

## 3. Estimación de memoria
| Componente | Qwen3-1.7B BF16 | Qwen3-1.7B INT4 | Qwen3-4B INT4 |
| --- | --- | --- | --- |
| Pesos | ≈ 3.4 GB | ≈ 1.2–1.4 GB | ≈ 2.3–2.5 GB |
| Caché KV (`--cache_size 1`) | 1 GB (≈ 9 mil tokens; 0.11 MB/token) | 1 GB | 1 GB (≈ 7 mil tokens) |
| OVMS + OpenVINO + agente | ≈ 1 GB | ≈ 1 GB | ≈ 1 GB |
| **Total** | **≈ 5.4 GB** (no cabe) | **≈ 3.3 GB** | **≈ 4.5 GB** |
| **Medido** | — | ≈ 2.6 GB en la memoria compartida de la GPU (de 0.6 a 3.2 GB); RAM total al 96 % | No probado |

Para la demo se cierran el navegador y las aplicaciones que no se usan, para pasar de 3.3 GB a más de
5 GB libres. Tamaño en disco: original BF16 ≈ 3.4 GB (model card) → INT4 1.21 GB medido (16 archivos).

## 4. Runtime y dispositivo
- **Runtime: OVMS** servido en 127.0.0.1 (no OpenVINO GenAI incrustado): el agente ya habla el formato de
  OpenAI y OVMS trae el parser de herramientas. Paquete de Windows **python_on**.
- **Dispositivo: GPU integrada** (`--target_device GPU`), para liberar la CPU de 15 W; si la compilación
  en GPU agota la memoria, **CPU** como respaldo (mismo modelo, solo cambia el parámetro).

## 5. Si no cabe: opción en la nube
Si con todo cerrado quedan menos de 4 GB libres o un turno pasa de 60 s: arquitectura **híbrida** con el
modelo en la nube (Gemini, como en la Unidad 4) y datos sintéticos, o un servidor OVMS en un equipo interno
de la empresa con más memoria (**integrada internamente**). En ambos casos deja de ser "inferencia local".

## 6. Hipótesis y comprobación
| Hipótesis | Cómo se comprueba | Resultado |
| --- | --- | --- |
| Si bajo de 4B a 1.7B en INT4, cabe en la RAM libre y sigue eligiendo bien las herramientas | N1 y N2 con 1.7B | A medias: cabe, pero eligió envíos no pedidos; se corrigió con controles en código (224.64 s → 62.74 s en N1; 661.31 s → 14.8 s en el aviso) |
| Si desactivo el razonamiento de Qwen3, la latencia por turno baja sin perder aciertos | N1 con `pensamiento=true` y `false` | No medido: OVMS detectó reasoning_parser qwen3 y se dejó desactivado |
