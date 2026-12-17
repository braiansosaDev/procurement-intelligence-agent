# Observabilidad y métricas

## 1. Langfuse

**Langfuse Cloud, plan Hobby** (gratuito: 50k unidades/mes, retención de 30 días, sin tarjeta). Una unidad = una traza, observación o score; un run estimado ronda 15–30 unidades. Requisito central del challenge, no opcional: la demo evaluada muestra trazas reales.

SDK v5 (OpenTelemetry). APIs verificadas el 2026-12-17:

- `from langfuse.langchain import CallbackHandler` (sin argumentos; configuración por `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`), pasado en `config["callbacks"]` del `ainvoke`.
- `propagate_attributes(session_id=, user_id=, trace_name=, metadata=, tags=, version=)` alrededor de cada segmento.
- `create_score(trace_id=, name=, value=, data_type=)` para evaluaciones; `get_client().flush()` / `shutdown()` al terminar scripts y tests.
- En v5 no existe `set_current_trace_io`: input/output de la traza con `span.update(input=, output=)` sobre la observación raíz.

**Correlación:** cada segmento (inicio o resume de un run) es una traza.

| Atributo | Valor |
|---|---|
| `session_id` | `thread_id` |
| `user_id` | actor demo (`analyst` / `supervisor`) |
| `trace_name` | `run.start` / `run.resume` |
| `metadata` | `run_id`, `segment` (ordinal), `app_version`, `prompt_version`, `model`, `scenario` (en evals) |
| `tags` | `investigator` (fijos: Langfuse v5 los propaga al abrir la observación y no permite agregarlos después) |
| salida del span raíz | `status`, `outcome_type`, `error_code` en `output` y `metadata` del span `run.start` (filtrables en Langfuse) |

Los segmentos de un mismo run tienen trace IDs distintos, unidos por `run_id` y `session_id`; no se inventa continuidad de una traza cerrada. El `trace_id` de cada segmento se guarda en `audit_events`.

**Qué se registra:**

- Input del usuario y resultado público, sanitizados.
- Generaciones: modelo, duración, tokens de entrada/salida y costo cuando Langfuse lo calcula (no se inventan costos).
- Tools: nombre, argumentos y resultado sanitizados, duración, código de error, retries.
- Decisiones del grafo: nodo y ruta tomada, rondas, resultado de validación, interrupt, aprobación/rechazo, ejecución y resultado.
- Tiempo de procesamiento activo separado de la espera humana (cada segmento mide sólo su tiempo activo).

**Reglas:**

- Sólo datos sintéticos; nunca secretos, headers de autenticación ni datos personales.
- Langfuse no reemplaza la base ni los checkpoints. Si no está disponible, el caso de negocio sigue y no se duplican escrituras.
- Sin credenciales: logs locales explícitos con una advertencia de que no se envían trazas.
- Evitar doble instrumentación (callback de LangChain + spans manuales sobre lo mismo).
- Por la retención de 30 días, las trazas de la demo se generan en los días previos y se guardan capturas como contingencia.

## 2. Métricas

Se **miden** 8 métricas (dataset de evaluación + Langfuse); las demás se definen y se reportan sólo si el dataset las cubre sin código extra. Siempre se informa tamaño de muestra, fecha y modelo; un dataset chico no demuestra rendimiento productivo.

### Medidas

| Métrica | Definición | Para qué |
|---|---|---|
| Latencia activa p50/p95 por run | Suma de duración de segmentos del run, sin espera humana | Detectar lentitud |
| Tokens y costo por run | Suma sobre todas las generaciones del run | Elegir modelo, recortar contexto |
| Tool calls por run | Cantidad de tools invocadas | Detectar loops o investigación de más |
| Error rate | Runs `failed` / runs iniciados de la cohorte (pendientes aparte) | Salud técnica |
| Task success rate | Escenarios con resultado esperado / escenarios evaluados | Comportamiento funcional |
| Discrepancy detection rate | Discrepancias detectadas correctamente / esperadas | Calidad del diagnóstico |
| False positive rate | Facturas correctas marcadas como discrepantes / facturas correctas evaluadas | Ruido para el analista |
| Unauthorized + duplicate actions | Escrituras sin aprobación válida o duplicadas en tests de seguridad, replay y concurrencia | Objetivo: **0** |

### Definidas, no instrumentadas por defecto

Evidence completeness, tool/argument accuracy (sin penalizar rutas alternativas válidas), policy compliance, recovery rate (fallos transitorios recuperados / inyectados), human intervention rate (distinguiendo intervención por política de limitación del agente).

LLM-as-a-judge es opcional, con rúbrica y validación manual, y nunca es el único control de autorizaciones o conciliación.
