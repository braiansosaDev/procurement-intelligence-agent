# Arquitectura

## 1. Visión general

Un **servicio backend autónomo** (Stateful Conversational AI Agent Service) consumible por REST. Podría integrarse como microservicio, pero se entrega como un servicio local. El agente es un componente del backend: no es el controlador HTTP ni la fuente de verdad de los datos de negocio.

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

Todo es **async** de punta a punta: FastAPI async, `AsyncSqliteSaver`, SQLAlchemy 2 async con `aiosqlite`, `graph.ainvoke`. Evita compartir conexiones SQLite entre hilos (la trampa del camino síncrono con threadpool).

## 2. Capas y estructura

Clean Architecture simplificada: las dependencias apuntan hacia el dominio. El dominio no importa nada de FastAPI, SQLAlchemy, LangChain ni LangGraph.

```text
app/
├── main.py              # FastAPI app + lifespan: composición de dependencias
├── config.py            # pydantic-settings
├── cli.py               # seed, reset-demo, ask (pregunta suelta al grafo)
├── api/                 # routes/ (incluye ui.py), schemas.py, errors.py, identity.py
├── web/                 # interfaz web estática (HTML/CSS/JS vanilla, sin build; D58)
├── application/         # services: threads, runs (ciclo de vida + CAS), incidents
├── domain/              # entidades, Money, reconciliation, policies, proposals (fingerprint)
├── agent/               # graph.py, state.py, nodes.py, tools.py, prompts.py, outcome.py
└── infrastructure/      # db/ (ORM, repos), erp.py (+ fault injection), policy_store.py,
                         # llm.py, observability.py
data/                    # fixtures/*.json, policies/*.md
tests/                   # unit/, integration/
evaluations/             # escenarios + runner opt-in
```

Reglas:

- Las **tools son adaptadores finos** de casos de uso testeables sin LLM.
- Se definen `Protocol` sólo donde hay más de una implementación real (p. ej., el lector del ERP y su decorador de fault injection). Sin interfaces especulativas ni clases vacías.
- La composición de dependencias ocurre en `main.py` (lifespan) y en `cli.py`; los nodos reciben servicios por `config["configurable"]` o closures, nunca por import global.

## 3. Grafo LangGraph

Grafo explícito con `StateGraph`; no se usa un agente prearmado opaco (`create_agent`). LangChain aporta el modelo, los mensajes y el contrato de las tools.

```mermaid
flowchart TD
    START --> INIT[init_run]
    INIT --> AGENT[agent: LLM elige tool]
    AGENT -->|tool de lectura| TOOLS[tools: ejecutar + ledger de evidencias]
    TOOLS --> AGENT
    AGENT -->|submit_outcome| VALIDATE[validate]
    VALIDATE -->|inválido y quedan reintentos| AGENT
    VALIDATE -->|needs_input| CLARIFY[ask_clarification: interrupt]
    CLARIFY -->|answer| AGENT
    VALIDATE -->|answer / unable_to_complete| FINAL[finalize]
    VALIDATE -->|proposed_action válida| PROPOSE[prepare_proposal]
    PROPOSE --> APPROVAL[await_approval: interrupt]
    APPROVAL -->|revise| AGENT
    APPROVAL -->|approve| EXEC[execute_action]
    EXEC -->|datos cambiaron| AGENT
    EXEC -->|ok| FINAL
    AGENT -->|límite alcanzado| FINAL
    VALIDATE -->|no recuperable| FAIL[fail]
    FINAL --> END
    FAIL --> END
```

> **Implementación (etapa 3):** no existe un nodo `fail`: las fallas terminales (límite de recursión, LLM no disponible o mal configurado, error interno) las mapea `run_segment` en `runner.py` a códigos públicos y el servicio de aplicación marca el run `failed`. `ask_clarification`, `await_approval` y `execute_action` devuelven `Command(goto=...)`. Al responder una aclaración o pedir una revisión, el nodo agrega el texto del asistente (`answer` del outcome) antes del mensaje humano, para que el historial público se lea como conversación. Dentro del grafo, cada nodo con `interrupt()` vuelve a verificar que el rol del actor corresponda a la decisión (`RESUME_ROLES`) y que el `proposal_id` sea el vigente.

Rechazo y cancelación no pasan por el grafo como rutas de negocio: el servicio de aplicación reanuda con `{"type": "reject"|"cancel"}`, `await_approval`/`ask_clarification` devuelven `Command(goto=END)` con un outcome `cancelled` y cero efectos.

**Una llamada al LLM por paso.** La respuesta final es una tool más, `submit_outcome` (schema Pydantic), y el modelo se invoca con `tool_choice="required"`: en cada paso llama a una tool de lectura **o** entrega el resultado. No hay una segunda llamada de structured output; hay un único punto de validación. Fallback documentado si el modelo elegido no lo soporta bien: llamada separada con `with_structured_output`.

`submit_outcome`:

