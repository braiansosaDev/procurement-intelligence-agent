import {
  $, ApiError, api, chip, discrepancyTable, engineCaption, evidenceChips, field, h, label, relativeTime,
  replace, runIdRow, submitOnEnter, toast, toastError,
} from "./app.js";

const ROLE = "supervisor";
const REFRESH_MS = 5000;

const state = {
  inbox: [],
  selectedId: null,
  mode: "view", // view | confirm-approve | reject
  working: false,
  result: null, // outcome banner for the selected run
  resolved: [],
  loaded: false,
  detailKey: "",
};

const el = {
  inbox: $("#inbox"),
  detail: $("#detail"),
  resolved: $("#resolved"),
  refresh: $("#refresh"),
};

const detailKey = () => `${selected()?.id}:${selected()?.updated_at}:${state.loaded}`;
const selected = () => state.inbox.find((run) => run.id === state.selectedId) ?? null;
const approvalOf = (run) => (run.interrupt?.type === "approval" ? run.interrupt : null);

// ---- Loading -------------------------------------------------------------------------------

async function loadInbox({ silent = false } = {}) {
  try {
    const page = await api(ROLE, "GET", "/runs?status=waiting_for_approval&limit=100");
    state.inbox = page.items;
    state.loaded = true;
    if (!selected() && !state.result) state.selectedId = state.inbox[0]?.id ?? null;
    renderInbox();
    const key = detailKey();
    if (!state.working && state.mode === "view" && key !== state.detailKey) renderDetail();
  } catch (error) {
    if (!silent) toastError(error);
  }
}

// ---- Decisions -------------------------------------------------------------------------------

async function decide(run, body, kind) {
  if (state.working) return;
  state.working = true;
  renderDetail();
  try {
    const updated = await api(ROLE, "POST", `/runs/${run.id}/resume`, body);
    state.mode = "view";
    if (updated.status === "failed") {
      state.result = { kind: "error", run, message: `El run falló (${updated.error?.code}): ${updated.error?.message}` };
    } else if (updated.status === "waiting_for_approval") {
      state.result = { kind: "replan", run: updated };
    } else {
      state.result = { kind, run: updated };
      state.resolved.unshift({ run, kind, incidentId: updated.result?.incident_id ?? null, at: new Date().toISOString() });
    }
  } catch (error) {
    state.mode = "view";
    state.result = { kind: "error", run, message: friendlyError(error) };
    if (error instanceof ApiError && error.status === 409) await loadInbox({ silent: true });
  } finally {
    state.working = false;
    await loadInbox({ silent: true });
    renderResolved();
    renderDetail();
  }
}

function friendlyError(error) {
  if (!(error instanceof ApiError)) return "Ocurrió un error inesperado.";
  if (error.status === 409) return "Esta propuesta ya fue resuelta o cambió. Actualizá la bandeja para ver el estado vigente.";
  if (error.status === 403) return "Tu rol no puede tomar esta decisión.";
  return error.message;
}

function selectRun(id) {
  state.selectedId = id;
  state.mode = "view";
  state.result = null;
  renderInbox();
  renderDetail();
}

// ---- Rendering: inbox --------------------------------------------------------------------------

function renderInbox() {
  if (!state.inbox.length) {
    replace(
      el.inbox,
      h(
        "li",
        { class: "empty-state compact" },
        h("div", { class: "empty-icon", "aria-hidden": "true" }, "✓"),
        h("h3", null, "No hay aprobaciones pendientes"),
        h("p", null, "Cuando un analista pida registrar una incidencia, la propuesta aparece acá."),
      ),
    );
    return;
  }
  replace(
    el.inbox,
    state.inbox.map((run) => {
      const action = approvalOf(run)?.proposed_action ?? {};
      const count = approvalOf(run)?.impact?.discrepancies?.length ?? 0;
      return h(
        "li",
        null,
        h(
          "button",
          { class: `thread-item inbox-item${run.id === state.selectedId ? " selected" : ""}`, type: "button", "aria-current": run.id === state.selectedId ? "true" : null, onClick: () => selectRun(run.id) },
          h("span", { class: "thread-main" },
            h("span", { class: "thread-title" }, action.invoice_number ?? "Factura sin número"),
            h("span", { class: "inbox-meta" },
              chip(label("category", action.category), "chip-soft"),
              h("span", { class: "thread-meta" }, `${count} ${count === 1 ? "diferencia" : "diferencias"} · ${relativeTime(run.updated_at)}`),
            ),
          ),
        ),
      );
    }),
  );
}

function renderResolved() {
  if (!state.resolved.length) {
    replace(el.resolved, h("li", { class: "empty" }, "Todavía no resolviste ninguna."));
    return;
  }
  replace(
    el.resolved,
    state.resolved.map((item) => {
      const action = approvalOf(item.run)?.proposed_action ?? {};
      const approved = item.kind === "approve";
      return h(
        "li",
        { class: "resolved-item" },
        h("span", { class: `tag ${approved ? "tag-ok" : "tag-muted"}` }, approved ? "Aprobada" : "Rechazada"),
        h("span", { class: "thread-title" }, action.invoice_number ?? "—"),
        h("span", { class: "thread-meta" }, item.incidentId ? `Incidencia ${item.incidentId}` : relativeTime(item.at)),
      );
    }),
  );
}

// ---- Rendering: detail ---------------------------------------------------------------------------

