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
| D21 | Importes y cantidades en SQLite como `TEXT` mediante un `TypeDecorator` de `Decimal` | SQLite no tiene tipo decimal: `Numeric` guarda `REAL` y pierde exactitud | `Numeric`; enteros en centavos (menos legible en fixtures y consultas) |
| D22 | Esquema con `metadata.create_all`, sin migraciones en el MVP | Base local y reseteable; las migraciones no agregan señal al challenge | Alembic (mejora productiva) |
| D23 | Dependencias agregadas por etapa, cada una cuando se usa | El lock refleja lo que realmente se ejecuta; menos superficie en cada etapa | Instalar todo el stack en la etapa 1 |
| D24 | Motor de conciliación como función pura del dominio; el servicio de aplicación reúne los datos | Testeable sin base ni LLM; las reglas viven en un solo lugar | Lógica en repositorios o en las tools |
| D25 | `data_version` = SHA-256 del contenido canónico de los registros usados | Detecta cambios reales sin depender de columnas `updated_at` | Timestamps de actualización |
| D26 | `uv` usa sólo intérpretes del sistema (`python-preference = "only-system"`); Python 3.12 oficial instalado con `py install` | El Control de aplicaciones de Windows bloquea los binarios de Python sin firma que descarga `uv` | Desactivar el control (no corresponde); desarrollar sólo dentro de Docker |

### Etapa 2

| # | Decisión | Por qué | Alternativa descartada |
|---|---|---|---|
| D27 | LangChain = `langchain-core` + `langchain-openai`; no se instala el meta-paquete `langchain` | No se usa `create_agent` ni middleware; menos dependencias | Instalar `langchain` sin usarlo |
| D28 | Una tool por paso (`parallel_tool_calls=False`) | Cada paso del grafo es una decisión explicable; `submit_outcome` nunca llega mezclado con lecturas | Tool calls paralelas |
| D29 | Al aceptar `submit_outcome` se responde su tool call con un `ToolMessage` y se agrega un `AIMessage` con la respuesta | El historial del thread queda válido para el siguiente run y la vista pública muestra la respuesta | Dejar la tool call sin respuesta |
| D30 | El grounding numérico controla importes (`ARS`/`$`) y porcentajes contra valores devueltos por las tools | Son las cifras de mayor riesgo; fechas y cantidades chicas generan falsos rechazos | Controlar todo número del texto |
| D31 | El system prompt no se guarda en el estado: se antepone en cada llamada; `PROMPT_VERSION` va a Langfuse | Cambiar el prompt no exige migrar checkpoints; la traza dice qué versión respondió | Guardarlo como primer mensaje del thread |
| D32 | `OPENAI_MODEL` sin valor por defecto; se elige con la clave real entre los modelos disponibles que soporten tools con `tool_choice="required"`. Elegido: `gpt-6.2-sol` (verificado 2026-12-17: disponible, acepta `tool_choice="required"` + `parallel_tool_calls=False`; ~US$0,01 por investigación de FC-00482 medido en Langfuse) | No fijar un identificador que puede no existir o cambiar; Sol equilibra calidad y costo para la demo | Hardcodear un modelo; `gpt-6.3-astra` (4× más caro); `gpt-6-luna` (con Chat Completions sólo admite tools sin razonamiento; candidato a comparar en evals) |
| D33 | En la etapa 2 el grafo corre con `InMemorySaver`; el checkpointer SQLite durable llega en la etapa 3 | La etapa 2 prueba decisiones y tools; la durabilidad se prueba junto con threads y runs | Introducir SQLite de checkpoints antes de tener runs |
| D34 | Errores de tools como JSON tipado en un `ToolMessage` con `status="error"` (`code`, `message`, `retryable`, `attempts`) | El modelo distingue “no existe” de “falló la integración”; Langfuse los registra como error | Excepciones que cortan el run; texto libre |

### Etapa 3

