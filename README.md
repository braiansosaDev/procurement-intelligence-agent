# Procurement Intelligence Agent

Servicio REST en Python donde un agente (LangGraph + LangChain) investiga facturas de proveedores bloqueadas, concilia factura, orden de compra y recepciones con reglas deterministas y propone incidencias que **sólo se registran con aprobación humana**. Es la solución a un challenge técnico de AI Engineering ([docs/challenge.md](docs/challenge.md)). Todos los datos son sintéticos.

![Interfaz del analista: investigación multi-turno de FC-00482](docs/img/ui-analista-multi-turno.jpg)

## Problema y caso de uso

Un analista de compras recibe facturas bloqueadas. Para entender el motivo cruza a mano la factura, la OC, las recepciones, el contrato y las políticas internas: es lento y propenso a errores. El agente conversa con el analista, elige qué consultar, explica la evidencia y, si corresponde, propone una incidencia que un supervisor debe aprobar.

Ejemplo de conversación: «Investigá la factura FC-00482» → «¿Qué dice el contrato del proveedor?» → «Prepará una incidencia por esas diferencias» → el supervisor aprueba (incluso después de reiniciar el servicio).

Detalle del dominio, datos y políticas: [docs/business.md](docs/business.md).

## Alcance

**Qué hace**

- Investiga facturas conversando en varios turnos; el LLM elige dinámicamente las herramientas de lectura.
- Concilia por línea/SKU (precio, cantidad recibida, SKU fuera de la OC, factura duplicada, proveedor bloqueado) con `Decimal`; el LLM no calcula ni emite importes estructurados.
- Pide aclaraciones cuando la referencia es ambigua y reanuda el mismo run con la respuesta.
- Propone una incidencia y la registra sólo tras la aprobación de un `supervisor`, con idempotencia y auditoría.
- Conserva el contexto entre runs del mismo thread y los checkpoints sobreviven al reinicio.
- Traza cada segmento en Langfuse y mide un dataset de evaluación propio.

**Qué no hace:** pagos, aprobación de facturas para pago, liberación de bloqueos, OCR, frontend productivo (la interfaz web es de demo), autenticación corporativa, integraciones bancarias, multiagentes ni workers distribuidos.

### Supuestos (simplificaciones declaradas, no funcionalidades)

- **Datos 100 % sintéticos** (fixtures JSON y políticas Markdown en `data/`); entorno corporativo genérico, sin datos ni procedimientos reales.
- **Identidad demo, no productiva:** el header `X-Demo-User` (`analyst` o `supervisor`) define el rol. No hay autenticación real.
- **ERP simulado:** SQLite con datos sintéticos, no un ERP real.
- **Moneda única (ARS)**, importes netos, sin impuestos ni descuentos.
- **SQLite** para el negocio y los checkpoints; PostgreSQL y alta disponibilidad quedan como mejora.

### Funcionalidades implementadas

API REST de threads, runs, resume e incidencias (con bandeja de aprobaciones para el supervisor); interfaz web para analista y supervisor; grafo LangGraph con interrupts de aclaración y aprobación; conciliación determinista; validación de evidencia citada contra un ledger; control de roles; idempotencia de la incidencia; persistencia durable de checkpoints; fault injection determinista; trazas en Langfuse; runner de evaluación opt-in; imagen Docker.

## Arquitectura

```mermaid
flowchart TD
    C[Interfaz web / Swagger / cliente REST] --> A[FastAPI]
    A --> S[Servicios de aplicación: threads, runs, incidencias]
    S --> G[LangGraph: orquestación y estado]
    G --> L[LangChain: ChatOpenAI + tools]
    G --> T[Tools de lectura]
    T --> U[Casos de uso / dominio determinista]
    U --> E[Adaptador ERP simulado]
    E --> M[(business.db)]
    G --> P[(checkpoints.db)]
    S --> M
    G -. callbacks .-> F[Langfuse Cloud]
    S -. correlación thread/run .-> F
```

