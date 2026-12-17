# Decisiones técnicas

Registro breve: qué se decidió, por qué y qué se descartó. Material directo para la presentación. Origen: revisión de la especificación inicial contra el challenge (2026-12-17).

| # | Decisión | Por qué | Alternativa descartada |
|---|---|---|---|
| D01 | Servicio REST autónomo con threads y runs como recursos | Muestra estado conversacional, HITL y reanudación de forma explícita y testeable | Endpoint único `/chat`; CLI sola |
| D02 | Grafo `StateGraph` explícito | Cada transición es explicable y testeable | `create_agent` / agente prearmado opaco |
| D03 | Cálculos financieros en un motor determinista con `Decimal`; el LLM nunca emite importes estructurados | Exactitud y auditabilidad; elimina validar números “copiados” por el LLM | Que el LLM devuelva `discrepancies` |
| D04 | Salida final como tool `submit_outcome` con `tool_choice="required"` | Una llamada al LLM por paso y un único punto de validación | Loop de tools + segunda llamada con `with_structured_output` (queda como fallback) |
| D05 | Ledger de evidencias en el estado; citas fuera del ledger se rechazan | “No inventar evidencia” como regla de código | Confiar en el prompt |
| D06 | Grounding numérico de `answer` contra resultados del motor/tools | Detecta alucinaciones numéricas a bajo costo; medible | LLM-as-a-judge como control |
| D07 | Tools de escritura nunca vinculadas al LLM; nodo `execute_action` tras aprobación | La autorización no depende del modelo | Tool de escritura con confirmación en prompt |
| D08 | `interrupt_id` = `Interrupt.id` de LangGraph (`version="v2"`) | Evita mantener un mapeo de IDs propio | ID de aplicación paralelo |
| D09 | Huella de propuesta (`sha256(acción + args + data_version)`) como clave de idempotencia y detector de cambios | Una sola comparación cubre aprobación obsoleta y replay | Clave por `run_id`; versionado manual |
| D10 | Separación de funciones demo: `analyst` propone, `supervisor` aprueba (header `X-Demo-User`) | Demuestra control de autorización real (403) sin auth corporativa | Una sola identidad que se autoaprueba |
| D11 | Ciclo de vida sin `pending`; `cancelled` con `reason` | Ejecución síncrona: `pending` nunca sería observable | Estado transitorio sin uso |
| D12 | Un run activo por thread: índice único parcial + compare-and-set con `version` | Correcto ante concurrencia sin locks en memoria | Lock en memoria |
| D13 | Dos SQLite: negocio (`business.db`) y checkpoints (`checkpoints.db`); recuperación explícita al arrancar | Responsabilidades separadas; se documenta que no hay transacción entre ambos | Un solo archivo compartido |
| D14 | `durability="sync"` | La demo de aprobar tras reiniciar no puede perder checkpoints | `async` / `exit` |
| D15 | Async de punta a punta (FastAPI, `AsyncSqliteSaver`, SQLAlchemy async) | Evita compartir conexiones SQLite entre hilos | Síncrono con threadpool |
| D16 | Langfuse Cloud, plan Hobby | Gratis, sin infraestructura; datos 100 % sintéticos | Self-hosted (requiere Postgres, ClickHouse, Redis y S3) |
| D17 | `uv` con Python 3.12 y `uv.lock` | Reproducible e independiente del Python del sistema (3.14) | pip + requirements |
| D18 | Nodo `tools` propio en lugar de `ToolNode` | Retries tipados, errores legibles por el modelo y ledger de evidencias en un lugar | `ToolNode` + wrappers |
| D19 | Búsqueda de políticas por keywords con IDs de fragmento | Suficiente para 4 documentos; no se llama “vectorial” | RAG con embeddings (extensión opcional) |
| D20 | Una acción por propuesta; una sola escritura (`create_incident`) | Alcanza para demostrar HITL e idempotencia | `request_invoice_review`, múltiples acciones |

## Simplificaciones respecto de la especificación inicial

| Quitado del MVP | Motivo | Dónde queda |
|---|---|---|
| `Idempotency-Key` HTTP | La idempotencia de dominio + CAS ya cubren el replay; dos mecanismos confunden | Mejora productiva |
| Tabla `run_segments` | `audit_events` ya es la línea de tiempo | `audit_events` |
| `ReviewRequest` / `request_invoice_review` | Sin señal adicional | Fuera |
| Outbox de notificaciones | Sin caso en la demo | Mejora productiva |
| 15 métricas instrumentadas | Se miden 8; el resto se define | [observability.md](observability.md) |

## Versiones verificadas (PyPI, 2026-12-17)

langgraph 1.3.4 · langchain 1.7.0 (requiere langgraph ≥1.3.2,<1.4) · langchain-core 1.9.5 · langchain-openai 1.8.10 · langgraph-checkpoint-sqlite 3.2.0 · langfuse 5.3.0 · fastapi 0.168.1 · pydantic 2.14.4 · sqlalchemy 2.1.10 · aiosqlite 0.22.1 · uvicorn 0.58.0 · pytest 9.2.0 · pytest-asyncio 1.5.0 · ruff 0.17.7. Todas compatibles con Python 3.12.

Pendiente de confirmar contra el lock en la etapa 3: construcción exacta de `AsyncSqliteSaver` y si requiere `setup()`.
