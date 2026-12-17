# API REST

## 1. Convenciones

- Prefijo `/api/v1`; `/health` fuera del prefijo y sin llamar al LLM.
- UUID para IDs, fechas UTC ISO 8601, schemas Pydantic de request/response, Swagger en `/docs`.
- `POST runs` y `POST resume` son **síncronos respecto del segmento**: ejecutan hasta resultado, error o interrupt y liberan la conexión. Ninguna request queda esperando a un humano.
- Paginación simple con `limit` (máx. 100) y `offset`.

## 2. Identidad demo

Header `X-Demo-User`: `analyst` o `supervisor` (usuarios fijos del servidor). El rol nunca proviene de texto enviado al LLM. **No es autenticación productiva**; se documenta así en el README.

| Acción | analyst | supervisor |
|---|---|---|
| Crear/listar/leer sus threads, crear runs | ✓ | — |
| Resume `answer`, `revise`, `cancel` | ✓ (dueño del thread) | — |
| Resume `approve`, `reject` | — (403) | ✓ |
| Leer runs en `waiting_for_approval` e incidencias | ✓ (propios) | ✓ |
| Listar la bandeja de runs en `waiting_for_approval` (todos los threads) | — (403) | ✓ |

## 3. Endpoints

| Método | Ruta | Resultado |
|---|---|---|
| GET | `/health` | Estado del servicio y de las bases |
| POST | `/api/v1/threads` | 201, crea thread |
| GET | `/api/v1/threads` | Lista paginada |
| GET | `/api/v1/threads/{thread_id}` | Detalle, `active_run_id`, estado |
| GET | `/api/v1/threads/{thread_id}/messages` | Historial público |
| POST | `/api/v1/threads/{thread_id}/runs` | 201, ejecuta hasta terminal o interrupt |
| GET | `/api/v1/threads/{thread_id}/runs` | Historial paginado de runs |
| GET | `/api/v1/runs?status=waiting_for_approval` | Bandeja del supervisor: runs pendientes de aprobación de todos los threads, más antiguos primero; `limit` (1-100, default 20) y `offset`. Otro `status` → 422; analista → 403 |
| GET | `/api/v1/runs/{run_id}` | Estado, resultado, error o intervención pendiente |
| POST | `/api/v1/runs/{run_id}/resume` | 200, continúa el run interrumpido |
| GET | `/api/v1/incidents/{incident_id}` | Verificar la escritura |

Cada run incluye `message`, el mensaje inicial del usuario que lo originó.

La interfaz web (`/ui`, `/ui/analista`, `/ui/supervisor`) la sirve la misma app y consume esta API con el header demo; no forma parte del esquema OpenAPI (D58).

## 4. Resume: unión discriminada

```json
{"type": "answer",  "interrupt_id": "...", "answer": "..."}
{"type": "approve", "interrupt_id": "...", "proposal_id": "..."}
{"type": "reject",  "interrupt_id": "...", "proposal_id": "...", "reason": "..."}
{"type": "revise",  "interrupt_id": "...", "proposal_id": "...", "feedback": "..."}
{"type": "cancel",  "interrupt_id": "..."}
```

Pydantic `Field(discriminator="type")`: combinaciones inválidas → 422. `answer` sólo es válido en `waiting_for_input`; `approve|reject|revise` sólo en `waiting_for_approval`.

## 5. Errores

Formato único: `{"error": {"code": "run_active", "message": "...", "details": {...}}}`.

| HTTP | Cuándo |
|---|---|
| 401 | `X-Demo-User` ausente o desconocido (`unknown_user`) |
| 404 | Thread, run o incidencia inexistente o ajeno |
| 409 | Run activo en el thread, interrupt/propuesta vencidos o ya respondidos, transición inválida, conflicto de idempotencia |
| 422 | Payload inválido |
| 403 | Rol sin permiso para la acción |

Códigos `error.code` de las respuestas HTTP de error:

| HTTP | Códigos |
|---|---|
| 401 | `unknown_user` |
| 403 | `forbidden` |
| 404 | `thread_not_found`, `run_not_found`, `incident_not_found`, `not_found` (ruta inexistente) |
| 409 | `run_active` (con `details.active_run_id`), `run_state_changed`, `invalid_resume_type`, `interrupt_mismatch`, `proposal_mismatch`, `idempotency_conflict` |
| 422 | `invalid_request` (con `details.errors`: `loc`, `message`, `type`, sin el valor enviado) |
| 500 | `internal_error` |

Los threads son visibles sólo para su dueño (`analyst`): el `supervisor` no los lista y recibe 404 al pedirlos, pero sí lee cualquier run e incidencia por ID. `GET /health` responde 503 con `"status": "degraded"` si falla alguna de las dos bases.

Códigos `error.code` dentro de un run `failed`: `recursion_limit`, `llm_unavailable`, `llm_misconfigured`, `internal_error`, `needs_manual_recovery` (run que quedó en `running` tras un reinicio sin checkpoint recuperable).

**HTTP de error vs. run terminal:** si el run llegó a crearse, la respuesta es 201/200 con el run en su estado (`completed` con `outcome_type=unable_to_complete` para fallas de negocio esperadas; `failed` con `error.code` público para fallas del agente). Los códigos HTTP de error quedan para requests que no pudieron iniciar o reanudar un run. Nunca se devuelve stack trace.

## 6. Sesión de ejemplo

```http
POST /api/v1/threads
X-Demo-User: analyst

{"title": "Investigación FC-00482"}
```

```http
POST /api/v1/threads/{thread_id}/runs
X-Demo-User: analyst

{"message": "Investigá la factura FC-00482"}
```

```json
{
  "id": "<run_1>", "thread_id": "<thread_id>", "message": "Investigá la factura FC-00482",
  "status": "completed",
  "result": {
    "answer": "La factura FC-00482 no concilia: ...",
    "outcome_type": "answer",
    "invoice_number": "FC-00482",
    "evidence_refs": ["invoice:FC-00482", "po:OC-1001", "receipt:REC-2001"],
    "reconciliation": {"status": "discrepant", "discrepancies": ["..."]}
  },
  "interrupt": null
}
```

```http
POST /api/v1/threads/{thread_id}/runs
X-Demo-User: analyst

{"message": "Prepará una incidencia por esas diferencias"}
```

```json
{
  "id": "<run_3>", "status": "waiting_for_approval", "result": null,
  "interrupt": {
    "id": "<interrupt_id>", "type": "approval", "proposal_id": "<proposal_id>",
    "message": "¿Autorizás registrar la incidencia?",
    "proposed_action": {"type": "create_incident", "invoice_number": "FC-00482",
                        "category": "reconciliation_discrepancy"},
    "evidence_refs": ["..."]
  }
}
```

```http
POST /api/v1/runs/{run_3}/resume
X-Demo-User: supervisor

{"type": "approve", "interrupt_id": "<interrupt_id>", "proposal_id": "<proposal_id>"}
```

```json
{"id": "<run_3>", "status": "completed",
 "result": {"answer": "Incidencia registrada.", "incident_id": "<incident_id>"},
 "interrupt": null}
```

Los IDs entre ángulos son ilustrativos; la demo usa IDs reales generados por el servicio.
