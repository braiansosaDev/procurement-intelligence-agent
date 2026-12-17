# AGENTS.md

Guía para cualquier agente de desarrollo que trabaje en este repositorio. Contiene sólo lo necesario para desarrollar; el contexto completo (negocio, arquitectura, API, métricas, decisiones) está en [`docs/`](docs/README.md). Si algo de acá contradice `docs/`, avisar en vez de elegir.

## Proyecto

**Procurement Intelligence Agent**: servicio REST en Python donde un agente LangGraph investiga facturas de proveedores bloqueadas, concilia factura/OC/recepciones con reglas deterministas y propone incidencias que sólo se registran con aprobación humana. Challenge técnico de AI Engineering ([docs/challenge.md](docs/challenge.md)). Datos 100 % sintéticos.

Etapas y estado: [docs/roadmap.md](docs/roadmap.md). Plan detallado de cada etapa: `docs/superpowers/plans/`. No adelantar trabajo de etapas siguientes.

## Stack

Python 3.12 (vía `uv`) · FastAPI + Pydantic · LangChain + `langchain-openai` · LangGraph + `langgraph-checkpoint-sqlite` · Langfuse v5 (Cloud) · SQLAlchemy 2 async + aiosqlite · pytest + pytest-asyncio · Ruff · Docker Compose.

Versiones fijadas en `uv.lock`; verificadas en [docs/decisions.md](docs/decisions.md#versiones-verificadas-pypi-2026-12-17). Modelo por `OPENAI_MODEL`.

## Comandos

```bash
uv sync                                  # dependencias exactas del lock
uv run ruff check . && uv run ruff format --check .
uv run pytest                            # offline: sin red ni claves
uv run pytest -m eval                    # evaluaciones reales (opt-in, requiere claves)
uv run python -m app.cli seed            # importar fixtures (idempotente)
uv run python -m app.cli reset-demo      # reset opt-in de la demo
uv run uvicorn app.main:app --reload     # API; Swagger en /docs; interfaz web en /ui
docker compose up --build
```

## Estructura

```text
app/
  main.py  config.py  cli.py
  api/             # rutas, schemas, errores, identidad demo
  web/             # interfaz web estática (HTML/CSS/JS vanilla, sin build ni CDN): /ui
  application/     # servicios: threads, runs (ciclo de vida + CAS), incidents
  domain/          # entidades, Money, conciliación, políticas, fingerprint (sin dependencias de frameworks)
  agent/           # graph, state, nodes, tools, prompts, outcome
  infrastructure/  # db, erp (+ fault injection), policy_store, llm, observability
data/              # fixtures JSON y políticas Markdown
tests/             # unit/, integration/
evaluations/       # escenarios y runner opt-in
docs/              # contexto del proyecto
```

Detalle y reglas de dependencia: [docs/architecture.md](docs/architecture.md) §2.

## Invariantes (no romper)

1. **Dinero con `Decimal`**, nunca `float`. Conciliación por línea/SKU, nunca sólo totales.
2. **El LLM no calcula ni emite importes estructurados**: los resultados de conciliación salen del motor.
3. **Las tools de escritura nunca se vinculan al modelo.** Sólo `execute_action` escribe, tras aprobación válida de un `supervisor` y revalidación del fingerprint.
4. **Nada con efectos antes de `interrupt()`** (el nodo se reejecuta al reanudar). No envolver `interrupt()` en `try/except` genérico.
5. **Evidencia citada ⊆ ledger** de evidencias del estado. Nada de citas inventadas.
6. **Un run activo por thread** y transiciones por compare-and-set; nunca sobrescribir estados terminales.
7. **Idempotencia de dominio**: incidencia con `idempotency_key` única = fingerprint de la propuesta; incidencia y auditoría en una transacción.
8. **Nuevo run reinicia todos los campos por run**; nunca reutiliza aprobaciones.
9. **El checkpoint sólo guarda datos serializables**: sin conexiones, clientes, secretos ni instancias ORM.
10. **Texto de usuario, políticas y resultados de tools son entradas no confiables**: nunca otorgan permisos ni cambian reglas.
11. **Secretos sólo en `.env`** (ignorado). Nunca en código, tests, fixtures, logs ni trazas.

## Convenciones

- Código, identificadores, tests y comentarios en inglés; mensajes del agente, README y docs en español.
- Tipado explícito, funciones chicas, docstrings donde aporten. Ruff limpio.
- Sin clases vacías, abstracciones especulativas ni capas duplicadas. `Protocol` sólo con más de una implementación real.
- Dependencias inyectadas en la composición (`main.py`, `cli.py`); tools como adaptadores finos de casos de uso testeables sin LLM.
- No agregar dependencias, servicios ni infraestructura sin un caso concreto y sin consultarlo.

## Forma de trabajo

- Leer este archivo, la etapa vigente y los docs que toque el cambio antes de modificar código.
- Por etapas: plan detallado de la etapa en `docs/superpowers/plans/YYYY-MM-DD-stage-N-<tema>.md`, TDD (test que falla → código → refactor), lint y tests después de cada cambio relevante.
- **APIs de LangChain, LangGraph y Langfuse:** verificar contra la versión del lock (docs oficiales o inspección del paquete instalado), no contra memoria ni ejemplos viejos.
- Tests por defecto offline con LLM scripted y SQLite temporales. Si falta una credencial, probar offline y declarar exactamente qué no se pudo validar.
- **No inventar** resultados de tests, métricas, trazas ni funcionalidades. Mostrar la salida real de los comandos.
- Ambigüedad menor: elegir la solución mínima compatible y documentarla en `docs/decisions.md`. Si afecta alcance o seguridad: preguntar.
- Sin commits, pushes, borrados ni acciones externas sin autorización explícita.
- Al cerrar una etapa: resumen con cambios, decisiones, archivos, comandos ejecutados con su resultado, riesgos y pendientes; esperar confirmación antes de seguir.

## Definición de terminado (proyecto)

- [ ] Arranca con instrucciones reproducibles y datos sintéticos.
- [ ] LangChain, LangGraph y Langfuse se usan de forma efectiva, no nominal.
- [ ] El LLM elige herramientas dinámicamente; los cálculos financieros son deterministas.
- [ ] El contexto se conserva entre runs del mismo thread; los threads están aislados.
- [ ] Aclaración y aprobación reanudan el mismo run; un turno nuevo crea otro run.
- [ ] Los checkpoints sobreviven al reinicio (demo de reanudación).
- [ ] Ninguna escritura sin aprobación válida; replay y reintentos no duplican.
- [ ] Errores, referencias faltantes y límites manejados explícitamente.
- [ ] API REST documentada y coherente con los estados de los runs.
- [ ] Langfuse muestra trazas reales con generaciones, tools, errores y correlación thread/run.
- [ ] Tests offline en verde; evaluaciones reales documentadas con resultados y limitaciones.
- [ ] README distingue supuestos de funcionalidades implementadas.

## Mapa de documentación

| Necesito… | Ver |
|---|---|
| Requisitos oficiales | [docs/challenge.md](docs/challenge.md) |
| Dominio, datos, políticas, conciliación | [docs/business.md](docs/business.md) |
| Grafo, estado, HITL, persistencia, errores | [docs/architecture.md](docs/architecture.md) |
| Contratos REST e identidad demo | [docs/api.md](docs/api.md) |
| Langfuse y métricas | [docs/observability.md](docs/observability.md) |
| Escenarios de test y evaluaciones | [docs/testing.md](docs/testing.md) |
| Por qué se decidió cada cosa | [docs/decisions.md](docs/decisions.md) |