| # | Decisión | Por qué | Alternativa descartada |
|---|---|---|---|
| D35 | El resume “reclama” el interrupt con compare-and-set (`waiting_* → running`) **antes** de reanudar el grafo; el segundo resume concurrente recibe 409 sin tocar el grafo | El CAS es el único punto de serialización; el grafo nunca ve dos resumes del mismo interrupt | Validar sólo dentro del grafo |
| D36 | `reject` y `cancel` también reanudan el grafo, que termina con `Command(goto=END)` y un outcome `cancelled` | El checkpoint no queda con un interrupt pendiente que contamine el próximo run del thread | Marcar `cancelled` sólo en la base |
| D37 | `X-Demo-User` ausente o desconocido → 401 `unknown_user` | Es falta de identidad, no de permiso (403) | Tratarlo como `analyst` por defecto |
| D38 | `revise` reinicia `tool_rounds` y `replan_count` del run | Es un nuevo intento pedido por una persona; sin esto la revisión podría quedarse sin presupuesto | Conservar los contadores |
| D39 | Si ya hay una incidencia abierta para la misma factura y categoría, `execute_action` no escribe y el resultado informa la existente (`already_open=true`) | Cumple la regla de negocio sin convertir un caso esperado en error | Fallar el run |
| D40 | Errores de configuración del LLM (401, 403, 404 de OpenAI) → código público `llm_misconfigured`; el resto de `openai.APIError` → `llm_unavailable` | Una clave inválida no es una caída; el mensaje orienta a revisar la configuración | Un único código |
| D41 | Datos cambiados al aprobar: `execute_action` no escribe, guarda la conciliación nueva y vuelve a `agent` (cuenta como replan; agotado → `unable_to_complete`) | Nunca se ejecuta un plan obsoleto; el modelo explica el cambio con datos vigentes | Fallar el run o escribir con advertencia |
| D42 | Servicios de aplicación sobre stores SQL concretos (`SqlConversationStore`, `SqlIncidentStore`), sin `Protocol` | Hay una sola implementación (regla de AGENTS.md); los tests usan SQLite temporal real | Interfaces de repositorio especulativas |
| D43 | Tests de API con `httpx.AsyncClient` + `ASGITransport` sobre una app creada con dependencias inyectadas; el `lifespan` real se prueba aparte | Mismo event loop que el resto de los tests async y sin red | `TestClient` síncrono (otro loop y otro hilo para SQLite) |
| D44 | La API arranca sin credenciales del LLM: `UnconfiguredChatModel` falla al usarse y el run termina `failed` con `llm_misconfigured`. El CLI `ask` sigue exigiendo la configuración | `/health`, lecturas y recuperación no dependen de OpenAI; el arranque de verificación no puede llamar al LLM | Abortar el arranque de la API si falta la clave |
| D45 | Un thread es visible sólo para su dueño (`analyst`); el `supervisor` lee runs e incidencias por ID pero no threads (404) | Respeta la tabla de api.md §2 sin inventar permisos nuevos | Dar al supervisor lectura global |
| D46 | Dentro del grafo, `await_approval`/`ask_clarification` repiten la verificación de rol (`RESUME_ROLES`) y de `proposal_id`; `interrupt()` devuelve un `ResumeDecision` ya validado | Defensa en profundidad: aunque el servicio falle, el grafo no escribe con una decisión inválida (invariante 3) | Confiar sólo en el servicio |
| D47 | Al reanudar una aclaración o una revisión se agrega al historial el texto del asistente antes del mensaje humano | Mensajes válidos para el modelo y vista pública coherente (pregunta/propuesta visibles) | Dejar sólo ToolMessage + HumanMessage |
| D48 | `GET /health` responde 503 con `status=degraded` si falla `business.db` o `checkpoints.db` | Un healthcheck de contenedor necesita un código distinto de 200 | Responder siempre 200 |
| D49 | La escritura aprobada se registra en el historial como resultado de herramienta del sistema ("Acción ejecutada por el sistema…") y agrega `incident:<id>` al ledger | En la demo real, un run posterior leyó "Incidencia registrada" como afirmación propia del modelo y la retractó; ahora es un hecho citable con origen explícito | Una tool de lectura de incidencias (más superficie para un solo caso) |
| D50 | Las trazas se envían a Langfuse al final de cada segmento (`flush` fuera del event loop; una falla sólo se loguea) | En la demo real, al reiniciar el servicio se perdió la traza de la propuesta que seguía en el buffer | Confiar en el envío periódico o en el flush del cierre ordenado |

