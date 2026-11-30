"use strict";

const byId = (id) => document.getElementById(id);
const ui = {
  health: byId("gemini-status"),
  fallback: byId("use-fallback"),
  reset: byId("reset-demo"),
  attempts: byId("metric-attempts"),
  rows: byId("metric-rows"),
  duplicates: byId("metric-duplicates"),
  form: byId("ticket-form"),
  presets: byId("presets"),
  ticket: byId("ticket-text"),
  fault: byId("drop-response"),
  propose: byId("propose"),
  naive: byId("naive-demo"),
  banner: byId("latest-result"),
  title: byId("result-title"),
  detail: byId("result-detail"),
  intents: byId("intents"),
  proof: byId("proof"),
  refunds: byId("provider-refunds"),
  orders: byId("orders"),
  trace: byId("trace"),
};

const rupees = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const money = (paise) => rupees.format(paise / 100);
const faultMode = () => ui.fault.checked ? "drop_after_commit" : "none";
let busy = true;
let resultDetail = "";

function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

function errorMessage(data, status) {
  if (Array.isArray(data?.detail)) {
    return data.detail.map((issue) => issue.msg).filter(Boolean).join(" · ") || `HTTP ${status}`;
  }
  return data?.detail || data?.error || `HTTP ${status}`;
}

async function request(path, method = "GET", body) {
  const options = { method, headers: { Accept: "application/json" }, cache: "no-store" };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Could not reach VeriGate.");
  }

  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(errorMessage(data, response.status));
  if (data === null) throw new Error("VeriGate returned an invalid JSON response.");
  return data;
}

function showResult(tone, title, detail = "") {
  ui.banner.dataset.tone = tone;
  ui.title.textContent = title;
  resultDetail = detail;
  ui.detail.textContent = detail;
  ui.detail.hidden = !detail;
}

function showDispatch(result, detail = result.detail) {
  switch (result.http_status) {
    case 200:
      showResult("success", result.replayed ? "200 Idempotent Replay — Same Receipt" : "200 Settled",
        result.receipt_id ? [result.receipt_id, detail].filter(Boolean).join(" · ") : detail);
      break;
    case 504:
      showResult("warning", "504 Response Lost After Commit", detail || "The provider committed the refund before the response was lost.");
      break;
    case 409:
      showResult("error", "409 Parameter Mismatch Blocked", detail || "The replay amount differs from the approved request.");
      break;
    default:
      showResult("error", `${result.http_status} Dispatch Failed`, detail || result.error);
  }
}

function showIntentResult({ intent, dispatch_result }) {
  if (dispatch_result) {
    showDispatch(dispatch_result);
    return;
  }
  switch (intent.status) {
    case "REJECTED":
    case "POLICY_REJECTED":
      showResult("error", "POLICY_REJECTED", intent.last_error || "Deterministic policy blocked the proposal.");
      break;
    case "PENDING_APPROVAL":
      showResult("warning", "Pending Approval", "Approve the intent to execute the refund.");
      break;
    default:
      showResult("neutral", intent.status, intent.last_error || intent.intent_id);
  }
}

function setBusy(value) {
  busy = value;
  for (const control of [ui.fallback, ui.reset, ui.ticket, ui.fault, ui.propose, ui.naive]) {
    control.disabled = value;
  }
  for (const button of document.querySelectorAll(".preset, .intent-actions button")) {
    button.disabled = value;
  }
}

async function refreshState() {
  renderState(await request("/api/state"));
}

async function refreshAfterAction() {
  try {
    await refreshState();
  } catch (error) {
    ui.detail.textContent = [resultDetail, `Could not refresh demo data. ${error.message}`].filter(Boolean).join(" ");
    ui.detail.hidden = false;
  }
}

async function runAction(working, action, { refresh = true } = {}) {
  if (busy) return;
  setBusy(true);
  showResult("neutral", working);
  try {
    await action();
  } catch (error) {
    showResult("error", "Request failed", error.message);
  } finally {
    if (refresh) await refreshAfterAction();
    setBusy(false);
  }
}

function presetButton(preset) {
  const button = element("button", "button button-neutral preset", preset.label);
  button.type = "button";
  button.dataset.presetId = preset.id;
  button.setAttribute("aria-pressed", "false");
  button.addEventListener("click", () => {
    ui.ticket.value = preset.ticket_text;
    ui.ticket.setCustomValidity("");
    ui.fault.checked = preset.recommended_fault_mode === "drop_after_commit";
    for (const candidate of ui.presets.querySelectorAll("button")) {
      candidate.setAttribute("aria-pressed", String(candidate === button));
    }
  });
  return button;
}

