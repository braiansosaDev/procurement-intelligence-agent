# Negocio y dominio

## 1. Problema y por qué

Un analista de compras/administración recibe facturas de proveedores bloqueadas. Para entender el motivo tiene que cruzar a mano la factura, la orden de compra (OC), las recepciones de mercadería, el contrato y las políticas internas. Es lento, propenso a error, y la acción correctiva (registrar una incidencia) suele hacerse sin la evidencia adjunta.

El **Procurement Intelligence Agent** investiga la incidencia conversando con el analista. Elige qué consultar, concilia con reglas deterministas, explica la evidencia y propone una incidencia que sólo se registra con aprobación humana explícita.

Por qué este caso:

- Combina decisiones del LLM (qué consultar, cómo explicar) con cálculos que no deben quedar en manos del LLM (importes, cantidades).
- Tiene una escritura con riesgo real, que justifica human-in-the-loop, idempotencia y auditoría.
- Las investigaciones duran varios turnos, lo que justifica estado conversacional persistente y reanudación.

Entorno corporativo genérico, **con datos sintéticos y políticas ficticias**. No reproduce procedimientos reales ni usa datos, credenciales, código o sistemas propietarios.

## 2. Usuarios

| Rol | Puede |
|---|---|
| Analista (`analyst`) | Abrir investigaciones (threads), conversar (runs), responder aclaraciones, pedir revisión de una propuesta, cancelar su run |
| Supervisor (`supervisor`) | Aprobar o rechazar propuestas de escritura de cualquier thread. No conversa con el agente |

El analista **no puede aprobar** sus propias propuestas (separación de funciones). La identidad es simulada: ver [api.md](api.md) §2.

## 3. Alcance

Casos principales:

- Investigar por qué está bloqueada una factura (por número, proveedor u otro dato).
- Conciliar factura, OC y recepciones (three-way matching) por línea/SKU.
- Consultar políticas internas y condiciones contractuales simuladas.
- Detectar inconsistencias y explicar la evidencia que las sustenta.
- Pedir información faltante o resolver ambigüedades con el usuario.
- Proponer y registrar una incidencia administrativa, previa aprobación explícita.
- Continuar la misma investigación en otro turno, después de una pausa o de reiniciar el servicio.

Ejemplo: «Investigá la factura FC-00482» → «¿Qué dice el contrato?» → «¿Qué pasa con los equipos faltantes?» → «Prepará una incidencia y solicitame aprobación».

**Fuera de alcance:** pagos reales, cambios de cuentas bancarias, aprobación de facturas para pago, liberación de bloqueos, OCR, frontend productivo (sólo una interfaz web de demo, D58), autenticación corporativa, integraciones bancarias reales, multiagentes, workers distribuidos, Redis/Celery, cloud, MCP, notificaciones reales. Extensiones opcionales que no forman parte de la primera versión: RAG vectorial, SSE, procesamiento masivo.

## 4. Datos simulados

Fixtures JSON y políticas Markdown en `data/`, importadas a SQLite con un comando `seed` explícito e idempotente. La base **no** se resetea al arrancar (rompería la demo de persistencia); hay un `reset-demo` opt-in. Tests y demo usan bases distintas.

| Entidad | Campos principales |
|---|---|
| Supplier | id, code, name, status (`active`, `blocked`) |
| Contract | id, supplier_id, effective_from, effective_to, pricing_terms, policy_ref |
| PurchaseOrder | id, number, supplier_id, currency, status (`open`, `closed`), created_at |
| PurchaseOrderLine | id, order_id, sku, description, quantity, unit_price |
| Invoice | id, number, supplier_id, purchase_order_id (nullable), currency, status (`received`, `blocked`), issue_date |
| InvoiceLine | id, invoice_id, sku, quantity, unit_price |
| GoodsReceipt | id, number, purchase_order_id, status (`confirmed`, `pending`, `rejected`), received_at |
| GoodsReceiptLine | id, receipt_id, sku, quantity |
| Incident | id, invoice_id, category, reason, evidence_refs, status, idempotency_key, thread_id, run_id, created_by, approved_by, created_at |

Volumen: ~5 proveedores, ~15 OC, ~20 facturas, ~15 recepciones, 5 contratos, 4 políticas. Cada escenario de [testing.md](testing.md) §2 tiene al menos una factura que lo dispara. IDs estables y nombres ficticios.

**Dinero:** `Decimal` (nunca `float`), redondeo explícito `ROUND_HALF_UP` a 2 decimales (porcentajes también), formato `ARS 12.600.000,00` en mensajes. Simplificaciones del MVP: importes netos, moneda única ARS, sin impuestos, descuentos ni conversiones.

**Caso FC-00482:** OC por 20 equipos a ARS 600.000 (ARS 12.000.000); factura por 20 a ARS 630.000 (ARS 12.600.000); recepción confirmada de 18. Diferencia de importe ARS 600.000 (5 % sobre la OC) y 2 unidades facturadas sin recibir.

## 5. Políticas ficticias

Documentos Markdown versionados en `data/policies/`, con IDs de fragmento citables. Las reglas se implementan en código; el texto recuperado **nunca** cambia reglas ni otorga permisos.

- **POL-001 — Correspondencia.** La factura debe corresponder al proveedor y a la OC correctos. Referencias faltantes o ambiguas requieren aclaración; no se inventan asociaciones.
- **POL-002 — Three-way matching.** Por línea/SKU: cantidad facturada ≤ cantidad recibida en recepciones `confirmed` acumuladas; precio unitario facturado = precio de la OC (tolerancia del MVP: cero). El cálculo de la diferencia (absoluta y %) está separado de la decisión (dentro/fuera de tolerancia).
- **POL-003 — Duplicidad y proveedor.** Duplicada = otra factura del mismo proveedor con número normalizado igual (mayúsculas, sin espacios ni guiones, sin ceros a la izquierda), excluyendo la propia. Proveedor `blocked` impide declarar la factura apta para procesamiento, pero permite registrar una incidencia de investigación.
- **POL-004 — Escrituras.** Toda escritura requiere aprobación explícita de un supervisor y revalidación de permisos, alcance, estado y vigencia de la propuesta. El agente no autoriza pagos, no modifica facturas/OC/recepciones y no libera bloqueos.

## 6. Contrato de conciliación

`reconcile_invoice(invoice_number)` devuelve un resultado tipado:

- `status`: `matched` | `discrepant` | `insufficient_evidence`
- `discrepancies`: lista tipada (`price_mismatch`, `quantity_not_received`, `sku_not_in_po`, `duplicate_invoice`, `supplier_blocked`), cada una con SKU, valores esperados/observados, diferencia absoluta y porcentual, y la regla aplicada.
- `evidence_refs`: IDs de los registros usados (`invoice:FC-00482`, `po:OC-1001`, `receipt:REC-2001`, `policy:POL-002#2`).
- `rules_applied`, `limitations` (p. ej., recepción `pending` ignorada).
- `data_version`: hash SHA-256 del contenido canónico de los registros usados (factura, OC, recepciones, proveedor), usado para detectar cambios antes de ejecutar (ver [architecture.md](architecture.md) §6).

Un error de integración **no** equivale a ausencia de datos ni a conciliación correcta: se informa como error. Para una factura `matched` se dice que concilia bajo las reglas simuladas, sin implicar autorización de pago.

## 7. Incidencias

Única escritura del sistema. Categorías: `reconciliation_discrepancy`, `duplicate_invoice`, `supplier_blocked`. Regla de negocio: **como máximo una incidencia abierta por factura y categoría** (índice único parcial). Una propuesta contiene una sola acción en el MVP.
