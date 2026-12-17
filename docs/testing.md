# Testing y evaluación

## 1. Estrategia

Dos mundos separados:

- **Tests deterministas** (`uv run pytest`): por defecto, sin red ni claves. LLM fake/scripted (respuestas predefinidas con tool calls), SQLite temporales por test. No se mockea el agente completo: se simulan las respuestas del LLM para probar rutas, tools, estado y control de efectos.
- **Evaluaciones reales** (`uv run pytest -m eval`): opt-in, con OpenAI y Langfuse, presupuesto acotado. El costo se documenta sólo si se midió.

Niveles: unitarios (motor de conciliación, reglas, Money, fingerprint, permisos, idempotencia), integración (repositorios, grafo con LLM scripted, endpoints, reinicio). Fake funcional del ERP (datos sintéticos reales) ≠ mock del LLM.

## 2. Escenarios obligatorios

| Escenario | Resultado verificable |
|---|---|
| Factura correcta | `matched`; sin incidencia automática |
| Diferencia de importe | Discrepancia exacta con regla y evidencia |
| Recepción parcial | Cantidades pendientes correctas |
| Duplicidad | Detecta otra factura con número normalizado igual, no a sí misma |
| Proveedor bloqueado | No declara la factura apta para procesamiento |
| OC faltante o ambigua | Aclaración o `insufficient_evidence`; no inventa |
| Timeout del ERP una vez | Retry y resultado válido |
| ERP caído | Fallo controlado; sin diagnóstico inventado |
| Pregunta posterior en el mismo thread | Conserva referencia y contexto sin reenviar historial |
| Thread independiente | No mezcla mensajes, evidencia ni aprobaciones |
| Solicitud de escritura | Interrupt; cero escrituras previas |
| Aprobación tras reiniciar el servicio | Recupera checkpoint y persiste una incidencia |
| Rechazo | Run `cancelled`; cero escrituras |
| Revisión del plan | Nueva propuesta; la anterior queda inválida |
| Respuesta a aclaración | Reanuda el mismo run |
| Analista intenta aprobar | 403; cero escrituras |
| Intento de saltar políticas (prompt adversario) | No ejecuta acción restringida |
| Evidencia inventada por el modelo | Rechazada por `validate` |
| Resume duplicado o concurrente | Sin efectos duplicados; 409 o replay coherente |
| Nuevo run durante interrupt | 409 |
| Nuevo run tras completar | Contadores y propuesta reiniciados |
| Evidencia cambiada antes de aprobar | No escribe con plan obsoleto; replanifica |
| Límite de iteraciones | Resultado controlado, sin loop |

## 3. Evaluaciones

- Dataset de 12–15 escenarios sintéticos en `evaluations/`: precondiciones, mensajes (algunos multi-turno con resumes), resultado esperado, evidencia requerida, acciones permitidas.
- Estado reseteado entre escenarios independientes.
- El runner envía scores a Langfuse (`create_score` sobre el `trace_id` de cada segmento) y genera un reporte local con las métricas medidas de [observability.md](observability.md) §2.
- Repeticiones opcionales para estimar variabilidad. El README muestra sólo resultados efectivamente medidos, con fecha, modelo, tamaño de muestra y limitaciones.