function pill(label, tone = "neutral", className = "") {
  const badge = element("span", `pill ${className}`.trim(), label);
  badge.dataset.tone = tone;
  return badge;
}

function info(label, value, className = "") {
  const line = element("div");
  const term = element("dt", "", label);
  const description = element("dd");
  description.append(typeof value === "string" ? element("span", className, value) : value);
  line.append(term, description);
  return line;
}

function actionButton(label, variant, action) {
  const button = element("button", `button button-${variant}`, label);
  button.type = "button";
  button.disabled = busy;
  button.addEventListener("click", action);
  return button;
}

function intentCard(intent) {
  const card = element("article", "intent-card");
  const header = element("header", "intent-head");
  const tones = {
    COMPLETED: "success",
    PENDING_APPROVAL: "warning",
    DISPATCHING: "warning",
    REJECTED: "error",
    POLICY_REJECTED: "error",
  };
  header.append(element("strong", "intent-id mono", intent.intent_id), pill(intent.status, tones[intent.status]));

  const summary = element("div", "intent-summary");
  summary.append(element("span", "intent-amount", money(intent.amount_paise)), element("span", "intent-order mono", intent.order_id));

  const meta = element("dl", "intent-meta");
  meta.append(
    info("Params hash", intent.params_hash, "mono hash"),
    info("Parser", pill(intent.parser_source, intent.parser_source === "gemini" ? "success" : "neutral", "parser-pill")),
    info("Attempts", String(intent.attempt_count), "mono"),
  );
  card.append(header, summary, meta);

  const actions = element("div", "intent-actions");
  const path = `/api/refunds/${encodeURIComponent(intent.intent_id)}`;

  if (intent.status === "PENDING_APPROVAL") {
    actions.append(actionButton("Approve & Execute", "approve", () => refundAction(
      "Approving and executing refund…", `${path}/approve`, { auto_dispatch: true, fault_mode: faultMode() },
    )));
  }

  if (intent.status === "DISPATCHING") {
    actions.append(actionButton("Retry Dispatch (Same Intent ID)", "retry", () => refundAction(
      "Retrying dispatch…", `${path}/dispatch`, { fault_mode: "none" },
    )));
  }

  if (intent.status === "DISPATCHING" || intent.status === "COMPLETED") {
    actions.append(actionButton("Tamper Amount Replay (+₹500)", "tamper", () => refundAction(
      "Checking tampered replay…", `${path}/dispatch`,
      { fault_mode: "none", tamper_amount_paise: intent.amount_paise + 50000 },
    )));
  }

  if (actions.childElementCount) card.append(actions);
  return card;
}

function refundAction(working, path, body) {
  return runAction(working, async () => showIntentResult(await request(path, "POST", body)));
}

function cell(row, value, className = "") {
  const node = element("td", className, value);
  node.title = value;
  row.append(node);
  return node;
}

function providerRow(refund) {
  const row = element("tr");
  cell(row, refund.receipt_id, "mono");
  const key = cell(row, refund.idempotency_key ?? "NULL", "mono");
  if (refund.idempotency_key === null) key.replaceChildren(element("span", "null-key", "NULL"));
  cell(row, refund.order_id, "mono");
  cell(row, money(refund.amount_paise), "number");
  cell(row, refund.params_hash, "mono");
  return row;
}

function orderRow(order) {
  const row = element("tr");
  cell(row, order.order_id, "mono");
  cell(row, order.customer_name);
  cell(row, money(order.total_paise), "number");
  cell(row, money(order.refunded_paise), "number");
  cell(row, money(order.remaining_paise), "number");
  return row;
}

function eventRow(event) {
  const row = element("li");
  const title = element("div", "trace-event");
  title.append(pill(event.actor, "neutral", "actor"), element("strong", "event-type mono", event.event_type));
  const detail = event.detail.replace(/\b(\d+) paise\b/g, (_, paise) => money(Number(paise)));
  row.append(title, element("p", "", detail));
  return row;
}

function renderTable(body, entries, makeRow, emptyText) {
  if (entries.length) {
    body.replaceChildren(...entries.map(makeRow));
  } else {
    const row = element("tr");
    const cell = element("td", "empty", emptyText);
    cell.colSpan = 5;
    row.append(cell);
    body.replaceChildren(row);
  }
}

