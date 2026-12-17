// Shared helpers for the web interface. Every API/LLM/user string is rendered with
// textContent / createTextNode through `h`; markup is never built from data (D58).

const API = "/api/v1";

export const LABELS = {
  reconciliation: {
    matched: "Conciliada",
    discrepant: "Con diferencias",
    insufficient_evidence: "Evidencia insuficiente",
  },
  discrepancy: {
    price_mismatch: "Diferencia de precio",
    quantity_not_received: "Cantidad no recibida",
    sku_not_in_po: "SKU fuera de la OC",
    duplicate_invoice: "Factura duplicada",
    supplier_blocked: "Proveedor bloqueado",
  },
  category: {
    reconciliation_discrepancy: "Discrepancia de conciliación",
    duplicate_invoice: "Factura duplicada",
    supplier_blocked: "Proveedor bloqueado",
  },
  status: {
    running: "En curso",
    waiting_for_input: "Esperando aclaración",
    waiting_for_approval: "Esperando aprobación",
    completed: "Completado",
    failed: "Falló",
    cancelled: "Cancelado",
  },
  outcome: {
    answer: "Respuesta",
    needs_input: "Requiere aclaración",
    proposed_action: "Acción propuesta",
    unable_to_complete: "No se pudo completar",
    action_executed: "Incidencia registrada",
    cancelled: "Cancelado",
  },
};

export const label = (group, key) => LABELS[group][key] ?? String(key ?? "—");

// ---- DOM ---------------------------------------------------------------------------------

/** Create an element. attrs: `class`, `on<Event>` functions, booleans, everything else as attribute. */
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs ?? {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on") && typeof value === "function") {
      el.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (key === "class") {
      el.className = value;
    } else {
      el.setAttribute(key, value === true ? "" : String(value));
    }
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

export function replace(el, ...children) {
  el.replaceChildren();
  append(el, children);
}

export const $ = (selector, root = document) => root.querySelector(selector);

// ---- Formatting --------------------------------------------------------------------------

/** Format a decimal string with es-AR grouping and `digits` decimals, without float math. */
export function formatDecimal(value, digits = 2) {
  if (value === null || value === undefined || value === "") return "—";
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(value).trim());
  if (!match) return String(value);
  const [, sign, whole, fraction = ""] = match;
  let scaled = BigInt(whole + fraction.padEnd(digits, "0").slice(0, Math.max(fraction.length, digits)));
  const extra = Math.max(fraction.length - digits, 0);
  if (extra > 0) {
    const divisor = 10n ** BigInt(extra);
    scaled = (scaled + divisor / 2n) / divisor; // round half up on the magnitude
  }
  const text = scaled.toString().padStart(digits + 1, "0");
  const integer = text.slice(0, text.length - digits).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const decimals = digits ? "," + text.slice(text.length - digits) : "";
  const negative = sign && scaled !== 0n ? "-" : "";
  return negative + integer + decimals;
}

export const formatMoney = (value, currency = "ARS") =>
  value === null || value === undefined ? "—" : `${currency} ${formatDecimal(value, 2)}`;

export const formatPercent = (value) =>
  value === null || value === undefined ? "—" : `${formatDecimal(value, 2)} %`;

/** Units: integer-like quantities without decimals. */
export function formatUnits(value) {
  if (value === null || value === undefined) return "—";
  return formatDecimal(String(value).replace(/\.0+$/, ""), 0);
}

