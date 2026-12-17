import {
  $, api, discrepancyTable, engineCaption, evidenceChips, field, h, label,
  reconciliationBlock, relativeTime, replace, runIdRow, statusBadge, submitOnEnter, toast, toastError,
} from "./app.js";

const ROLE = "analyst";
const POLL_MS = 4000;
const ACTIVE = new Set(["running", "waiting_for_input", "waiting_for_approval"]);
const SUGGESTIONS = [
  "Investigá FC-00482",
  "¿Qué dice el contrato vigente del proveedor?",
  "Prepará una incidencia por esas diferencias",
  "Investigá FC700",
];

const state = {
  threads: [],
  threadId: null,
  messages: [],
  runs: [],
  selectedRunId: null,
  pendingText: null, // user text shown while the POST is in flight
  busy: false,
  timer: null,
};

const el = {
  list: $("#thread-list"),
  messages: $("#messages"),
  inspector: $("#inspector"),
  input: $("#composer-input"),
  send: $("#send"),
  suggestions: $("#suggestions"),
  newButton: $("#new-thread"),
  newForm: $("#new-thread-form"),
  newTitle: $("#new-thread-title"),
};

const activeRun = () => state.runs.find((run) => ACTIVE.has(run.status)) ?? null;
const selectedRun = () => state.runs.find((run) => run.id === state.selectedRunId) ?? null;

// ---- Loading -------------------------------------------------------------------------------

async function loadThreads() {
  const page = await api(ROLE, "GET", "/threads?limit=100");
  state.threads = page.items;
  renderThreads();
}

async function loadThread(options = {}) {
  if (!state.threadId) return renderAll();
  const id = state.threadId;
  const [messages, runs] = await Promise.all([
    api(ROLE, "GET", `/threads/${id}/messages`),
    api(ROLE, "GET", `/threads/${id}/runs?limit=100`),
  ]);
  if (id !== state.threadId) return;
  state.messages = messages;
  state.runs = runs.items;
  const keep = state.runs.some((run) => run.id === state.selectedRunId);
  if (!keep || options.followNewest) state.selectedRunId = state.runs[0]?.id ?? null;
  renderAll();
  schedulePoll();
}

async function selectThread(id) {
  state.threadId = id;
  state.messages = [];
  state.runs = [];
  state.selectedRunId = null;
  renderAll();
  try {
    await loadThread({ followNewest: true });
  } catch (error) {
    toastError(error);
  }
}

// ---- Polling while a run waits for a human -------------------------------------------------------

function schedulePoll() {
  clearTimeout(state.timer);
  const run = activeRun();
  if (!run || state.busy) return;
  state.timer = setTimeout(() => pollRun(run), POLL_MS);
}

async function pollRun(run) {
  try {
    const fresh = await api(ROLE, "GET", `/runs/${run.id}`);
    if (fresh.updated_at !== run.updated_at || fresh.status !== run.status) {
      await Promise.all([loadThreads(), loadThread({ followNewest: true })]);
      if (!ACTIVE.has(fresh.status)) toast(`El run terminó: ${label("status", fresh.status)}.`, "success");
      return;
    }
  } catch {
    /* transient; try again on the next tick */
  }
  schedulePoll();
}

// ---- Actions -------------------------------------------------------------------------------

async function createThread(title) {
  const thread = await api(ROLE, "POST", "/threads", { title: title.trim().slice(0, 200) || "Nueva investigación" });
  state.threads.unshift(thread);
  await selectThread(thread.id);
  return thread;
}

async function sendMessage(text) {
  const message = text.trim();
  if (!message || state.busy || activeRun()) return;
  setBusy(true);
  try {
    if (!state.threadId) await createThread(message.slice(0, 60));
    state.pendingText = message;
    el.input.value = "";
    renderMessages();
    await api(ROLE, "POST", `/threads/${state.threadId}/runs`, { message });
  } catch (error) {
    toastError(error);
    el.input.value = message;
  } finally {
    state.pendingText = null;
    setBusy(false);
    await refresh();
  }
}

async function resumeRun(run, body, successMessage) {
  if (state.busy) return;
  setBusy(true);
  try {
    await api(ROLE, "POST", `/runs/${run.id}/resume`, body);
    if (successMessage) toast(successMessage, "success");
  } catch (error) {
    toastError(error);
  } finally {
    setBusy(false);
    await refresh();
  }
}

async function refresh() {
  try {
    await Promise.all([loadThreads(), loadThread({ followNewest: true })]);
  } catch (error) {
    toastError(error);
  }
}

function setBusy(value) {
  state.busy = value;
  if (value) clearTimeout(state.timer);
  renderMessages();
  renderComposer();
}

// ---- Rendering: sidebar ----------------------------------------------------------------------