function renderDetail() {
  const run = selected();
  state.detailKey = detailKey();
  if (state.result) {
    replace(el.detail, resultBanner(state.result), run ? proposalDetail(run) : null);
    return;
  }
  if (!run) {
    replace(
      el.detail,
      h(
        "div",
        { class: "empty-state" },
        h("div", { class: "empty-icon", "aria-hidden": "true" }, "☰"),
        h("h3", null, state.loaded ? "Elegí una propuesta" : "Cargando…"),
        h("p", null, state.loaded ? "Seleccioná una aprobación pendiente de la bandeja para revisar el impacto." : "Buscando aprobaciones pendientes."),
      ),
    );
    return;
  }
  replace(el.detail, proposalDetail(run));
}

function resultBanner(result) {
  if (result.kind === "error") {
    return h("div", { class: "alert alert-danger", role: "alert" }, h("strong", null, "No se pudo completar la decisión"), h("span", null, result.message));
  }
  if (result.kind === "replan") {
    return h("div", { class: "alert alert-neutral", role: "status" }, h("strong", null, "Los datos cambiaron"), h("span", null, "No se registró nada: el agente preparó una propuesta nueva con los datos vigentes. Revisala en la bandeja."));
  }
  if (result.kind === "approve") {
    const outcome = result.run.result;
    const incident = outcome?.incident_id;
    return h(
      "div",
      { class: "alert alert-success", role: "status" },
      h("strong", null, "Propuesta aprobada"),
      incident ? h("span", null, "Incidencia registrada: ", h("code", null, incident)) : h("span", null, "La decisión fue enviada al agente."),
      outcome?.answer ? h("p", { class: "agent-note" }, outcome.answer) : null,
      outcome?.evidence_refs?.length ? evidenceChips(outcome.evidence_refs) : null,
      h("p", { class: "hint" }, "El analista ve el resultado en su conversación. Buscá la traza en Langfuse por run_id: ", h("code", null, result.run.id)),
    );
  }
  return h("div", { class: "alert alert-neutral", role: "status" }, h("strong", null, "Propuesta rechazada"), h("span", null, "No se registró ninguna incidencia."));
}

function proposalDetail(run) {
  const interrupt = approvalOf(run);
  if (!interrupt) return null;
  const action = interrupt.proposed_action ?? {};
  return h(
    "article",
    { class: "proposal" },
    h(
      "header",
      { class: "proposal-head" },
      h("div", null, h("p", { class: "eyebrow" }, "Propuesta de incidencia"), h("h2", null, action.invoice_number ?? "Factura sin número")),
      chip(label("category", action.category), "chip-soft"),
    ),
    h("section", { class: "block" }, h("h4", null, "Pedido del analista"), h("blockquote", { class: "quote" }, run.message)),
    h(
      "section",
      { class: "block" },
      h("h4", null, "Motivo propuesto por el agente"),
      h("p", { class: "agent-note" }, action.reason),
      h("p", { class: "hint" }, "Texto redactado por el agente: no es un cálculo del motor."),
    ),
    h("section", { class: "block" }, h("h4", null, "Impacto"), discrepancyTable(interrupt.impact?.discrepancies), engineCaption()),
    h("section", { class: "block" }, h("h4", null, "Evidencia"), evidenceChips(interrupt.evidence_refs)),
    h("dl", { class: "fields" }, field("proposal_id", h("code", null, interrupt.proposal_id))),
    runIdRow(run.id),
    actions(run, interrupt),
  );
}

function actions(run, interrupt) {
  const base = { interrupt_id: interrupt.id, proposal_id: interrupt.proposal_id };
  if (state.working) {
    return h("div", { class: "action-bar" }, h("span", { class: "spinner", "aria-hidden": "true" }), h("span", null, "Enviando decisión al agente…"));
  }
  if (state.mode === "confirm-approve") {
    return h(
      "div",
      { class: "action-bar action-confirm", role: "group", "aria-label": "Confirmar aprobación" },
      h("p", null, "¿Confirmás que se registre la incidencia? Esta acción escribe en el sistema."),
      h("button", { class: "btn btn-primary", type: "button", onClick: () => decide(run, { type: "approve", ...base }, "approve") }, "Sí, aprobar y registrar"),
      h("button", { class: "btn btn-ghost", type: "button", onClick: () => ((state.mode = "view"), renderDetail()) }, "Volver"),
    );
  }
  if (state.mode === "reject") {
    const reason = h("textarea", { rows: 3, maxlength: 1000, placeholder: "Motivo del rechazo (opcional)", "aria-label": "Motivo del rechazo" });
    const send = () => decide(run, { type: "reject", ...base, ...(reason.value.trim() ? { reason: reason.value.trim() } : {}) }, "reject");
    submitOnEnter(reason, send);
    queueMicrotask(() => reason.focus());
    return h(
      "div",
      { class: "action-bar action-reject" },
      reason,
      h("div", { class: "action-row" },
        h("button", { class: "btn btn-danger", type: "button", onClick: send }, "Confirmar rechazo"),
        h("button", { class: "btn btn-ghost", type: "button", onClick: () => ((state.mode = "view"), renderDetail()) }, "Volver"),
      ),
    );
  }
  return h(
    "div",
    { class: "action-bar" },
    h("button", { class: "btn btn-primary btn-lg", type: "button", onClick: () => ((state.mode = "confirm-approve"), renderDetail()) }, "Aprobar"),
    h("button", { class: "btn btn-outline btn-lg", type: "button", onClick: () => ((state.mode = "reject"), renderDetail()) }, "Rechazar"),
  );
}

// ---- Wiring ---------------------------------------------------------------------------------------

el.refresh.addEventListener("click", async () => {
  await loadInbox();
  toast("Bandeja actualizada.", "info");
});
document.addEventListener("visibilitychange", () => !document.hidden && loadInbox({ silent: true }));

renderResolved();
renderDetail();
loadInbox();
setInterval(() => loadInbox({ silent: true }), REFRESH_MS);