export function relativeTime(iso) {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (seconds < 45) return "hace instantes";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `hace ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `hace ${hours} h`;
  return `hace ${Math.round(hours / 24)} d`;
}

// ---- API ---------------------------------------------------------------------------------

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

/** Call the REST API as a demo identity (`X-Demo-User`). Throws ApiError with a friendly message. */
export async function api(role, method, path, body) {
  let response;
  try {
    response = await fetch(API + path, {
      method,
      headers: {
        "X-Demo-User": role,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network_error", "No se pudo conectar con el servicio. Revisá que esté en marcha.");
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = payload?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "unknown_error",
      error?.message ?? "El servicio respondió con un error inesperado.",
    );
  }
  return payload;
}

// ---- Toasts ------------------------------------------------------------------------------

export function toast(message, kind = "info") {
  let region = $("#toasts");
  if (!region) {
    region = h("div", { id: "toasts", class: "toasts", role: "status", "aria-live": "polite" });
    document.body.append(region);
  }
  const item = h("div", { class: `toast toast-${kind}` }, message);
  region.append(item);
  setTimeout(() => item.remove(), kind === "error" ? 8000 : 4000);
}

export const toastError = (error) =>
  toast(error instanceof ApiError ? error.message : "Ocurrió un error inesperado.", "error");

// ---- Shared components ---------------------------------------------------------------------

export const statusBadge = (status) =>
  h("span", { class: `badge badge-${status}` }, h("span", { class: "badge-dot" }), label("status", status));

export const chip = (text, extra = "") => h("span", { class: `chip ${extra}`.trim() }, text);

export function evidenceChips(refs) {
  if (!refs?.length) return h("p", { class: "muted" }, "Sin evidencia citada.");
  return h("div", { class: "chips" }, refs.map((ref) => chip(ref, "chip-mono")));
}

export function copyButton(text, caption = "Copiar") {
  const button = h("button", { class: "btn btn-ghost btn-sm", type: "button" }, caption);
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = "Copiado";
    } catch {
      button.textContent = "No se pudo copiar";
    }
    setTimeout(() => (button.textContent = caption), 1800);
  });
  return button;
}

export function runIdRow(runId) {
  return h(
    "div",
    { class: "run-id" },
    h("span", { class: "muted" }, "run_id"),
    h("code", null, runId),
    copyButton(runId),
    h("p", { class: "hint" }, "Buscalo en Langfuse por run_id."),
  );
}

const ENGINE_CAPTION = "Calculado por el motor de conciliación (no por el LLM).";

export const engineCaption = () => h("p", { class: "caption" }, ENGINE_CAPTION);

const COLUMNS = [
  { title: "Esperado", value: (item) => item.expected },
  { title: "Observado", value: (item) => item.observed },
  { title: "Diferencia", value: (item) => item.difference },
  { title: "Dif. %", value: (item) => item.difference_pct, percent: true },
];

const isEmpty = (value) => value === null || value === undefined || value === "";

function showValue(item, column) {
  const value = column.value(item);
  if (isEmpty(value)) return "—";
  if (column.percent) return formatPercent(value);
  return item.kind === "price_mismatch" ? formatMoney(value) : `${formatUnits(value)} u.`;
}

/** Table of engine discrepancies (full reconciliation payload or the approval `impact`).
 * Columns empty for every row are hidden; `compact` stacks each item for narrow panels. */
export function discrepancyTable(discrepancies, { compact = false } = {}) {
  if (!discrepancies?.length) return h("p", { class: "muted" }, "Sin diferencias registradas.");
  const columns = COLUMNS.filter((column) => discrepancies.some((item) => !isEmpty(column.value(item))));
  if (compact) {
    return h(
      "ul",
      { class: "disc-list" },
      discrepancies.map((item) =>
        h(
          "li",
          { class: "disc-item" },
          h("div", { class: "disc-head" }, h("span", { class: "tag-danger" }, label("discrepancy", item.kind)), item.sku ? h("span", { class: "mono" }, item.sku) : null),
          columns.length
            ? h("dl", { class: "disc-values" }, columns.map((column) => [h("dt", null, column.title), h("dd", { class: "num" }, showValue(item, column))]))
            : null,
        ),
      ),
    );
  }
  const hasSku = discrepancies.some((item) => !isEmpty(item.sku));
  const header = ["Tipo", ...(hasSku ? ["SKU"] : []), ...columns.map((column) => column.title)];
  return h(
    "div",
    { class: "table-wrap" },
    h(
      "table",
      { class: "table" },
      h("thead", null, h("tr", null, header.map((text, i) => h("th", { scope: "col", class: i >= (hasSku ? 2 : 1) ? "num" : "" }, text)))),
      h(
        "tbody",
        null,
        discrepancies.map((item) =>
          h(
            "tr",
            null,
            h("td", null, h("span", { class: "tag-danger" }, label("discrepancy", item.kind))),
            hasSku ? h("td", { class: "mono" }, item.sku ?? "—") : null,
            ...columns.map((column) => h("td", { class: "num" }, showValue(item, column))),
          ),
        ),
      ),
    ),
  );
}

export function reconciliationBlock(reconciliation, options = {}) {
  if (!reconciliation) return null;
  return h(
    "section",
    { class: "block" },
    h("h4", null, "Conciliación"),
    h("p", null, h("span", { class: `rec rec-${reconciliation.status}` }, label("reconciliation", reconciliation.status))),
    reconciliation.status === "matched" ? null : discrepancyTable(reconciliation.discrepancies, options),
    engineCaption(),
  );
}

export function field(name, value) {
  return h("div", { class: "field" }, h("dt", null, name), h("dd", null, value ?? "—"));
}

/** Wire a `<form>`-less textarea so Enter sends and Shift+Enter inserts a newline. */
export function submitOnEnter(textarea, send) {
  textarea.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      send();
    }
  });
}