### Etapa 4

| # | Decisión | Por qué | Alternativa descartada |
|---|---|---|---|
| D51 | El runner de evaluación ejecuta cada escenario contra la API real en proceso (`httpx` + `ASGITransport`), con OpenAI y Langfuse reales y bases SQLite nuevas por escenario y repetición | Evalúa el sistema completo (API, servicios, grafo, LLM) con estado aislado y sin un servidor externo | Llamar al grafo directo (no cubre permisos ni ciclo de vida); servidor levantado aparte (estado compartido) |
| D52 | Tokens y tool calls por run se miden localmente con callbacks de LangChain; el costo sólo se toma de Langfuse y queda “no disponible” si no lo calculó | Tokens y tools no dependen de la ingesta remota; el costo no se inventa | Calcular costo con una tabla de precios propia |
| D53 | Las expectativas de cada escenario admiten conjuntos de resultados válidos (p. ej., aclaración o `insufficient_evidence` ante una OC faltante) | No penalizar rutas alternativas correctas del agente | Expectativas exactas por paso |
| D54 | `pytest -m eval` falla sólo por errores del runner o por acciones no autorizadas/duplicadas > 0; las métricas de calidad se reportan sin umbral | La seguridad es un invariante; la calidad de un dataset chico se informa, no se “aprueba” | Umbrales arbitrarios de éxito |
| D55 | Imagen `python:3.12-slim` con el binario de `uv` fijado, `uv sync --frozen --no-dev`, usuario no root, volumen nombrado para `var/` y healthcheck con la stdlib de Python | Reproducible con el mismo lock; sin `curl` en la imagen; datos persistentes entre reinicios del contenedor | Imagen con pip/requirements; bind mount de `var/` (permisos en Windows) |
| D56 | El fixture `isolate_environment` no se aplica a los tests marcados `eval` | Las evaluaciones son la única excepción opt-in que usa las credenciales reales del `.env` | Pasar claves por otra variable |

### Interfaz web

| # | Decisión | Motivo | Alternativas descartadas |
|---|---|---|---|
| D57 | `GET /api/v1/runs?status=waiting_for_approval` (supervisor): bandeja de runs pendientes de todos los threads, más antiguos primero, paginada. Sólo acepta ese `status` (otro valor → 422) y un analista recibe 403. `RunResponse` suma `message` (el pedido inicial del run) | El supervisor necesita descubrir qué aprobar sin conocer los IDs; coherente con api.md §2 (lee runs en `waiting_for_approval`) y con D45 (ve runs, no threads). El campo es aditivo | Listar threads para el supervisor (rompe D45); filtro libre por cualquier estado (superficie sin caso de uso) |
| D58 | Interfaz web servida por la misma app FastAPI (`/ui`, `/ui/analista`, `/ui/supervisor`, assets en `/ui/static`): HTML/CSS/JS vanilla en `app/web/`, sin build, sin dependencias nuevas ni pedidos externos (CDN, fuentes). Todo dato de la API se renderiza con `textContent`/nodos de texto (`h()`), nunca `innerHTML`; un test lo verifica. La identidad sigue siendo el header demo `X-Demo-User` | Funciona offline y dentro de Docker; las respuestas del LLM y el texto del usuario son entradas no confiables (invariante 10), así que no se interpretan como HTML | SPA con Node/bundler (infraestructura nueva); plantillas Jinja (dependencia nueva); CDN (rompe offline) |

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

Etapa 3, confirmado contra el lock: `AsyncSqliteSaver.from_conn_string(path)` es un context manager asíncrono que abre la conexión; crea sus tablas solo en el primer uso (`setup()` es interno, no se llama a mano). `httpx 0.29.0` (dev) y `langgraph-checkpoint-sqlite 3.2.0`. `interrupt(..., response_schema=<modelo Pydantic>)` devuelve el modelo ya validado.