function renderThreads() {
  if (!state.threads.length) {
    replace(el.list, h("li", { class: "empty" }, "Todavía no hay investigaciones. Creá una para empezar."));
    return;
  }
  replace(
    el.list,
    state.threads.map((thread) =>
      h(
        "li",
        null,
        h(
          "button",
          {
            class: `thread-item${thread.id === state.threadId ? " selected" : ""}`,
            type: "button",
            "aria-current": thread.id === state.threadId ? "true" : null,
            onClick: () => selectThread(thread.id),
          },
          h("span", { class: `dot dot-${thread.status}`, title: thread.status === "active" ? "Run activo" : "Inactivo" }),
          h("span", { class: "thread-main" }, h("span", { class: "thread-title" }, thread.title), h("span", { class: "thread-meta" }, relativeTime(thread.updated_at))),
        ),
      ),
    ),
  );
}

// ---- Rendering: conversation ---------------------------------------------------------------------

function bubble(role, content) {
  return h("div", { class: `bubble-row bubble-row-${role}` }, h("div", { class: `bubble bubble-${role}` }, content));
}

function thinkingIndicator() {
  return h(
    "div",
    { class: "bubble-row bubble-row-assistant", role: "status" },
    h("div", { class: "bubble bubble-assistant thinking" }, h("span", { class: "spinner", "aria-hidden": "true" }), "El agente está investigando…"),
  );
}

function renderMessages() {
  if (!state.threadId && !state.pendingText) {
    replace(
      el.messages,
      h(
        "div",
        { class: "empty-state" },
        h("h3", null, "Empezá una investigación"),
        h("p", null, "Escribile al agente o elegí una sugerencia. Por ejemplo, pedile que investigue una factura bloqueada."),
      ),
    );
    return;
  }
  const items = state.messages.map((message) => bubble(message.role, message.content));
  if (state.pendingText) items.push(bubble("user", state.pendingText));
  if (state.busy) items.push(thinkingIndicator());
  else items.push(pendingCard(), failureNotice());
  replace(el.messages, items);
  const card = el.messages.querySelector(".pending-card");
  if (card) card.scrollIntoView({ block: "start" });
  else el.messages.scrollTop = el.messages.scrollHeight;
}

function failureNotice() {
  const latest = state.runs[0];
  if (!latest || latest.status !== "failed" || !latest.error) return null;
  return h("div", { class: "alert alert-danger", role: "alert" }, h("strong", null, "El run falló"), h("span", null, latest.error.message));
}

function pendingCard() {
  const run = activeRun();
  if (!run) return null;
  if (run.status === "waiting_for_input") return clarificationCard(run);
  if (run.status === "waiting_for_approval") return proposalCard(run);
  return h("div", { class: "bubble-row bubble-row-assistant" }, h("div", { class: "bubble bubble-assistant thinking" }, h("span", { class: "spinner" }), "El run sigue en curso…"));
}

function cancelButton(run) {
  return h(
    "button",
    { class: "btn btn-ghost", type: "button", onClick: () => resumeRun(run, { type: "cancel", interrupt_id: run.interrupt.id }, "Run cancelado.") },
    "Cancelar",
  );
}

function clarificationCard(run) {
  const interrupt = run.interrupt;
  const answer = h("input", { type: "text", maxlength: 4000, placeholder: "Escribí tu respuesta", "aria-label": "Respuesta a la aclaración", autocomplete: "off" });
  const send = (text) => text.trim() && resumeRun(run, { type: "answer", interrupt_id: interrupt.id, answer: text.trim() });
  const options = (interrupt.options ?? []).map((option) =>
    h("button", { class: "btn btn-outline", type: "button", onClick: () => send(option) }, option),
  );
  return h(
    "div",
    { class: "pending-card" },
    h("div", { class: "pending-head" }, statusBadge("waiting_for_input"), h("strong", null, "El agente necesita una aclaración")),
    h("p", { class: "pending-question" }, interrupt.question),
    options.length ? h("div", { class: "option-row" }, options) : null,
    h(
      "form",
      { class: "inline-form", onSubmit: (event) => (event.preventDefault(), send(answer.value)) },
      answer,
      h("button", { class: "btn btn-primary", type: "submit" }, "Responder"),
      cancelButton(run),
    ),
    interrupt.evidence_refs?.length ? evidenceChips(interrupt.evidence_refs) : null,
  );
}

function proposalCard(run) {
  const interrupt = run.interrupt;
  const action = interrupt.proposed_action ?? {};
  const feedback = h("textarea", { rows: 3, maxlength: 4000, placeholder: "¿Qué debería cambiar el agente en la propuesta?", "aria-label": "Comentarios para la revisión" });
  const form = h(
    "div",
    { class: "revise-box", hidden: true },
    feedback,
    h(
      "button",
      {
        class: "btn btn-primary btn-sm",
        type: "button",
        onClick: () =>
          feedback.value.trim()
            ? resumeRun(run, { type: "revise", interrupt_id: interrupt.id, proposal_id: interrupt.proposal_id, feedback: feedback.value.trim() }, "Revisión solicitada.")
            : feedback.focus(),
      },
      "Enviar revisión",
    ),
  );
  return h(
    "div",
    { class: "pending-card" },
    h("div", { class: "pending-head" }, statusBadge("waiting_for_approval"), h("strong", null, "Esperando aprobación del supervisor")),
    h(
      "dl",
      { class: "fields" },
      field("Acción", "Registrar incidencia"),
      field("Factura", action.invoice_number),
      field("Categoría", label("category", action.category)),
    ),
    h("p", { class: "agent-note" }, h("span", { class: "muted" }, "Motivo propuesto por el agente: "), action.reason),
    h("h4", null, "Impacto"),
    discrepancyTable(interrupt.impact?.discrepancies),
    engineCaption(),
    evidenceChips(interrupt.evidence_refs),
    h(
      "div",
      { class: "action-row" },
      h("button", { class: "btn btn-outline", type: "button", onClick: () => ((form.hidden = !form.hidden), !form.hidden && feedback.focus()) }, "Pedir revisión"),
      cancelButton(run),
    ),
    form,
    h("p", { class: "hint" }, "Cambiá al rol Supervisor para decidir. Esta pantalla se actualiza sola."),
  );
}