| Campo | Contenido |
|---|---|
| `answer` | Texto en español para el usuario |
| `outcome_type` | `answer` \| `needs_input` \| `proposed_action` \| `unable_to_complete` |
| `invoice_number` | Referencia, si aplica |
| `evidence_refs` | IDs citados; deben existir en el ledger |
| `clarification` | Pregunta y opciones, si `needs_input` |
| `proposed_action` | `create_incident(invoice_number, category, reason)`, si `proposed_action` |

El LLM **no** devuelve discrepancias ni importes estructurados: la respuesta de la API toma `reconciliation` directamente del resultado del motor guardado en el estado.

**Validación (`validate`)**, en código:

1. Schema Pydantic válido.
2. Cada `evidence_ref` existe en el ledger del thread (no hay citas inventadas).
3. Grounding numérico: cada importe/cantidad mencionado en `answer` existe en resultados del motor o de las tools (normalizando formato).
4. Si hay `proposed_action`: tipo permitido, factura existente, categoría coherente con la conciliación vigente, evidencia mínima (factura + conciliación).

Falla recuperable → se agrega un mensaje de corrección y vuelve a `agent` (cuenta como replan; máximo 2). Agotado → `finalize` con `unable_to_complete` honesto.

## 4. Herramientas

| Tool | Función | Tipo |
|---|---|---|
| `search_invoices` | Buscar por número, proveedor o estado | Lectura |
| `get_invoice` | Detalle y líneas | Lectura |
| `get_purchase_order` | OC y líneas | Lectura |
| `get_goods_receipts` | Recepciones de una OC | Lectura |
| `get_supplier_status` | Estado del proveedor | Lectura |
| `get_supplier_contract` | Contrato y vigencia | Lectura |
| `search_internal_policies` | Fragmentos de políticas con ID citable (búsqueda por keywords, no vectorial) | Lectura |
| `reconcile_invoice` | Motor determinista | Procesamiento sin escritura |
| `submit_outcome` | Entregar el resultado final | Control |
| `create_incident` | Persistir incidencia | **Escritura: nunca vinculada al LLM** |

- El modelo elige qué tools usar; no hay secuencia fija. El código sólo exige evidencia mínima para conclusiones de conciliación.
- Nodo `tools` propio (no `ToolNode`) para: retries acotados en errores transitorios, errores tipados como `ToolMessage` legible por el modelo, y actualización del ledger de evidencias.
- `create_incident` sólo lo invoca `execute_action`, tras aprobación válida. No se acepta SQL libre, código ni tools sugeridas por el modelo.

## 5. Estado

```python
class AgentState(MessagesState):
    # Persistente en el thread
    evidence_refs: Annotated[list[str], merge_unique]  # ledger: IDs devueltos por tools
    invoice_number: str | None                  # factura en foco
    reconciliation: dict | None                 # último resultado del motor (con data_version)
    # Por run (init_run los reinicia explícitamente)
    run_id: str
    tool_rounds: int
    replan_count: int
    outcome: dict | None                        # submit_outcome validado
    proposal: dict | None                       # acción + proposal_id + fingerprint
```

- Sólo datos serializables: nada de conexiones, clientes, secretos ni instancias ORM.
- `init_run` reinicia **todos** los campos por run; nunca se reutiliza una aprobación anterior. El contexto previo ayuda a investigar, pero toda escritura revalida datos vigentes.
- No se reenvía el historial en cada request: `add_messages` + checkpoint.
- La vista pública de mensajes (`GET .../messages`) filtra a `HumanMessage` y la `answer` final de cada run; no expone prompts, tool payloads ni mensajes internos.

## 6. Threads, runs y human-in-the-loop

- **Thread**: investigación persistente; `thread_id` es la clave de LangGraph.
- **Run**: una ejecución lógica iniciada por un mensaje del usuario. Puede tener varias llamadas al LLM, tools e interrupts. ID propio, estado, timestamps, resultado, error.
- **Interrupt**: pausa para aclaración o aprobación. Responderlo **reanuda el mismo run**. El `interrupt_id` público es el `Interrupt.id` de LangGraph (`ainvoke(..., version="v2")` → `GraphOutput.interrupts`).
- **Checkpoint**: snapshot que administra LangGraph. No es auditoría ni caché.

| Interacción | Thread | Run | Estado |
|---|---|---|---|
| Investigar FC-00482 | T1 | R1 | completed |
| ¿Qué dice el contrato? | T1 | R2 | completed |
| Prepará una incidencia | T1 | R3 | waiting_for_approval |
| Revisar la propuesta (analista) | T1 | R3 | waiting_for_approval (nueva propuesta) |
| Aprobar (supervisor) | T1 | R3 | completed, incidencia creada |
| ¿Cuál fue la incidencia? | T1 | R4 | completed |

### Ciclo de vida del run

