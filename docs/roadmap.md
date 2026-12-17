# Plan de implementación por etapas

Cada etapa es un slice vertical que termina con tests y lint en verde y una verificación concreta. No se pasa a la siguiente sin confirmación. Antes de cada etapa se escribe su plan detallado en [`superpowers/plans/`](superpowers/plans/) (`YYYY-MM-DD-stage-N-<tema>.md`, tareas TDD cortas).

| Etapa | Estado |
|---|---|
| 0 — Especificación | ✅ Terminada (2026-12-17) |
| 1 — Bootstrap + dominio determinista | ✅ Terminada (2026-12-17) |
| 2 — Grafo investigador + primera traza real | ✅ Terminada (2026-12-17) |
| 3 — Threads, runs, HITL y persistencia durable | ✅ Terminada (2026-12-17) |
| 4 — Evaluación, métricas y empaquetado | ✅ Terminada (2026-12-17) |
| 5 — Presentación | ⏭ Siguiente |

## Etapa 0 — Especificación

- Revisión de la especificación contra el challenge; correcciones y simplificaciones aplicadas ([decisions.md](decisions.md)).
- `AGENTS.md` mínimo y agnóstico del agente de desarrollo; contexto en `docs/`.

## Etapa 1 — Bootstrap + dominio determinista (offline, sin LLM)

- `uv` + Python 3.12, `pyproject.toml` con rangos compatibles, `uv.lock`, Ruff, pytest, `.env.example`, `.gitignore`, `app/config.py` (pydantic-settings).
- Fixtures JSON sintéticas y 4 políticas Markdown; cada escenario de [testing.md](testing.md) §2 tiene al menos una factura que lo dispara (FC-00482 incluida).
- SQLAlchemy async + `business.db`; `cli seed` idempotente y `cli reset-demo` opt-in.
- `Money` + motor de conciliación por línea/SKU (`matched | discrepant | insufficient_evidence`, discrepancias tipadas, evidencia, reglas, limitaciones, `data_version`).
- Búsqueda de políticas por keywords con IDs de fragmento.
- **Tests:** motor (correcta, importe, parcial, duplicada, proveedor bloqueado, OC faltante), redondeo de `Money`, seed idempotente, búsqueda de políticas.
- **Hecho cuando:** `pytest` y `ruff` en verde; FC-00482 da ARS 600.000 (5 %) y 2 unidades pendientes.

## Etapa 2 — Grafo investigador + primera traza real

- Tools de lectura como adaptadores finos; nodo `tools` propio con retries, errores tipados, ledger de evidencias y fault injection determinista.
- `StateGraph`: `init_run → agent ⇄ tools → validate → finalize | fail`, con `submit_outcome` (`tool_choice="required"`), grounding numérico y límites (rondas, replans, `recursion_limit`).
- Langfuse v5 (CallbackHandler + `propagate_attributes`); modo local sin credenciales con advertencia.
- `cli ask` para correr una pregunta contra el grafo sin API.
- Elegir `OPENAI_MODEL` verificando soporte de tools con `tool_choice="required"`.
- **Tests:** grafo con LLM scripted (rutas, límite de iteraciones, timeout una vez → retry, ERP caído → fallo controlado, evidencia inventada → rechazada, número sin respaldo → corrección).
- **Hecho cuando:** tests offline en verde y una traza real en Langfuse para FC-00482 (requiere claves).

## Etapa 3 — Threads, runs, HITL y persistencia durable

- `AsyncSqliteSaver` en `checkpoints.db`, `durability="sync"`, abierto en el `lifespan`.
- Tablas `threads`, `runs` (`version`, `current_interrupt_id`, `proposal_id`), `incidents`, `audit_events`; índice único parcial de run activo; CAS en transiciones; recuperación al arrancar.
- Endpoints de [api.md](api.md); resume con unión discriminada; identidad demo `analyst`/`supervisor`.
- Nodos `ask_clarification`, `prepare_proposal`, `await_approval`, `execute_action`; fingerprint, revalidación e idempotencia.
- Pendientes detectados en la validación real de la etapa 2:
  - Errores de configuración del LLM (401/403, modelo inexistente) con código público propio (`llm_misconfigured`), distinto de `llm_unavailable` (hoy una clave inválida se informa como "modelo no disponible").
  - `get_purchase_order` devuelve también `supplier_code` (hoy la respuesta del agente muestra "Proveedor: ID 1").
  - Salida de la CLI en UTF-8 aunque se redirija (en Windows sale en cp1252 y los acentos se rompen al pasar por Git Bash).
- **Tests:** todos los escenarios de HITL, concurrencia, permisos y reinicio de [testing.md](testing.md) §2.
- **Hecho cuando:** la secuencia R1..R4 de [architecture.md](architecture.md) §6 corre completa por Swagger, con un reinicio del servicio entre la propuesta y la aprobación.

## Etapa 4 — Evaluación, métricas y empaquetado

- Dataset de 12–15 escenarios, runner `pytest -m eval`, scores a Langfuse y reporte local de las 8 métricas medidas.
- Dockerfile + `compose.yaml` (servicio único, volumen para `var/`, healthcheck).
- README: problema, alcance, supuestos, arquitectura, comandos, ejemplos REST, cómo ver trazas, resultados reales con fecha y modelo, mejoras productivas.
- **Hecho cuando:** smoke test desde cero (`docker compose up` → seed → demo) y resultados de eval reales documentados.

## Etapa 5 — Presentación

Objetivo 25 minutos:

| Bloque | Min |
|---|---|
| Problema y alcance | 3 |
| Arquitectura y decisiones | 5 |
| Demo: investigación multi-turno, aclaración, aprobación tras reinicio | 7 |
| Casos adversos y errores | 4 |
| Langfuse, métricas y evaluación | 4 |
| Mejoras productivas | 2 |

La demo se hace desde la interfaz web (`/ui/analista` y `/ui/supervisor`), con Swagger como respaldo. Preparar fixtures e IDs conocidos, trazas generadas en los días previos (retención de 30 días) y capturas como contingencia de red. Nunca presentar una simulación como ejecución real.

## Fuera del plan salvo pedido explícito

RAG vectorial, SSE, procesamiento masivo, `Idempotency-Key` HTTP, `ReviewRequest`, outbox, frontend productivo.

Agregado a pedido después de la etapa 4: bandeja de aprobaciones del supervisor e interfaz web de demo para analista y supervisor (D57, D58).