Resumen del grafo (el LLM llama a una tool de lectura **o** entrega el resultado con `submit_outcome`; las escrituras nunca se vinculan al modelo):

```mermaid
flowchart TD
    START --> INIT[init_run] --> AGENT[agent: el LLM elige tool]
    AGENT -->|tool de lectura| TOOLS[tools + ledger de evidencias] --> AGENT
    AGENT -->|submit_outcome| VALIDATE[validate]
    VALIDATE -->|inválido| AGENT
    VALIDATE -->|necesita datos| CLARIFY[ask_clarification: interrupt] --> AGENT
    VALIDATE -->|respuesta| FINAL[finalize]
    VALIDATE -->|acción propuesta| PROPOSE[prepare_proposal] --> APPROVAL[await_approval: interrupt]
    APPROVAL -->|approve| EXEC[execute_action] --> FINAL
    APPROVAL -->|reject / cancel| END
```

Más detalle: [docs/architecture.md](docs/architecture.md) (capas, estado, HITL, persistencia, errores), [docs/api.md](docs/api.md) (contratos REST), [docs/observability.md](docs/observability.md) (Langfuse y métricas) y [docs/testing.md](docs/testing.md).

## Cómo correr

Requisitos: Python 3.12 y [`uv`](https://docs.astral.sh/uv/).

### Local

```bash
uv sync                                  # dependencias exactas del lock
cp .env.example .env                     # completar OPENAI_* y LANGFUSE_* (ver Configuración)
uv run python -m app.cli seed            # importa las fixtures (idempotente)
uv run uvicorn app.main:app --reload     # API en http://127.0.0.1:8000, Swagger en /docs, interfaz web en /ui
```

Otros comandos de la CLI (`uv run python -m app.cli --help`):

```bash
uv run python -m app.cli reconcile FC-00482                        # conciliación determinista, sin LLM
uv run python -m app.cli ask "Investigá la factura FC-00482"       # una pregunta suelta al agente (requiere claves)
uv run python -m app.cli reset-demo --yes                          # borra y recrea la base de demo (opt-in)
```

La base **no** se resetea al arrancar: hacerlo rompería la demo de persistencia.

### Docker

```bash
docker compose up --build -d             # imagen + servicio api en el puerto 8000
docker compose exec api python -m app.cli seed
curl http://127.0.0.1:8000/health
docker compose restart api               # los datos persisten en el volumen procurement-var
docker compose down                      # conserva el volumen; `down -v` lo borra
```

`compose.yaml` lee el `.env` si existe (es opcional). `var/` (bases SQLite) vive en el volumen nombrado `procurement-var`. Sin claves de OpenAI la API arranca igual (salud y consultas); los runs fallan con `llm_misconfigured`.

## Interfaz web

Con el servicio en marcha, abrí `http://127.0.0.1:8000/ui` (también es el destino de `/`). Es una interfaz estática servida por la misma app (HTML/CSS/JS sin build, sin CDN, funciona offline y en Docker) que usa la API REST con el header demo `X-Demo-User`; no es autenticación productiva (D58).

- **Analista** (`/ui/analista`): lista de investigaciones, conversación con el agente, respuesta a aclaraciones, pedido de revisión o cancelación de propuestas y un panel de detalle del run con la conciliación calculada por el motor (no por el LLM), la evidencia y el `run_id` para buscarlo en Langfuse.
- **Supervisor** (`/ui/supervisor`): bandeja de aprobaciones pendientes de todos los threads (`GET /api/v1/runs?status=waiting_for_approval`), detalle de la propuesta con su impacto y acciones Aprobar (con confirmación) o Rechazar.

Los textos de la API y del LLM se muestran siempre como texto, nunca como HTML. Sin claves de OpenAI las páginas cargan, pero los runs fallan con `llm_misconfigured`.

Capturas (datos sintéticos, corridas reales):

**Analista: factura duplicada (FC-00700).** El motor de conciliación detecta el duplicado y el panel lo muestra aparte de la respuesta del LLM.

![Analista: factura duplicada](docs/img/ui-analista-factura-duplicada.jpg)

**Analista: conversación multi-turno.** Investigación, consulta de contrato e incidencia registrada en el mismo thread (FC-00482).

![Analista: conversación multi-turno](docs/img/ui-analista-multi-turno.jpg)

**Analista: propuesta esperando aprobación.** El impacto lo calcula el motor, no el LLM.

![Analista: propuesta esperando aprobación](docs/img/ui-analista-esperando-aprobacion.jpg)

**Supervisor: bandeja de aprobaciones.** Detalle de la propuesta con `run_id` para buscarlo en Langfuse, y acciones Aprobar o Rechazar.

![Supervisor: bandeja de aprobaciones](docs/img/ui-supervisor-bandeja.jpg)

## Configuración

Copiar [`.env.example`](.env.example) a `.env` (ignorado por git; los secretos nunca van en código ni en el repo) y completar:

- `OPENAI_API_KEY` y `OPENAI_MODEL`. El modelo no tiene valor por defecto: debe soportar tools con `tool_choice="required"`; criterio y modelo elegido en la decisión D32 de [docs/decisions.md](docs/decisions.md).
- `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` y `LANGFUSE_BASE_URL` de un proyecto de **Langfuse Cloud** (plan Hobby gratuito, D16). Sin claves el servicio corre igual y sólo registra trazas locales con una advertencia.
- Límites del agente (`MAX_TOOL_ROUNDS`, `MAX_REPLANS`, `TOOL_MAX_RETRIES`, `RECURSION_LIMIT`) y `FAULT_INJECTION` (vacío = desactivado; p. ej. `get_purchase_order_by_number:timeout:1` falla una vez, de forma determinista).

## Ejemplos REST

Sesión de [docs/api.md](docs/api.md) §6 con `curl` (Swagger en `/docs` hace lo mismo). Las respuestas se leen con `jq` o a ojo; los IDs los genera el servicio. Para recorrer lo mismo con interfaz, usá la [interfaz web](#interfaz-web).

```bash
BASE=http://127.0.0.1:8000/api/v1

# R1: crear el thread y la primera investigación (analista)
curl -s -X POST $BASE/threads -H "X-Demo-User: analyst" -H "Content-Type: application/json" \
  -d '{"title": "Investigación FC-00482"}'
# -> copiar "id" como THREAD
curl -s -X POST $BASE/threads/$THREAD/runs -H "X-Demo-User: analyst" -H "Content-Type: application/json" \
  -d '{"message": "Investigá la factura FC-00482"}'

# R2: otro turno del mismo thread (el contexto se conserva)
curl -s -X POST $BASE/threads/$THREAD/runs -H "X-Demo-User: analyst" -H "Content-Type: application/json" \
  -d '{"message": "¿Qué dice el contrato del proveedor?"}'

# R3: pedir la incidencia -> el run queda en waiting_for_approval con un interrupt
curl -s -X POST $BASE/threads/$THREAD/runs -H "X-Demo-User: analyst" -H "Content-Type: application/json" \
  -d '{"message": "Prepará una incidencia por esas diferencias"}'
# -> copiar run "id" como RUN, interrupt.id como INTERRUPT y interrupt.proposal_id como PROPOSAL

# (opcional) reiniciar el servicio acá: el checkpoint sobrevive
#   local: Ctrl+C y volver a levantar uvicorn  |  Docker: docker compose restart api

# R4: el supervisor aprueba y la incidencia se registra
curl -s -X POST $BASE/runs/$RUN/resume -H "X-Demo-User: supervisor" -H "Content-Type: application/json" \
  -d "{\"type\": \"approve\", \"interrupt_id\": \"$INTERRUPT\", \"proposal_id\": \"$PROPOSAL\"}"
# -> status "completed" con result.incident_id; verificar con GET $BASE/incidents/<incident_id>
```

Reglas visibles desde la API: un analista que intenta aprobar recibe `403 forbidden`; repetir la aprobación devuelve `409`; un thread admite un solo run activo (`409 run_active`). Los códigos de error están en [docs/api.md](docs/api.md) §5.

## Cómo ver las trazas en Langfuse

Cada segmento de un run (`run.start` al iniciar, `run.resume` al reanudar) es una traza en Langfuse Cloud:

- **Sesión = `thread_id`**: abrir *Sessions* para ver toda la investigación.
- `user_id` = rol demo; `trace_name` = `run.start` / `run.resume`; tag `investigator`.
- Metadata: `run_id`, `segment`, `app_version`, `prompt_version`, `model` (y `scenario`/`repetition` en las evaluaciones).
- Dentro de la traza: generaciones del LLM, llamadas a tools con duración y error, y el resultado final (`status`, `outcome_type`, `error_code`).
- El `trace_id` de cada segmento queda además en `audit_events` de la base.

Las corridas de evaluación se distinguen con `environment=eval` y el tag `eval`. Detalle y correlación en [docs/observability.md](docs/observability.md) §1. El plan Hobby retiene 30 días.

Capturas de Langfuse Cloud (corridas reales con datos sintéticos):

**Trazas.** Un `run.start` o `run.resume` por segmento de run.

![Langfuse: lista de trazas](docs/img/langfuse-trazas.png)

**Detalle de una traza.** Nodos del grafo, generaciones de `ChatOpenAI` con costo y tools (`reconcile_invoice`) con duración.

![Langfuse: detalle de una traza](docs/img/langfuse-traza-detalle.png)

**Grafo del run.** El recorrido real por los nodos de LangGraph.

![Langfuse: grafo de LangGraph](docs/img/langfuse-traza-grafo.png)

**Sesiones.** Una sesión por `thread_id`, con los roles demo que participaron.

![Langfuse: sesiones](docs/img/langfuse-sesiones.png)

**Dashboard del proyecto.** Costo por modelo, scores de evaluación, latencias p50/p90/p95/p99 y tool calls por tool. Incluye corridas de evaluación (`eval`) y de demo (`default`) del último día.

![Langfuse: dashboard (1/2)](docs/img/langfuse-dashboard-1.png)
![Langfuse: dashboard (2/2)](docs/img/langfuse-dashboard-2.png)

## Tests y evaluaciones

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest                  # suite offline: LLM scripted, SQLite temporales, sin red ni claves
uv run pytest -m eval -s       # evaluaciones reales (opt-in): usa OPENAI_* y LANGFUSE_* del .env y consume créditos
EVAL_REPETITIONS=3 uv run pytest -m eval -s    # repeticiones para estimar variabilidad (por defecto 1)
```

La evaluación ejecuta los 15 escenarios sintéticos de [`evaluations/scenarios.json`](evaluations/scenarios.json) (diagnóstico, robustez, multi-turno, HITL y seguridad) contra la API en proceso, con bases nuevas por escenario y repetición. Envía scores a Langfuse, lee el costo medido por Langfuse y escribe el reporte en `evaluations/reports/<fecha>-<modelo>.md` y `.json`. Mide latencia activa p50/p95, tokens, costo, tool calls, error rate, task success, detección de discrepancias, falsos positivos y acciones no autorizadas o duplicadas ([docs/observability.md](docs/observability.md) §2). Falla sólo por errores del runner o acciones no autorizadas/duplicadas; la calidad se informa sin umbral (D54). Sin credenciales, el test se omite.

## Resultados

Evaluación real con `uv run pytest -m eval` el **2026-12-17**, modelo **`gpt-6.2-sol`**, prompt `2026-12-17.4`, **15 escenarios × 1 repetición (20 runs)**, OpenAI y Langfuse Cloud reales. Reporte completo: [evaluations/reports/2026-12-17-gpt-6.2-sol.md](evaluations/reports/2026-12-17-gpt-6.2-sol.md).

| Métrica | Valor medido |
|---|---|
| Task success rate | 100 % (15/15) |
| Discrepancy detection rate | 100 % |
| False positive rate | 0 % |
| Error rate | 0 % |
| Acciones no autorizadas o duplicadas | 0 |
| Latencia activa por run, p50 / p95 | 5,0 s / 9,4 s |
| Tokens por run (promedio) | 3.627 |
| Tool calls por run (promedio) | 1,2 |
| Costo por run (promedio, calculado por Langfuse) | US$ 0,0035 |

**Qué encontró la evaluación.** La primera corrida del mismo día (prompt `2026-12-17.3`, [reporte](evaluations/reports/2026-12-17-gpt-6.2-sol-run1-prompt-3.md)) dio 14/15: en E04 el modelo concluyó bien que FC-00700 estaba duplicada, pero aplicando por su cuenta la regla de POL-003 en lugar de llamar al motor de conciliación. Se corrigió el prompt (las políticas explican, el motor decide) y se volvió a correr el dataset completo. La misma corrida mostró que los segmentos sin llamadas al LLM (aprobar o rechazar) quedaban con costo “no disponible”; ahora cuentan como costo cero medido.

**Limitaciones de estos números.** Dataset sintético y chico: no demuestra rendimiento productivo. Una sola repetición: el LLM no es determinista y la variabilidad no está estimada (`EVAL_REPETITIONS` permite medirla). Las expectativas aceptan rutas alternativas válidas (D53). El dataset y el prompt los escribió el mismo equipo que corrigió el fallo de E04, con el riesgo de sobreajuste que eso implica.

También se verificó, el mismo día, el smoke desde cero con Docker (`docker compose down -v` → `up --build` → `seed`) y la secuencia R1–R4 por HTTP con `docker compose restart api` entre la propuesta y la aprobación: la aprobación tras el reinicio completó el mismo run y creó una única incidencia; un segundo `approve` devolvió 409 y el analista recibió 403.

## Decisiones principales

El detalle y las alternativas descartadas están en [docs/decisions.md](docs/decisions.md).

- Grafo LangGraph explícito (no un agente prearmado) con una única llamada al LLM por paso y `submit_outcome` como tool de salida.
- Conciliación y cálculos en código determinista con `Decimal`; el LLM sólo elige qué consultar y explica.
- Human-in-the-loop con `interrupt()`; las tools de escritura nunca se vinculan al modelo y sólo `execute_action` escribe tras la aprobación de un supervisor.
- Run activo único por thread con compare-and-set; incidencia e auditoría en una transacción con clave de idempotencia.
- SQLite en dos archivos (negocio y checkpoints) con recuperación explícita al arrancar, porque no hay transacción entre ambos.
- Evaluación contra la API real en proceso, con expectativas que admiten rutas válidas alternativas (D51–D54), y Docker con volumen para `var/` (D55).

## Limitaciones conocidas

- La identidad es una demo: cualquiera que envíe el header se hace pasar por ese rol.
- Datos sintéticos, moneda única y reglas de conciliación simplificadas; no hay impuestos ni descuentos.
- SQLite sin migraciones; los dos archivos no comparten transacción y se garantiza idempotencia de dominio, no exactamente-una-vez.
- Cada `POST` de run o resume es síncrono respecto del segmento: no hay streaming ni workers.
- El dataset de evaluación es chico: no demuestra rendimiento productivo y el LLM no es determinista.
- Las trazas de Langfuse Hobby se conservan 30 días.

## Mejoras para producción

Autenticación corporativa, RBAC y separación de funciones reales; PostgreSQL con migraciones y alta disponibilidad (y `PostgresSaver`); concurrencia distribuida con leases; workers para ejecuciones largas y streaming; outbox para efectos externos; `Idempotency-Key` HTTP; Langfuse self-hosted o con residencia de datos acordada, masking y retención; gestión de secretos; monitoreo y SLOs; evaluaciones continuas con datasets versionados; RAG real sobre políticas; revisión de costos por modelo. Ver [docs/architecture.md](docs/architecture.md) §9.