```mermaid
stateDiagram-v2
    [*] --> running
    running --> waiting_for_input: interrupt aclaración
    running --> waiting_for_approval: interrupt aprobación
    running --> completed
    running --> failed
    waiting_for_input --> running: answer
    waiting_for_input --> cancelled: cancel
    waiting_for_approval --> running: approve / revise
    waiting_for_approval --> cancelled: reject / cancel
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

- No existe `pending`: la ejecución es síncrona respecto de la request, el run se crea en `running`.
- `cancelled` guarda `reason` (`rejected` | `cancelled`). Estados terminales nunca se sobrescriben.
- **Un solo run activo por thread** (`running`, `waiting_for_input`, `waiting_for_approval`): índice único parcial en SQLite + transacción. Nuevo run con uno activo → 409 con instrucciones para reanudar o cancelar.
- **Compare-and-set** en cada transición: `UPDATE runs SET status=?, version=version+1 WHERE id=? AND version=? AND status=? AND current_interrupt_id=?`; 0 filas → 409. Impide dos resumes simultáneos del mismo interrupt.

### Aprobación

1. `prepare_proposal` (sin efectos) construye la acción, `proposal_id` y `fingerprint = sha256(acción + argumentos + data_version)`. El estado queda persistido por el checkpoint antes del interrupt.
2. `await_approval` llama a `interrupt()` con payload JSON: acción, impacto, evidencia, `proposal_id`. Nada con efectos antes del `interrupt()` (el nodo se reejecuta completo al reanudar); no se envuelve en `try/except` genérico.
3. El servicio valida antes de reanudar: thread, run, `interrupt_id`, `proposal_id` y rol del actor (sólo `supervisor` aprueba/rechaza). Dentro del grafo, `interrupt(..., response_schema=ResumeDecision)` (LangGraph ≥ 1.2.12) vuelve a validar el payload como defensa en profundidad.
4. `revise` (analista, con `feedback`) vuelve a `agent`: nueva propuesta, nuevo `proposal_id`, nueva aprobación. La anterior queda inválida.
5. `execute_action` recalcula la conciliación y el `fingerprint`. Si cambió → no escribe, vuelve a `agent` para replanificar (cuenta como replan). Si coincide → crea la incidencia.

### Idempotencia

- `idempotency_key` de la incidencia = `fingerprint` de la propuesta aprobada, con restricción única. Incidencia + evento de auditoría en una única transacción.
- Replay con la misma clave y mismo contenido → devuelve la incidencia existente. Misma clave y contenido distinto → conflicto.
- Entre runs independientes: una incidencia abierta por factura y categoría ([business.md](business.md) §7).

## 7. Persistencia

| Archivo | Contenido | Dueño |
|---|---|---|
| `var/business.db` | ERP simulado, threads, runs, incidents, audit_events | SQLAlchemy (app) |
| `var/checkpoints.db` | Checkpoints | `AsyncSqliteSaver` (LangGraph) |

- `durability="sync"` en cada `ainvoke`: el checkpoint se escribe antes de avanzar de paso; es lo que hace confiable la demo de “aprobar tras reiniciar”.
- Conexión del checkpointer abierta durante el `lifespan` de FastAPI.
- `audit_events` reemplaza a una tabla de segmentos: registra `segment_started/finished` (con `trace_id`, duración, ordinal), transiciones, aprobaciones y escrituras.
- **No hay transacción entre los dos archivos.** Recuperación explícita al arrancar: cada run en `running` se reconcilia contra `aget_state` (interrupt pendiente → `waiting_*`; grafo terminado → `completed` con su outcome; otro caso → `failed` con código `needs_manual_recovery`). Nunca se repite una escritura: la idempotencia de dominio lo garantiza. No se promete exactamente-una-vez.

## 8. Errores y límites

| Tipo | Ejemplos | Tratamiento |
|---|---|---|
| Transitorio | Timeout, 429/5xx, ERP indisponible | Retry acotado con backoff en un solo nivel (SDK del LLM con `max_retries`; ERP en el nodo `tools`). Agotado → error tipado al modelo |
| Permanente | Recurso inexistente, argumentos inválidos, acceso denegado | Sin retry; resultado de dominio o escalamiento |
| Salida inválida del modelo | Schema, evidencia inventada, número sin respaldo | Corrección limitada (replan) y luego `unable_to_complete` |
| Datos insuficientes/contradictorios | OC faltante, factura ambigua | Aclaración (interrupt) o resultado `insufficient_evidence`; nunca inventar |
| Falla del agente | Excepción no esperada | Run `failed` con código público, sin stack trace |

Límites configurables: 6 rondas de tools, 2 replans, timeout por llamada al LLM, `recursion_limit` de LangGraph como red de seguridad (pasos del grafo ≠ llamadas al LLM). Al agotar presupuesto: resultado parcial honesto o aclaración; **nunca** se ejecuta una acción por falta de presupuesto.

**Fault injection** determinista por configuración (p. ej., `FAULT_INJECTION=get_purchase_order:timeout:1` falla una vez), nunca aleatoria. El ERP simulado consulta datos sintéticos reales, no devuelve respuestas fijas.

## 9. Camino a producción (se explica, no se implementa)

Autenticación corporativa, RBAC y separación de funciones reales; PostgreSQL con migraciones y HA (y `PostgresSaver`); concurrencia distribuida con leases; workers para ejecuciones largas y streaming; outbox para efectos externos; `Idempotency-Key` HTTP; Langfuse self-hosted o con residencia de datos acordada, masking y retención; gestión de secretos; monitoreo y SLOs; evaluaciones continuas con datasets versionados; RAG real sobre políticas; revisión de costos por modelo.
