# Etapa 1 — Bootstrap + dominio determinista: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Proyecto Python reproducible con datos sintéticos en SQLite y un motor de conciliación determinista que explica por qué una factura no concilia, sin LLM ni red.

**Architecture:** El motor es una función pura del dominio (`reconcile`) que recibe entidades inmutables. Un servicio de aplicación reúne los datos desde un repositorio SQLAlchemy async sobre `business.db` y llama al motor. Las políticas Markdown se indexan en memoria con búsqueda por keywords. Una CLI expone `seed`, `reset-demo` y `reconcile`.

**Tech Stack:** Python 3.12 (uv) · SQLAlchemy 2.1 async + aiosqlite · Pydantic 2 + pydantic-settings · pytest 9 + pytest-asyncio · Ruff.

**Spec:** [AGENTS.md](../../../AGENTS.md), [docs/business.md](../../business.md) (§4–§6), [docs/architecture.md](../../architecture.md) (§2), [docs/testing.md](../../testing.md) (§1–§2), [docs/decisions.md](../../decisions.md) (D03, D17, D21–D25), [docs/roadmap.md](../../roadmap.md) (Etapa 1).

## Global Constraints

- `requires-python = ">=3.12,<3.14"`; Python gestionado por uv (`.python-version` = `3.12`). Nunca usar el Python global (3.14).
- Dependencias de esta etapa, y sólo estas: `pydantic>=2.14,<3`, `pydantic-settings>=2.16,<3`, `sqlalchemy[asyncio]>=2.1,<2.2`, `aiosqlite>=0.22,<1`; dev: `pytest>=9.2,<10`, `pytest-asyncio>=1.5,<2`, `ruff>=0.17,<0.18`. LangChain, LangGraph, Langfuse y FastAPI llegan en etapas posteriores (D23).
- Dinero siempre `Decimal`, nunca `float`; redondeo `ROUND_HALF_UP` a 2 decimales (importes y porcentajes). Cantidades `int`.
- `app/domain/` sólo importa la biblioteca estándar y otros módulos de `app.domain`.
- Identificadores, código, tests y comentarios en inglés; textos visibles para el usuario (CLI, `detail` de discrepancias, políticas) en español.
- Tests offline: sin red, sin claves, SQLite temporales en `tmp_path`. Nunca tocar `var/business.db` desde tests.
- Ruff limpio (`ruff check` y `ruff format --check`) al cerrar cada tarea.
- Commits con mensajes convencionales en inglés, **sin** líneas `Co-Authored-By`, “Generated with” ni ninguna otra atribución. Commit sólo de los archivos de la tarea (`git add -- <paths>`). Rama: la actual (`main`).

## Review Focus

1. **Misma SKU en varias líneas de factura**: se agregan cantidades e importes por SKU antes de comparar; no generan discrepancias falsas. → test en Task 4.
2. **Varias recepciones por OC**: se suman las `confirmed`; `pending` y `rejected` se ignoran y quedan como limitación. → test en Task 4.
3. **Factura en otra moneda**: `insufficient_evidence` con limitación `unsupported_currency:USD`, sin comparar importes. → test en Task 4.
4. **Exactitud de `Decimal` al pasar por SQLite**: `0.10 + 0.20` vuelve como `Decimal("0.30")` y un `float` se rechaza al escribir. → test en Task 6.
5. **Referencia de factura escrita distinto** (`fc 482`, `FC00482`): se encuentra igual; una referencia que coincide con varias facturas se reporta como ambigua, no se elige una. → tests en Task 8 y Task 9.

---

### Task 1: Bootstrap del proyecto y configuración

**Files:**
- Create: `pyproject.toml`, `uv.lock` (generado), `.python-version`, `.gitignore`, `.gitattributes`, `.env.example`, `app/__init__.py`, `app/config.py`
- Test: `tests/unit/test_config.py`

**Interfaces:**
- Produces: `Settings` (campos `business_db_path: Path = Path("var/business.db")`, `data_dir: Path = Path("data")`; lee `.env` y variables de entorno `BUSINESS_DB_PATH`, `DATA_DIR`; `extra="ignore"`), `get_settings() -> Settings` (cacheado con `functools.lru_cache`).

- [x] **Step 1: uv y Python 3.12** (hecho el 2026-12-17)

`uv` 0.13.17 instalado desde PyPI (`pip install --user uv`, ejecutable en `%APPDATA%\Python\Python314\Scripts\uv.exe`, fuera del PATH) y Python 3.12.10 oficial y firmado con `py install 3.12`. Los intérpretes que descarga `uv` quedan bloqueados por el Control de aplicaciones de Windows, por eso `uv` sólo usa intérpretes del sistema.
Expected: `uv python find 3.12` devuelve `...\pythoncore-3.12-64\python.exe`.

- [x] **Step 2: Crear la configuración del repositorio**

- `.python-version`: `3.12`.
- `.gitignore`: `.venv/`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`, `.env`, `var/`.
- `.gitattributes`: `* text=auto eol=lf` y `*.pdf binary`.
- `.env.example`: `BUSINESS_DB_PATH=var/business.db` y `DATA_DIR=data`, con un comentario indicando que las claves de OpenAI y Langfuse se agregan en la etapa 2.
- `pyproject.toml`: `name = "procurement-intelligence-agent"`, `version = "0.1.0"`, sin `build-system` (proyecto no empaquetado). Agregar dependencias con `uv add` / `uv add --dev` usando exactamente los rangos de Global Constraints.
- `[tool.uv]`: `python-preference = "only-system"` (no descargar intérpretes; ver Step 1).
- `[tool.ruff]`: `line-length = 100`, `target-version = "py312"`; `[tool.ruff.lint] select = ["E", "F", "W", "I", "UP", "B", "SIM", "RUF", "ASYNC"]`.
- `[tool.pytest.ini_options]`: `testpaths = ["tests"]`, `pythonpath = ["."]`, `asyncio_mode = "auto"`, `markers = ["eval: real LLM evaluations (opt-in, need credentials)"]`, `addopts = "-m 'not eval' --strict-markers"`.

Run: `uv sync`
Expected: crea `.venv` y `uv.lock` sin errores.

- [x] **Step 3: Write the failing test** `tests/unit/test_config.py`

```python
def test_settings_defaults(monkeypatch):
    monkeypatch.delenv("BUSINESS_DB_PATH", raising=False)
    monkeypatch.delenv("DATA_DIR", raising=False)
    settings = Settings(_env_file=None)
    assert settings.business_db_path == Path("var/business.db")
    assert settings.data_dir == Path("data")