function renderState(state) {
  ui.attempts.textContent = state.metrics.total_attempts;
  ui.rows.textContent = state.metrics.provider_refund_rows;
  ui.duplicates.textContent = state.metrics.duplicate_refunds_prevented;

  const intents = [...state.intents].sort((a, b) => b.created_at.localeCompare(a.created_at));
  ui.intents.replaceChildren(...(intents.length
    ? intents.map(intentCard)
    : [element("p", "empty empty-card", "No refund intents yet. Choose a demo preset to get started.")]));

  const proven = intents.find((intent) => intent.attempt_count >= 2 && intent.status === "COMPLETED");
  ui.proof.hidden = !proven;
  ui.proof.textContent = proven
    ? `PROVEN: ${proven.attempt_count} Gateway Attempts -> 1 Provider Row -> Identical Receipt (${proven.provider_receipt_id})`
    : "";

  const refunds = [...state.provider_refunds].sort((a, b) => b.created_at.localeCompare(a.created_at));
  renderTable(ui.refunds, refunds, providerRow, "Provider refunds appear here after commit.");
  renderTable(ui.orders, state.orders, orderRow, "No seeded orders.");

  const events = [...state.events].sort((a, b) => b.id - a.id);
  ui.trace.replaceChildren(...(events.length
    ? events.map(eventRow)
    : [element("li", "empty", "No execution events yet.")]));
}

async function loadHealth() {
  try {
    const health = await request("/api/health");
    ui.health.title = health.gemini_model;
    ui.health.dataset.tone = health.gemini_configured ? "success" : "warning";
    ui.health.textContent = health.gemini_configured ? "Gemini configured" : "Gemini fallback";
  } catch {
    ui.health.dataset.tone = "error";
    ui.health.textContent = "Gemini status unavailable";
  }
}

async function loadPresets() {
  try {
    const presets = await request("/api/presets");
    ui.presets.replaceChildren(...presets.map(presetButton));
  } catch {
    ui.presets.replaceChildren(element("p", "empty", "Could not load presets. You can still enter a ticket."));
  }
}

ui.ticket.addEventListener("input", () => {
  ui.ticket.setCustomValidity("");
  ui.presets.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
});

ui.form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!ui.ticket.value.trim()) {
    ui.ticket.setCustomValidity("Enter a support ticket.");
    ui.ticket.reportValidity();
    return;
  }
  refundAction("Parsing and checking refund policy…", "/api/refunds/propose", {
    ticket_text: ui.ticket.value,
    use_fallback: ui.fallback.checked,
    auto_dispatch: true,
    fault_mode: faultMode(),
  });
});

ui.naive.addEventListener("click", () => {
  runAction("Running naive baseline…", async () => {
    const refund = { order_id: "ORD-1005", amount_paise: 50000, currency: "INR" };
    const first = await request("/api/naive/refund", "POST", { ...refund, fault_mode: "drop_after_commit" });
    showDispatch(first, first.http_status === 504 ? "Naive attempt 1 of 2. Retrying without an idempotency key…" : first.detail);
    await refreshAfterAction();
    await new Promise((resolve) => setTimeout(resolve, 550));
    const second = await request("/api/naive/refund", "POST", { ...refund, fault_mode: "none" });
    showDispatch(second, second.ok ? "Naive attempt 2 of 2. Check the provider ledger for both NULL-key rows." : second.detail);
  });
});

ui.reset.addEventListener("click", () => {
  runAction("Resetting demo database…", async () => {
    renderState(await request("/api/reset", "POST"));
    showResult("neutral", "Demo database reset", "Seeded orders are ready.");
  }, { refresh: false });
});

async function start() {
  const [snapshot] = await Promise.allSettled([refreshState(), loadHealth(), loadPresets()]);
  if (snapshot.status === "fulfilled") {
    showResult("neutral", "Ready for a refund", "Submit a support ticket to run the gateway.");
  } else {
    showResult("error", "Could not load demo data", snapshot.reason.message);
    ui.intents.replaceChildren(element("p", "empty empty-card", "Refund intents unavailable."));
    renderTable(ui.refunds, [], providerRow, "Provider refunds unavailable.");
    renderTable(ui.orders, [], orderRow, "Seeded orders unavailable.");
    ui.trace.replaceChildren(element("li", "empty", "Execution trace unavailable."));
  }
  setBusy(false);
}

start();