// ---- Rendering: composer ---------------------------------------------------------------------------

function renderComposer() {
  const locked = state.busy || Boolean(activeRun());
  el.input.disabled = locked;
  el.send.disabled = locked;
  el.input.placeholder = state.busy
    ? "El agente está trabajando…"
    : activeRun()
      ? "Hay un run activo: respondé o cancelalo para seguir."
      : "Escribí tu consulta (Enter envía, Shift+Enter nueva línea)";
  for (const button of el.suggestions.querySelectorAll("button")) button.disabled = locked;
}

function renderSuggestions() {
  replace(
    el.suggestions,
    SUGGESTIONS.map((text) =>
      h("button", { class: "chip chip-button", type: "button", onClick: () => (el.input.value = text, el.input.focus()) }, text),
    ),
  );
}

// ---- Rendering: inspector ------------------------------------------------------------------------------

function renderInspector() {
  if (!state.runs.length) {
    replace(el.inspector, h("p", { class: "empty" }, state.threadId ? "Esta investigación todavía no tiene runs." : "Elegí una investigación para ver sus runs."));
    return;
  }
  const timeline = h(
    "ol",
    { class: "timeline" },
    state.runs.map((run) =>
      h(
        "li",
        null,
        h(
          "button",
          { class: `timeline-item${run.id === state.selectedRunId ? " selected" : ""}`, type: "button", onClick: () => ((state.selectedRunId = run.id), renderInspector()) },
          statusBadge(run.status),
          h("span", { class: "timeline-message" }, run.message),
          h("span", { class: "thread-meta" }, relativeTime(run.created_at)),
        ),
      ),
    ),
  );
  replace(el.inspector, timeline, runDetail(selectedRun()));
}

function runDetail(run) {
  if (!run) return null;
  const result = run.result;
  const approval = run.interrupt?.type === "approval" ? run.interrupt : null;
  const reconciliation = reconciliationBlock(result?.reconciliation, { compact: true });
  return h(
    "section",
    { class: "run-detail" },
    h("h3", null, "Run seleccionado"),
    h(
      "dl",
      { class: "fields" },
      field("Estado", statusBadge(run.status)),
      field("Resultado", result ? label("outcome", result.outcome_type) : "—"),
      field("Factura", result?.invoice_number ?? approval?.proposed_action?.invoice_number),
      field("Segmentos", String(run.segments)),
      result?.incident_id ? field("Incidencia", h("code", null, result.incident_id)) : null,
      run.cancel_reason ? field("Motivo de cancelación", run.cancel_reason === "rejected" ? "Rechazada por el supervisor" : "Cancelada") : null,
    ),
    run.error ? h("div", { class: "alert alert-danger", role: "alert" }, h("strong", null, run.error.code), h("span", null, run.error.message)) : null,
    reconciliation,
    !reconciliation && approval ? h("section", { class: "block" }, h("h4", null, "Impacto propuesto"), discrepancyTable(approval.impact?.discrepancies, { compact: true }), engineCaption()) : null,
    result?.evidence_refs?.length ? h("section", { class: "block" }, h("h4", null, "Evidencia"), evidenceChips(result.evidence_refs)) : null,
    runIdRow(run.id),
  );
}

// ---- Wiring -----------------------------------------------------------------------------------------

function renderAll() {
  renderThreads();
  renderMessages();
  renderComposer();
  renderInspector();
}

function wire() {
  renderSuggestions();
  el.send.addEventListener("click", () => sendMessage(el.input.value));
  submitOnEnter(el.input, () => sendMessage(el.input.value));
  el.newButton.addEventListener("click", () => {
    el.newForm.hidden = !el.newForm.hidden;
    if (!el.newForm.hidden) el.newTitle.focus();
  });
  el.newForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await createThread(el.newTitle.value);
      el.newTitle.value = "";
      el.newForm.hidden = true;
      el.input.focus();
    } catch (error) {
      toastError(error);
    }
  });
  document.addEventListener("visibilitychange", () => !document.hidden && refresh());
}

async function init() {
  wire();
  renderAll();
  try {
    await loadThreads();
    if (state.threads[0]) await selectThread(state.threads[0].id);
  } catch (error) {
    toastError(error);
  }
}

init();