def test_settings_read_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("BUSINESS_DB_PATH", str(tmp_path / "x.db"))
    assert Settings(_env_file=None).business_db_path == tmp_path / "x.db"
```

- [x] **Step 4: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_config.py -v`
Expected: FAIL (`ModuleNotFoundError: app.config`).

- [x] **Step 5: Implement `Settings` y `get_settings()` en `app/config.py`** (pydantic-settings `BaseSettings`, `SettingsConfigDict(env_file=".env", extra="ignore")`).

- [x] **Step 6: Run tests and lint**

Run: `uv run pytest -v ; uv run ruff check . ; uv run ruff format --check .`
Expected: 2 passed; Ruff sin hallazgos.

- [x] **Step 7: Commit**

```bash
git add -- pyproject.toml uv.lock .python-version .gitignore .gitattributes .env.example app tests
git commit -m "chore: bootstrap project with uv, ruff, pytest and settings"
```

---

### Task 2: Helpers de dinero

**Files:**
- Create: `app/domain/__init__.py`, `app/domain/money.py`
- Test: `tests/unit/test_money.py`

**Interfaces:**
- Produces: `CENT = Decimal("0.01")`; `to_money(value: Decimal | int | str) -> Decimal` (cuantiza a 2 decimales `ROUND_HALF_UP`; `float` → `TypeError`; texto inválido → `ValueError`); `percentage(part: Decimal, whole: Decimal) -> Decimal` (`part / whole * 100`, 2 decimales `ROUND_HALF_UP`; `whole == 0` → `ValueError`); `format_ars(amount: Decimal) -> str`.

- [x] **Step 1: Write the failing tests**

```python
def test_to_money_quantizes_half_up():
    assert to_money("600000") == Decimal("600000.00")
    assert to_money(Decimal("1.005")) == Decimal("1.01")
    assert to_money(7) == Decimal("7.00")

def test_to_money_rejects_float_and_garbage():
    with pytest.raises(TypeError):
        to_money(0.1)
    with pytest.raises(ValueError):
        to_money("abc")

def test_percentage():
    assert percentage(Decimal("600000"), Decimal("12000000")) == Decimal("5.00")
    assert percentage(Decimal("1"), Decimal("3")) == Decimal("33.33")
    with pytest.raises(ValueError):
        percentage(Decimal("1"), Decimal("0"))

def test_format_ars():
    assert format_ars(Decimal("12600000")) == "ARS 12.600.000,00"
    assert format_ars(Decimal("-600000.5")) == "ARS -600.000,50"
    assert format_ars(Decimal("0")) == "ARS 0,00"
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_money.py -v`
Expected: FAIL (`ModuleNotFoundError: app.domain.money`).

- [x] **Step 3: Implement las tres funciones en `app/domain/money.py`.** `format_ars` usa punto como separador de miles y coma decimal, sin depender del `locale` del sistema.

- [x] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit/test_money.py -v`
Expected: 4 passed.

- [x] **Step 5: Commit**

```bash
git add -- app/domain tests/unit/test_money.py
git commit -m "feat(domain): add decimal money helpers"
```

---

### Task 3: Entidades del dominio y normalización de números de factura

**Files:**
- Create: `app/domain/entities.py`, `app/domain/invoice_numbers.py`
- Test: `tests/unit/test_entities.py`, `tests/unit/test_invoice_numbers.py`, `tests/unit/test_architecture.py`

**Interfaces:**
- Produces (todas `@dataclass(frozen=True, slots=True)`; enums `StrEnum`):
  - `SupplierStatus {ACTIVE="active", BLOCKED="blocked"}`, `PurchaseOrderStatus {OPEN="open", CLOSED="closed"}`, `InvoiceStatus {RECEIVED="received", BLOCKED="blocked"}`, `ReceiptStatus {CONFIRMED="confirmed", PENDING="pending", REJECTED="rejected"}`.
  - `Supplier(id: int, code: str, name: str, status: SupplierStatus)`
  - `Contract(id: int, supplier_id: int, effective_from: date, effective_to: date | None, pricing_terms: str, policy_ref: str)` con `is_effective_on(day: date) -> bool` (inclusive en ambos extremos; `effective_to=None` = sin vencimiento).
  - `PurchaseOrderLine(sku: str, description: str, quantity: int, unit_price: Decimal)`
  - `PurchaseOrder(id: int, number: str, supplier_id: int, currency: str, status: PurchaseOrderStatus, created_at: date, lines: tuple[PurchaseOrderLine, ...])`
  - `InvoiceLine(sku: str, quantity: int, unit_price: Decimal)`
  - `Invoice(id: int, number: str, supplier_id: int, purchase_order_id: int | None, currency: str, status: InvoiceStatus, issue_date: date, lines: tuple[InvoiceLine, ...])`
  - `GoodsReceiptLine(sku: str, quantity: int)`
  - `GoodsReceipt(id: int, number: str, purchase_order_id: int, status: ReceiptStatus, received_at: date, lines: tuple[GoodsReceiptLine, ...])`
  - `normalize_invoice_number(number: str) -> str` en `invoice_numbers.py`.

- [x] **Step 1: Write the failing tests**

`tests/unit/test_invoice_numbers.py`:

```python
@pytest.mark.parametrize(("raw", "expected"), [
    ("FC-00482", "FC-482"), ("fc 482", "FC-482"), ("FC00482", "FC-482"),
    ("FC-00700", "FC-700"), ("FC 700", "FC-700"), ("FC-0700", "FC-700"),
    ("A-0001-00000123", "A-1-123"), ("A-11-23", "A-11-23"), ("X-000", "X-0"),
])
def test_normalize_invoice_number(raw, expected):
    assert normalize_invoice_number(raw) == expected

@pytest.mark.parametrize("raw", ["", "   ", "--/"])
def test_normalize_rejects_empty(raw):
    with pytest.raises(ValueError):
        normalize_invoice_number(raw)
