# Challenge técnico: requisitos y cobertura

Requisitos del challenge técnico de AI Engineering. Uso de IA autorizado.

**Pedido:** una solución en Python con un agente de IA que reciba solicitudes, interprete qué se necesita y ejecute acciones para resolverlas, sobre un caso de uso elegido por el candidato. Stack obligatorio: Python, LangGraph, LangChain y Langfuse.

> “Lo importante no es la complejidad del caso, sino el criterio aplicado al diseño, desarrollo y observabilidad de la solución.” Esta frase guía todas las decisiones de alcance.

## Qué hay que mostrar y dónde se responde

| Requisito | Dónde |
|---|---|
| Problema elegido y por qué | [business.md](business.md) §1 |
| Diseño y estructura de la solución, flujo del agente | [architecture.md](architecture.md) §1–§3 |
| Cómo interpreta la solicitud, decide y usa herramientas | [architecture.md](architecture.md) §3–§4, [business.md](business.md) §5 |
| Manejo de integraciones/herramientas | [architecture.md](architecture.md) §4, §8 |
| Errores y casos en que no puede completar el objetivo | [architecture.md](architecture.md) §8 |
| Qué se registra en Langfuse | [observability.md](observability.md) §1 |
| Métricas técnicas y funcionales | [observability.md](observability.md) §2, [testing.md](testing.md) §3 |
| Mejoras para producción | [architecture.md](architecture.md) §9 |

## Entregables

- Código fuente.
- README breve: ejecución, decisiones principales y supuestos.
- Presentación de 20–30 minutos: problema y alcance, demo, decisiones técnicas, métricas y cómo analizarlas, mejoras productivas. Agenda en [plan/README.md](plan/README.md#etapa-5--presentación).