```

`tests/unit/test_entities.py`: `Contract(..., effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31), ...)` es efectivo el 2026-01-01 y el 2026-12-31, no el 2027-01-01; con `effective_to=None` es efectivo el 2030-01-01; asignar un atributo de una entidad levanta `dataclasses.FrozenInstanceError`.

`tests/unit/test_architecture.py`: recorre `app/domain/*.py` con `ast` y falla si algún `import`/`from` tiene como módulo raíz uno de `{"fastapi", "sqlalchemy", "pydantic", "pydantic_settings", "langchain", "langchain_core", "langchain_openai", "langgraph", "langfuse", "aiosqlite"}` o empieza con `app.` sin ser `app.domain`.

- [x] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit -v`
Expected: FAIL en los tests nuevos (módulos inexistentes); `test_architecture` pasa trivialmente o falla por import, ambos aceptables en este paso.

- [x] **Step 3: Implement las entidades en `app/domain/entities.py`.**

- [x] **Step 4: Implement `normalize_invoice_number`** con este algoritmo (separa letras y dígitos, ignora separadores, quita ceros a la izquierda de cada grupo numérico):

```python
tokens = re.findall(r"[A-Z]+|\d+", number.upper())
if not tokens:
    raise ValueError("El número de factura está vacío.")
return "-".join(str(int(t)) if t.isdigit() else t for t in tokens)
```

- [x] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/unit -v`
Expected: todos pasan.

- [x] **Step 6: Commit**

```bash
git add -- app/domain tests/unit
git commit -m "feat(domain): add procurement entities and invoice number normalization"
```

---

### Task 4: Motor de conciliación (función pura)

**Files:**
- Create: `app/domain/reconciliation.py`
- Test: `tests/unit/test_reconciliation.py`

**Interfaces:**
- Consumes: entidades de Task 3, `to_money`/`percentage` de Task 2, `normalize_invoice_number`.
- Produces:
  - `ReconciliationStatus {MATCHED="matched", DISCREPANT="discrepant", INSUFFICIENT_EVIDENCE="insufficient_evidence"}`
  - `DiscrepancyKind {PRICE_MISMATCH="price_mismatch", QUANTITY_NOT_RECEIVED="quantity_not_received", SKU_NOT_IN_PO="sku_not_in_po", DUPLICATE_INVOICE="duplicate_invoice", SUPPLIER_BLOCKED="supplier_blocked"}`
  - `Discrepancy(kind: DiscrepancyKind, rule: str, detail: str, sku: str | None = None, expected: Decimal | None = None, observed: Decimal | None = None, difference: Decimal | None = None, difference_pct: Decimal | None = None, related_ref: str | None = None)` (frozen)
  - `ReconciliationResult(invoice_number: str, status: ReconciliationStatus, discrepancies: tuple[Discrepancy, ...], evidence_refs: tuple[str, ...], rules_applied: tuple[str, ...], limitations: tuple[str, ...], data_version: str)` (frozen)
  - `reconcile(invoice: Invoice, *, supplier: Supplier, purchase_order: PurchaseOrder | None, receipts: Sequence[GoodsReceipt], supplier_invoices: Sequence[Invoice]) -> ReconciliationResult`

**Reglas (decididas; los tests las fijan):**

1. Evidencia base: `invoice:{invoice.number}`, `supplier:{supplier.code}`.
2. Limitaciones **bloqueantes** (status `insufficient_evidence`, sin chequeos por línea): `unsupported_currency:{currency}` si la factura no es `ARS`; `missing_purchase_order` si `purchase_order is None`; `purchase_order_supplier_mismatch` si la OC es de otro proveedor. Los chequeos 3 y 4 se hacen igual.
3. Proveedor `blocked` → `SUPPLIER_BLOCKED`, regla `POL-003`.
4. Duplicadas: cada otra factura de `supplier_invoices` con `id` distinto, mismo `supplier_id` y mismo número normalizado → `DUPLICATE_INVOICE`, regla `POL-003`, `related_ref=f"invoice:{other.number}"` (también se agrega a la evidencia).
5. Con OC válida: evidencia `po:{number}`. Recepciones de esa OC: las `confirmed` suman cantidades por SKU y agregan evidencia `receipt:{number}`; las demás agregan la limitación no bloqueante `ignored_receipt:{number}:{status}`. Factura agregada por SKU (suma de cantidades y de `quantity * unit_price`). Por cada SKU facturado, en orden alfabético:
   - No está en la OC → `SKU_NOT_IN_PO`, regla `POL-002`, y no se hacen los demás chequeos de esa SKU.
   - Precio: `observed = to_money(importe_facturado / cantidad_facturada)`, `expected = precio de la OC`; si difieren → `PRICE_MISMATCH`, regla `POL-002`, `difference = to_money(importe_facturado - expected * cantidad_facturada)`, `difference_pct = percentage(difference, expected * cantidad_facturada)`.
   - Cantidad: si facturada > recibida confirmada → `QUANTITY_NOT_RECEIVED`, regla `POL-002`, `expected = recibida`, `observed = facturada`, `difference = facturada - recibida` (todo como `Decimal`, sin porcentaje).
6. Orden de `discrepancies`: proveedor bloqueado, duplicadas (por número), luego las de línea. `rules_applied`: `("POL-001", "POL-002", "POL-003")` si hubo OC válida, si no `("POL-001", "POL-003")`.
7. `status`: `insufficient_evidence` si hay limitación bloqueante; si no, `discrepant` si hay discrepancias; si no, `matched`.
8. `detail`: frase corta en español con los valores formateados con `format_ars` cuando son importes.
9. `data_version`: SHA-256 hex de `json.dumps({"invoice": asdict(invoice), "supplier_status": supplier.status, "purchase_order": asdict(purchase_order) if purchase_order else None, "receipts": [asdict(r) for r in receipts]}, sort_keys=True, default=str, separators=(",", ":"))`.

- [x] **Step 1: Write the failing tests** (factories locales `make_invoice`, `make_po`, `make_receipt`, `make_supplier` en el archivo de test)

```python
def test_fc00482_price_and_quantity():
    # OC-1001: NB-14 20 x 600000.00; REC-2001 confirmed 18; factura 20 x 630000.00
    result = reconcile(invoice, supplier=active, purchase_order=po, receipts=[rec], supplier_invoices=[invoice])
    assert result.status is ReconciliationStatus.DISCREPANT
    price, qty = result.discrepancies
    assert (price.kind, price.expected, price.observed) == (DiscrepancyKind.PRICE_MISMATCH, Decimal("600000.00"), Decimal("630000.00"))
    assert (price.difference, price.difference_pct) == (Decimal("600000.00"), Decimal("5.00"))
    assert (qty.kind, qty.expected, qty.observed, qty.difference) == (DiscrepancyKind.QUANTITY_NOT_RECEIVED, Decimal(18), Decimal(20), Decimal(2))
    assert {"invoice:FC-00482", "po:OC-1001", "receipt:REC-2001", "supplier:SUP-001"} <= set(result.evidence_refs)
```

Resto de tests (un test por caso, mismas factories):
- `test_matching_invoice_is_matched`: sin discrepancias, `status MATCHED`, `limitations == ()`.
- `test_pending_and_rejected_receipts_are_ignored`: OC 30 u.; REC confirmed 20, REC pending 10, REC rejected 5 → una `QUANTITY_NOT_RECEIVED` con `difference == Decimal(10)`; `limitations` contiene `ignored_receipt:REC-2004:pending` y la del rechazado.
- `test_confirmed_receipts_accumulate`: dos recepciones confirmadas de 10 y 10 contra 20 facturadas → `MATCHED`.
- `test_same_sku_lines_are_aggregated`: dos líneas `NB-14` 10 × 600000.00 contra OC 20 × 600000.00 recibidas 20 → `MATCHED`.
- `test_duplicate_detected_excluding_self_and_other_suppliers`: `FC 700` del mismo proveedor con `FC-00700` → una `DUPLICATE_INVOICE` con `related_ref == "invoice:FC-00700"`; `FC-0700` de otro proveedor no cuenta; con `supplier_invoices=[invoice]` no hay duplicada.
- `test_blocked_supplier_is_discrepant`: única discrepancia `SUPPLIER_BLOCKED`.
- `test_missing_purchase_order_is_insufficient`: `limitations == ("missing_purchase_order",)`, sin discrepancias de línea, `rules_applied == ("POL-001", "POL-003")`.
- `test_purchase_order_from_other_supplier_is_insufficient`: limitación `purchase_order_supplier_mismatch`.
- `test_foreign_currency_is_insufficient`: factura `USD` → limitación `unsupported_currency:USD`, sin `PRICE_MISMATCH`.
- `test_sku_not_in_purchase_order`: línea `FW-01` ausente en la OC → `SKU_NOT_IN_PO` con `sku == "FW-01"`.
- `test_data_version_is_stable_and_sensitive`: mismo input → mismo hash (64 caracteres hex); cambiar la cantidad de una recepción → hash distinto.

- [x] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_reconciliation.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [x] **Step 3: Implement `reconcile` y los tipos en `app/domain/reconciliation.py`** siguiendo las reglas 1–9. Funciones privadas chicas por regla (`_supplier_checks`, `_duplicate_checks`, `_line_checks`, `_data_version`).

- [x] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/unit -v`
Expected: todos pasan (incluido `test_architecture`).

- [x] **Step 5: Commit**

```bash
git add -- app/domain/reconciliation.py tests/unit/test_reconciliation.py
git commit -m "feat(domain): add deterministic three-way reconciliation engine"
```

---

### Task 5: Políticas ficticias y búsqueda por keywords

**Files:**
- Create: `data/policies/POL-001.md`, `data/policies/POL-002.md`, `data/policies/POL-003.md`, `data/policies/POL-004.md`, `app/infrastructure/__init__.py`, `app/infrastructure/policy_store.py`
- Test: `tests/unit/test_policy_store.py`

**Interfaces:**
- Produces:
  - `PolicyFragment(ref: str, policy_id: str, policy_title: str, section_title: str, text: str)` (frozen; `ref` = `"POL-002#2"`)
  - `PolicyMatch(fragment: PolicyFragment, score: int)` (frozen)
  - `PolicyStore(fragments: Sequence[PolicyFragment])` con `from_directory(directory: Path) -> PolicyStore` (classmethod), `search(query: str, limit: int = 3) -> list[PolicyMatch]`, `get(ref: str) -> PolicyFragment | None`.

**Formato de cada política:** primera línea `# POL-00N — <Título>`; secciones `## <n>. <Título de sección>`; el nombre del archivo coincide con el ID (si no, `ValueError` al cargar). Contenido en español, ficticio, coherente con [business.md](../../business.md) §5, con al menos 2 secciones por política. POL-002 incluye secciones sobre cantidad facturada vs. recepciones confirmadas y sobre tolerancia de precio cero; POL-003 sobre facturas duplicadas y proveedor bloqueado; POL-004 sobre aprobación de escrituras y lo que el agente no puede hacer.

**Búsqueda (decidida):** normalizar a minúsculas sin tildes (`unicodedata` NFKD sin marcas combinantes); tokens `[a-z0-9]+`; descartar stopwords `{"a", "al", "con", "de", "del", "el", "en", "es", "la", "las", "lo", "los", "o", "para", "por", "que", "se", "su", "un", "una", "y"}`. Puntaje por fragmento = Σ por token único de la consulta (2 × apariciones en `section_title` + 1 × apariciones en `text`). Devolver puntaje > 0, ordenado por `(-score, ref)`, cortado en `limit`. `limit` fuera de 1..10 → `ValueError`. No se llama “semántica” ni “vectorial”.

- [x] **Step 1: Write the failing tests**

```python
@pytest.fixture
def store():
    return PolicyStore.from_directory(Path("data/policies"))

def test_loads_four_policies_with_sections(store):
    ids = {f.policy_id for f in store.fragments}
    assert ids == {"POL-001", "POL-002", "POL-003", "POL-004"}
    assert all(sum(f.policy_id == pid for f in store.fragments) >= 2 for pid in ids)

def test_search_ranks_matching_policy_first(store):
    assert store.search("cantidad recibida")[0].fragment.policy_id == "POL-002"
    assert store.search("factura duplicada")[0].fragment.policy_id == "POL-003"

def test_search_ignores_accents(store):
    assert store.search("recepción")[0].fragment.ref == store.search("recepcion")[0].fragment.ref

def test_search_without_matches(store):
    assert store.search("") == []
    assert store.search("de la y") == []
    assert store.search("xyzzy") == []

def test_search_limit_bounds(store):
    assert len(store.search("factura", limit=2)) <= 2
    with pytest.raises(ValueError):
        store.search("factura", limit=0)

def test_get_by_ref(store):
    assert store.get("POL-004#1").policy_id == "POL-004"
    assert store.get("POL-999#1") is None
```

Además: un directorio temporal con `POL-009.md` cuyo encabezado dice `# POL-001 — X` → `from_directory` levanta `ValueError`.

- [x] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/unit/test_policy_store.py -v`
Expected: FAIL.

- [x] **Step 3: Escribir las 4 políticas Markdown.**

- [x] **Step 4: Implement `PolicyStore` en `app/infrastructure/policy_store.py`.**

- [x] **Step 5: Run test to verify it passes**

Run: `uv run pytest tests/unit/test_policy_store.py -v`
Expected: todos pasan.

- [x] **Step 6: Commit**

```bash
git add -- data/policies app/infrastructure tests/unit/test_policy_store.py
git commit -m "feat: add fictional policies and keyword policy search"
```

---

### Task 6: Capa de base de datos (ORM, tipos y sesión)

**Files:**
- Create: `app/infrastructure/db/__init__.py`, `app/infrastructure/db/types.py`, `app/infrastructure/db/models.py`, `app/infrastructure/db/session.py`
- Test: `tests/conftest.py`, `tests/integration/test_db.py`

**Interfaces:**
- Produces:
  - `DecimalText(TypeDecorator[Decimal])`: `impl = String`, `cache_ok = True`; escribe `str(value)`, lee `Decimal(text)`; un `float` al escribir → `TypeError` (D21).
  - `Base(DeclarativeBase)` y modelos ORM `SupplierRow`, `ContractRow`, `PurchaseOrderRow`, `PurchaseOrderLineRow`, `InvoiceRow`, `InvoiceLineRow`, `GoodsReceiptRow`, `GoodsReceiptLineRow` sobre las tablas `suppliers`, `contracts`, `purchase_orders`, `purchase_order_lines`, `invoices`, `invoice_lines`, `goods_receipts`, `goods_receipt_lines`. Columnas según [business.md](../../business.md) §4, más `invoices.normalized_number` (indexada). Únicos: `suppliers.code`, `purchase_orders.number`, `goods_receipts.number`, `(purchase_order_lines.order_id, sku)`. `invoices.number` **no** es único. Montos con `DecimalText`, cantidades `Integer`, fechas `Date`, estados `String`. Líneas como `relationship(..., lazy="selectin", cascade="all, delete-orphan")`.
  - `create_engine(db_path: Path) -> AsyncEngine` (crea el directorio padre; URL `sqlite+aiosqlite:///{db_path}`; listener `connect` en `engine.sync_engine` que ejecuta `PRAGMA foreign_keys=ON`).
  - `create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]` (`expire_on_commit=False`).
  - `create_schema(engine: AsyncEngine) -> None` y `drop_schema(engine: AsyncEngine) -> None` (async; `metadata.create_all` / `drop_all`, D22).
  - Fixtures en `tests/conftest.py`: `engine` (base en `tmp_path / "business.db"`, `create_schema`, `dispose` al final) y `session_factory`.

- [x] **Step 1: Write the failing tests** `tests/integration/test_db.py`

```python
async def test_decimal_roundtrip_is_exact(session_factory):
    # insertar proveedor + OC + línea con unit_price = Decimal("0.10") + Decimal("0.20")
    ...
    assert line.unit_price == Decimal("0.30") and isinstance(line.unit_price, Decimal)
    raw = (await session.execute(text("SELECT unit_price FROM purchase_order_lines"))).scalar_one()
    assert raw == "0.30"

async def test_float_amount_is_rejected(session_factory):
    # unit_price=0.3 (float) al hacer flush
    with pytest.raises(StatementError):
        await session.flush()

async def test_foreign_keys_are_enforced(session_factory):
    # InvoiceLineRow con invoice_id inexistente
    with pytest.raises(IntegrityError):
        await session.flush()

async def test_create_schema_is_idempotent(engine):
    await create_schema(engine)
    await create_schema(engine)
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/integration/test_db.py -v`
Expected: FAIL (módulos inexistentes).

- [x] **Step 3: Implement `types.py`, `models.py`, `session.py` y las fixtures de `tests/conftest.py`.**

- [x] **Step 4: Run test to verify it passes**

Run: `uv run pytest -v`
Expected: todos pasan.

- [x] **Step 5: Commit**

```bash
git add -- app/infrastructure/db tests/conftest.py tests/integration/test_db.py
git commit -m "feat(db): add SQLite schema with exact decimal storage"
```

---

### Task 7: Fixtures sintéticas, seed idempotente y reset de demo

**Files:**
- Create: `data/fixtures/suppliers.json`, `data/fixtures/contracts.json`, `data/fixtures/purchase_orders.json`, `data/fixtures/invoices.json`, `data/fixtures/goods_receipts.json`, `app/infrastructure/seed.py`
- Modify: `tests/conftest.py` (fixture `seeded_session_factory`)
- Test: `tests/integration/test_seed.py`

**Interfaces:**
- Consumes: modelos y `create_schema`/`drop_schema` de Task 6, `normalize_invoice_number` de Task 3.
- Produces:
  - `SeedReport(counts: dict[str, int])` (frozen; claves = nombres de tabla, valores = filas tras el seed).
  - `seed_database(session_factory: async_sessionmaker[AsyncSession], fixtures_dir: Path) -> SeedReport` (async).
  - `reset_demo(engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession], fixtures_dir: Path) -> SeedReport` (async: `drop_schema`, `create_schema`, `seed_database`).
  - Fixture `seeded_session_factory` (base temporal con `seed_database(..., Path("data/fixtures"))`).

**Seed (decidido):** validar cada archivo con modelos Pydantic internos de `seed.py`; los importes vienen como strings JSON y un número JSON en un campo de importe es error de validación. En una sola transacción: `session.merge` de cada fila padre por `id`; para cada padre sembrado, borrar sus líneas y reinsertarlas desde la fixture (las líneas no tienen ID estable). Calcular `normalized_number` de cada factura. Idempotente: correrlo dos veces deja los mismos datos.

**Dataset (fijo; los tests de Task 8 y 9 dependen de estos valores).** Todas las OC en `ARS`, `open`, creadas en octubre de 2026; facturas de noviembre de 2026.

| Proveedor | Código | Nombre | Estado | Contrato |
|---|---|---|---|---|
| 1 | SUP-001 | Equipos del Sur S.A. | active | 2026-01-01 → 2026-12-31; `pricing_terms`: “Precio unitario fijo según la orden de compra. Cualquier ajuste requiere adenda firmada por ambas partes.” |
| 2 | SUP-002 | Papelera Austral S.R.L. | active | 2026-01-01 → 2026-12-31 |
| 3 | SUP-003 | Servicios Andinos S.A. | blocked | 2026-01-01 → 2026-12-31 |
| 4 | SUP-004 | Mobiliario Patagónico S.A. | active | 2025-01-01 → 2025-12-31 (vencido) |
| 5 | SUP-005 | Redes Cordilleranas S.A. | active | 2026-01-01 → 2026-12-31 |

Todos los contratos con `policy_ref = "POL-002"`; textos de los otros contratos a criterio, en español.

| OC | Proveedor | Líneas (SKU cantidad × precio) | Recepciones |
|---|---|---|---|
| OC-1001 | SUP-001 | NB-14 20 × 600000.00 | REC-2001 confirmed NB-14 18 |
| OC-1002 | SUP-001 | MON-24 10 × 150000.00 | REC-2002 confirmed MON-24 10 |
| OC-1003 | SUP-005 | SW-48 30 × 200000.00 | REC-2003 confirmed SW-48 20; REC-2004 pending SW-48 10 |
| OC-1004 | SUP-002 | PAP-A4 5 × 8000.00 | REC-2005 confirmed PAP-A4 5 |
| OC-1005 | SUP-003 | SRV-MNT 1 × 450000.00 | REC-2006 confirmed SRV-MNT 1 |
| OC-1006 | SUP-004 | SIL-ERG 12 × 180000.00 | REC-2007 confirmed SIL-ERG 12 |
| OC-1007 | SUP-004 | ESC-160 8 × 220000.00 | REC-2008 confirmed ESC-160 8 |
| OC-1008 | SUP-005 | AP-WIFI 6 × 95000.00; CAB-CAT6 10 × 120000.00 | REC-2009 confirmed AP-WIFI 6, CAB-CAT6 10 |
| OC-1009 | SUP-005 | RTR-01 2 × 900000.00 | REC-2010 confirmed RTR-01 2 |
| OC-1010 | SUP-001 | una línea, cantidad par, a criterio | REC-2011 confirmed, cantidad total |
| OC-1011 | SUP-002 | una línea, cantidad par, a criterio | REC-2012 confirmed, cantidad total |
| OC-1012 | SUP-004 | una línea, cantidad par, a criterio | REC-2013 confirmed, cantidad total |
| OC-1013 | SUP-001 | una línea, cantidad par, a criterio | REC-2014 confirmed, cantidad total |
| OC-1014 | SUP-002 | una línea, cantidad par, a criterio | REC-2015 confirmed, cantidad total |
| OC-1015 | SUP-004 | una línea, a criterio | ninguna |

| Factura | Proveedor | OC | Estado | Líneas | Escenario |
|---|---|---|---|---|---|
| FC-00482 | SUP-001 | OC-1001 | blocked | NB-14 20 × 630000.00 | Importe + recepción parcial |
| FC-00510 | SUP-001 | OC-1002 | received | MON-24 10 × 150000.00 | Correcta |
| FC-00511 | SUP-005 | OC-1003 | blocked | SW-48 30 × 200000.00 | Recepción pendiente |
| FC-00700 | SUP-002 | OC-1004 | received | PAP-A4 5 × 8000.00 | Original de la duplicada |
| FC 700 | SUP-002 | OC-1004 | blocked | PAP-A4 5 × 8000.00 | Duplicada |
| FC-00820 | SUP-003 | OC-1005 | blocked | SRV-MNT 1 × 450000.00 | Proveedor bloqueado |
| FC-00905 | SUP-004 | — | blocked | SIL-ERG 12 × 180000.00 | OC faltante (SUP-004 tiene 4 OC abiertas: no se infiere cuál) |
| FC-0700 | SUP-004 | OC-1007 | received | ESC-160 8 × 220000.00 | Mismo número normalizado, otro proveedor |
| FC-00930 | SUP-005 | OC-1008 | received | AP-WIFI 6 × 95000.00; CAB-CAT6 10 × 120000.00 | Correcta multilínea |
| FC-00931 | SUP-005 | OC-1009 | blocked | RTR-01 2 × 900000.00; FW-01 1 × 1500000.00 | SKU fuera de la OC |
| FC-01001 … FC-01010 | según su OC | OC-1010 … OC-1014, dos facturas por OC | received | cada una por la mitad de la cantidad de su OC, al precio de la OC | Correctas (relleno) |

Totales: 5 proveedores, 5 contratos, 15 OC, 20 facturas, 15 recepciones. IDs enteros estables (proveedor 1–5, OC 1001–1015, factura 1–20, recepción 2001–2015, contrato 1–5).

- [x] **Step 1: Write the failing tests** `tests/integration/test_seed.py`

```python
EXPECTED = {"suppliers": 5, "contracts": 5, "purchase_orders": 15, "invoices": 20, "goods_receipts": 15}

async def test_seed_loads_expected_counts(session_factory):
    report = await seed_database(session_factory, FIXTURES)
    assert {k: report.counts[k] for k in EXPECTED} == EXPECTED
    assert report.counts["invoice_lines"] > 0 and report.counts["goods_receipt_lines"] > 0

async def test_seed_is_idempotent(session_factory):
    first = await seed_database(session_factory, FIXTURES)
    second = await seed_database(session_factory, FIXTURES)
    assert first == second
    # FC-00482 sigue con 1 línea: NB-14, 20, Decimal("630000.00")

async def test_reset_demo_restores_fixture_values(engine, session_factory):
    await seed_database(session_factory, FIXTURES)
    # cambiar el precio de la línea de FC-00482 a Decimal("1.00") y commitear
    await reset_demo(engine, session_factory, FIXTURES)
    # el precio vuelve a Decimal("630000.00")

async def test_numeric_amount_in_fixture_is_rejected(session_factory, tmp_path):
    # copiar las fixtures a tmp_path y reemplazar un unit_price por el número JSON 630000.0
    with pytest.raises(ValidationError):
        await seed_database(session_factory, tmp_path)
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/integration/test_seed.py -v`
Expected: FAIL.

- [x] **Step 3: Escribir las 5 fixtures JSON** según las tablas.

- [x] **Step 4: Implement `seed_database`, `reset_demo`, `SeedReport` y la fixture `seeded_session_factory`.**

- [x] **Step 5: Run test to verify it passes**

Run: `uv run pytest -v`
Expected: todos pasan.

- [x] **Step 6: Commit**

```bash
git add -- data/fixtures app/infrastructure/seed.py tests/conftest.py tests/integration/test_seed.py
git commit -m "feat: add synthetic procurement fixtures with idempotent seed"
```

---

### Task 8: Repositorio del ERP simulado

**Files:**
- Create: `app/infrastructure/db/erp_repository.py`
- Test: `tests/integration/test_erp_repository.py`

**Interfaces:**
- Consumes: modelos ORM (Task 6), entidades y `normalize_invoice_number` (Task 3), `seeded_session_factory` (Task 7).
- Produces: `SqlErpRepository(session_factory: async_sessionmaker[AsyncSession])` con métodos async que devuelven **entidades del dominio** (nunca filas ORM):
  - `find_invoices_by_reference(reference: str) -> list[Invoice]`: si hay facturas con `number == reference.strip()` (igualdad exacta), devuelve ésas; si no, las de igual `normalized_number`; orden por `number`. Referencia sin letras ni dígitos → `[]`.
  - `search_invoices(*, supplier_code: str | None = None, status: InvoiceStatus | None = None, limit: int = 10) -> list[Invoice]`: `limit` fuera de 1..50 → `ValueError`; orden `issue_date` desc, luego `number`.
  - `list_supplier_invoices(supplier_id: int) -> list[Invoice]`
  - `get_purchase_order(order_id: int) -> PurchaseOrder | None`, `get_purchase_order_by_number(number: str) -> PurchaseOrder | None`, `list_open_purchase_orders(supplier_id: int) -> list[PurchaseOrder]` (orden por `number`)
  - `get_receipts_for_order(order_id: int) -> list[GoodsReceipt]` (todas, orden `received_at`, `number`)
  - `get_supplier(supplier_id: int) -> Supplier | None`, `get_supplier_by_code(code: str) -> Supplier | None`
  - `get_contract(supplier_id: int, on: date) -> Contract | None` (el contrato efectivo en esa fecha)

- [x] **Step 1: Write the failing tests**

```python
async def test_find_by_exact_number(repo):
    [inv] = await repo.find_invoices_by_reference("FC-00482")
    assert inv.lines == (InvoiceLine("NB-14", 20, Decimal("630000.00")),)

@pytest.mark.parametrize("ref", ["fc 482", "FC00482", " FC-482 "])
async def test_find_by_differently_written_reference(repo, ref):
    assert [i.number for i in await repo.find_invoices_by_reference(ref)] == ["FC-00482"]

async def test_find_ambiguous_and_missing(repo):
    assert [i.number for i in await repo.find_invoices_by_reference("FC700")] == ["FC 700", "FC-00700", "FC-0700"]
    assert [i.number for i in await repo.find_invoices_by_reference("FC-0700")] == ["FC-0700"]
    assert await repo.find_invoices_by_reference("FC-99999") == []
    assert await repo.find_invoices_by_reference("--") == []

async def test_search_invoices(repo):
    assert {i.number for i in await repo.search_invoices(supplier_code="SUP-005")} == {"FC-00511", "FC-00930", "FC-00931"}
    assert {i.number for i in await repo.search_invoices(status=InvoiceStatus.BLOCKED)} == {"FC-00482", "FC-00511", "FC 700", "FC-00820", "FC-00905", "FC-00931"}
    assert len(await repo.search_invoices(limit=2)) == 2
    with pytest.raises(ValueError):
        await repo.search_invoices(limit=0)

async def test_orders_receipts_suppliers_contracts(repo):
    assert [r.status for r in await repo.get_receipts_for_order(1003)] == [ReceiptStatus.CONFIRMED, ReceiptStatus.PENDING]
    assert [o.number for o in await repo.list_open_purchase_orders(4)] == ["OC-1006", "OC-1007", "OC-1012", "OC-1015"]
    assert (await repo.get_supplier_by_code("SUP-003")).status is SupplierStatus.BLOCKED
    assert await repo.get_contract(4, date(2026, 12, 17)) is None
    assert (await repo.get_contract(1, date(2026, 12, 17))).supplier_id == 1
    assert await repo.get_purchase_order(9999) is None
```

Fixture `repo` = `SqlErpRepository(seeded_session_factory)`.

- [x] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/integration/test_erp_repository.py -v`
Expected: FAIL.

- [x] **Step 3: Implement `SqlErpRepository`** con funciones privadas de mapeo ORM → dominio (`_to_invoice`, `_to_purchase_order`, …) en el mismo módulo.

- [x] **Step 4: Run test to verify it passes**

Run: `uv run pytest -v`
Expected: todos pasan.

- [x] **Step 5: Commit**

```bash
git add -- app/infrastructure/db/erp_repository.py tests/integration/test_erp_repository.py
git commit -m "feat(db): add simulated ERP repository returning domain entities"
```

---

### Task 9: Servicio de conciliación

**Files:**
- Create: `app/domain/errors.py`, `app/application/__init__.py`, `app/application/reconciliation_service.py`
- Test: `tests/integration/test_reconciliation_service.py`

**Interfaces:**
- Consumes: `SqlErpRepository` (Task 8), `reconcile` (Task 4).
- Produces:
  - `DomainError(Exception)`; `InvoiceNotFoundError(DomainError)` con atributo `reference: str`; `AmbiguousInvoiceReferenceError(DomainError)` con `reference: str` y `candidates: tuple[str, ...]` (números de factura). Mensajes en español.
  - `ReconciliationService(erp: SqlErpRepository)` con `async reconcile_invoice(reference: str) -> ReconciliationResult`: 0 facturas → `InvoiceNotFoundError`; más de una → `AmbiguousInvoiceReferenceError`; si no, reúne proveedor, OC (si tiene), recepciones de la OC y facturas del proveedor, y llama a `reconcile`. Un proveedor u OC referenciados que no existen son un error de integridad: `LookupError`, nunca un resultado “matched”.

- [x] **Step 1: Write the failing tests** (fixture `service` sobre `seeded_session_factory`)

```python
async def test_fc00482_stage_acceptance(service):
    result = await service.reconcile_invoice("FC-00482")
    assert result.status is ReconciliationStatus.DISCREPANT
    price = next(d for d in result.discrepancies if d.kind is DiscrepancyKind.PRICE_MISMATCH)
    qty = next(d for d in result.discrepancies if d.kind is DiscrepancyKind.QUANTITY_NOT_RECEIVED)
    assert (price.difference, price.difference_pct) == (Decimal("600000.00"), Decimal("5.00"))
    assert qty.difference == Decimal(2)

@pytest.mark.parametrize(("ref", "status", "kinds", "limitation"), [
    ("FC-00510", "matched", [], None),
    ("FC-00511", "discrepant", ["quantity_not_received"], "ignored_receipt:REC-2004:pending"),
    ("FC 700", "discrepant", ["duplicate_invoice"], None),
    ("FC-00820", "discrepant", ["supplier_blocked"], None),
    ("FC-00905", "insufficient_evidence", [], "missing_purchase_order"),
    ("FC-00930", "matched", [], None),
    ("FC-00931", "discrepant", ["sku_not_in_po"], None),
])
async def test_seeded_scenarios(service, ref, status, kinds, limitation): ...

async def test_duplicate_points_to_same_supplier_only(service):
    result = await service.reconcile_invoice("FC 700")
    assert [d.related_ref for d in result.discrepancies] == ["invoice:FC-00700"]

@pytest.mark.parametrize("ref", [f"FC-{n:05d}" for n in range(1001, 1011)])
async def test_filler_invoices_match(service, ref):
    assert (await service.reconcile_invoice(ref)).status is ReconciliationStatus.MATCHED

async def test_not_found_and_ambiguous(service):
    with pytest.raises(InvoiceNotFoundError):
        await service.reconcile_invoice("FC-99999")
    with pytest.raises(AmbiguousInvoiceReferenceError) as exc:
        await service.reconcile_invoice("FC700")
    assert exc.value.candidates == ("FC 700", "FC-00700", "FC-0700")
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/integration/test_reconciliation_service.py -v`
Expected: FAIL.

- [x] **Step 3: Implement errores y `ReconciliationService`.**

- [x] **Step 4: Run test to verify it passes**

Run: `uv run pytest -v`
Expected: todos pasan.

- [x] **Step 5: Commit**

```bash
git add -- app/domain/errors.py app/application tests/integration/test_reconciliation_service.py
git commit -m "feat(application): add reconciliation service over the simulated ERP"
```

---

### Task 10: CLI y cierre de etapa

**Files:**
- Create: `app/cli.py`
- Modify: `docs/roadmap.md` (etapa 1 → terminada, etapa 2 → siguiente)
- Test: `tests/integration/test_cli.py`

**Interfaces:**
- Consumes: `Settings` (Task 1), `create_engine`/`create_session_factory`/`create_schema` (Task 6), `seed_database`/`reset_demo` (Task 7), `SqlErpRepository` (Task 8), `ReconciliationService` y errores (Task 9).
- Produces: `main(argv: Sequence[str] | None = None) -> int` con `argparse` y subcomandos:
  - `seed` → crea el esquema si falta, siembra desde `settings.data_dir / "fixtures"`, imprime `Seed completado: suppliers=5, contracts=5, ...`; devuelve 0.
  - `reset-demo [--yes]` → sin `--yes` imprime `Esto borra la base de demo. Repetí con --yes para confirmar.` y devuelve 2 sin tocar nada; con `--yes` resetea y devuelve 0.
  - `reconcile <reference>` → imprime el `ReconciliationResult` como JSON indentado (`dataclasses.asdict`, `default=str`, `ensure_ascii=False`) y devuelve 0; `InvoiceNotFoundError`/`AmbiguousInvoiceReferenceError` → mensaje en español por stderr y devuelve 1.
  - `Settings()` se instancia dentro de `main` (no `get_settings()`), para que los tests controlen el entorno. `if __name__ == "__main__": raise SystemExit(main())`.

- [x] **Step 1: Write the failing tests** (fixture local `env` que hace `monkeypatch.setenv("BUSINESS_DB_PATH", str(tmp_path / "demo.db"))` y `monkeypatch.setenv("DATA_DIR", "data")`)

```python
def test_seed_twice(env, capsys):
    assert main(["seed"]) == 0
    assert main(["seed"]) == 0
    assert "suppliers=5" in capsys.readouterr().out

def test_reset_requires_confirmation(env, capsys):
    assert main(["reset-demo"]) == 2
    assert main(["reset-demo", "--yes"]) == 0

def test_reconcile_prints_json(env, capsys):
    main(["seed"])
    capsys.readouterr()
    assert main(["reconcile", "FC-00482"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "discrepant"

def test_reconcile_unknown_invoice(env, capsys):
    main(["seed"])
    assert main(["reconcile", "FC-99999"]) == 1
    assert "FC-99999" in capsys.readouterr().err
```

- [x] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/integration/test_cli.py -v`
Expected: FAIL.

- [x] **Step 3: Implement `app/cli.py`.** Cada subcomando corre su corrutina con `asyncio.run` y hace `engine.dispose()` al terminar.

- [x] **Step 4: Run the full verification**

Run: `uv run ruff check . ; uv run ruff format --check . ; uv run pytest -v`
Expected: Ruff sin hallazgos; todos los tests pasan (anotar el número real).

- [x] **Step 5: Verificación manual sobre la base de demo**

Run: `uv run python -m app.cli seed` y luego `uv run python -m app.cli reconcile FC-00482`
Expected: `var/business.db` creado; JSON con `"status": "discrepant"`, una discrepancia `price_mismatch` con `"difference": "600000.00"` y `"difference_pct": "5.00"`, y una `quantity_not_received` con `"difference": "2"`.

- [x] **Step 6: Actualizar `docs/roadmap.md`** (etapa 1 terminada con la fecha real, etapa 2 siguiente).

- [x] **Step 7: Commit**

```bash
git add -- app/cli.py tests/integration/test_cli.py docs/roadmap.md
git commit -m "feat: add CLI for seed, demo reset and reconciliation"
```

- [x] **Step 8: Resumen de cierre de etapa** (según AGENTS.md): cambios, decisiones nuevas (agregarlas a `docs/decisions.md` si las hubo), archivos, comandos ejecutados con su salida real, riesgos y pendientes. Esperar confirmación antes de la etapa 2.
