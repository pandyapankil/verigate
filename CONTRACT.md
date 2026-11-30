# VeriGate Interface Contract

Locked interface specification for **VeriGate**, a deterministic refund execution gateway built with FastAPI, Pydantic v2, and SQLite (WAL mode).

---

## 1. Internal Module Imports & Signatures

### `verigate.schemas`
All request, response, and domain models are Pydantic v2 `BaseModel` classes (Python 3.12+, no extra dependencies beyond `pydantic` and stdlib):

- `RefundProposal(BaseModel)`:
  - `order_id: str`
  - `amount_paise: int`
  - `currency: str = "INR"`
  - `reason: str`
  - `confidence_note: str`
- `ProposeRequest(BaseModel)`:
  - `ticket_text: str`
  - `use_fallback: bool = False`
  - `auto_dispatch: bool = False`
  - `fault_mode: Literal["none", "drop_after_commit"] = "none"`
  - `provider_idempotent: bool = True`
- `ApproveRequest(BaseModel)`:
  - `reviewer: str = "ops-lead"`
  - `auto_dispatch: bool = True`
  - `fault_mode: Literal["none", "drop_after_commit"] = "none"`
  - `provider_idempotent: bool = True`
- `DispatchRequest(BaseModel)`:
  - `fault_mode: Literal["none", "drop_after_commit"] = "none"`
  - `tamper_amount_paise: int | None = None`
  - `provider_idempotent: bool = True`
- `NaiveRefundRequest(BaseModel)`:
  - `order_id: str`
  - `amount_paise: int`
  - `currency: str = "INR"`
  - `fault_mode: Literal["none", "drop_after_commit"] = "none"`
- `DispatchResultOut(BaseModel)`:
  - `ok: bool`
  - `http_status: int`
  - `replayed: bool = False`
  - `receipt_id: str | None = None`
  - `error: str | None = None`
  - `detail: str | None = None`
- `OrderOut(BaseModel)`:
  - `order_id: str`
  - `customer_name: str`
  - `total_paise: int`
  - `refunded_paise: int`
  - `remaining_paise: int`
  - `currency: str`
  - `status: str`
- `RefundIntentOut(BaseModel)`:
  - `intent_id: str`
  - `order_id: str`
  - `amount_paise: int`
  - `currency: str`
  - `reason: str`
  - `params_hash: str`
  - `approved_params_hash: str | None`
  - `status: str`
  - `attempt_count: int`
  - `provider_receipt_id: str | None`
  - `last_error: str | None`
  - `parser_source: str`
  - `created_at: str`
  - `updated_at: str`
  - `provider_idempotent: bool = True`
- `ProviderRefundOut(BaseModel)`:
  - `receipt_id: str`
  - `idempotency_key: str | None`
  - `order_id: str`
  - `amount_paise: int`
  - `currency: str`
  - `params_hash: str`
  - `created_at: str`
- `ExecutionEventOut(BaseModel)`:
  - `id: int`
  - `intent_id: str | None`
  - `actor: str`
  - `event_type: str`
  - `detail: str`
  - `created_at: str`
- `MetricsOut(BaseModel)`:
  - `total_attempts: int`
  - `provider_refund_rows: int`
  - `duplicate_refunds_prevented: int`
- `StateSnapshotOut(BaseModel)`:
  - `orders: list[OrderOut]`
  - `intents: list[RefundIntentOut]`
  - `provider_refunds: list[ProviderRefundOut]`
  - `events: list[ExecutionEventOut]`
  - `metrics: MetricsOut`
- `ProposeResponseOut(BaseModel)`:
  - `intent: RefundIntentOut`
  - `parser_source: str`
  - `dispatch_result: DispatchResultOut | None = None`
- `ActionResponseOut(BaseModel)`:
  - `intent: RefundIntentOut`
  - `dispatch_result: DispatchResultOut | None = None`
- `BenchmarkCaseOut(BaseModel)`:
  - `name: str`
  - `attempts: int`
  - `provider_rows: int`
  - `duplicates: int`
  - `status: str`
  - `passed: bool`
- `BenchmarkLatencyOut(BaseModel)`:
  - `samples: int`
  - `propose_dispatch_median_ms: float`
  - `propose_dispatch_p95_ms: float`
  - `replay_median_ms: float`
  - `replay_p95_ms: float`
- `BenchmarkReportOut(BaseModel)`:
  - `synthetic_label: str`
  - `cases: list[BenchmarkCaseOut]`
  - `latency: BenchmarkLatencyOut`

### `verigate.fixtures`
Must export:
- `AUTO_APPROVE_LIMIT_PAISE: int = 200000`
- `SEED_ORDERS: list[dict]`
- `PRESET_TICKETS: list[dict]` — each dict MUST contain keys:
  - `id: str`
  - `label: str`
  - `ticket_text: str`
  - `recommended_fault_mode: str`

### `verigate.ai_parser`
Must export:
- `is_gemini_configured() -> bool`
  - Returns `True` when `GOOGLE_CLOUD_PROJECT` is set to a non-empty value.
- `parse_ticket_to_proposal(ticket_text: str, use_fallback: bool = False) -> tuple[RefundProposal, str]`
  - Returns `(proposal, parser_source)` where `parser_source` is `"gemini"` or `"fallback"`.

---

## 2. Environment Variables

| Variable | Default | Notes |
| --- | --- | --- |
| `VERIGATE_DB_PATH` | `./verigate.db` | Read dynamically per SQLite connection when no context-local database override is set. |
| `GOOGLE_CLOUD_PROJECT` | *(unset / optional)* | Optional GCP project ID for Vertex AI via ADC (`genai.Client(vertexai=True, project=..., location=...)`); parser falls back cleanly to deterministic parser (`"fallback"`) when absent or on error. |
| `GOOGLE_CLOUD_LOCATION` | `global` | Vertex AI location passed to `genai.Client` when `GOOGLE_CLOUD_PROJECT` is set. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Model identifier used by `verigate.ai_parser` and reported by `/api/health`. |
| `PORT` | `8080` | HTTP server listen port. |

---

## 3. HTTP Endpoints & Response Models

| Method & Path | Request Body | Response Model / Shape | Behavior Notes |
| --- | --- | --- | --- |
| `GET /` | — | HTML (`static/index.html`) | Serves the frontend UI. |
| `GET /api/health` | — | `{"status": "ok", "gemini_configured": bool, "gemini_model": str}` | Reports service health and whether Vertex AI (`GOOGLE_CLOUD_PROJECT`) is configured. |
| `GET /api/presets` | — | `list[dict]` (`PRESET_TICKETS`) | Returns preset support tickets for UI/demo. |
| `GET /api/state` | — | `StateSnapshotOut` | Returns current orders, intents, provider refunds, execution events, and metrics. |
| `POST /api/reset` | — | `StateSnapshotOut` | Resets and reseeds SQLite DB with `SEED_ORDERS`, returns fresh `StateSnapshotOut`. |
| `POST /api/refunds/propose` | `ProposeRequest` | `ProposeResponseOut` | Parses ticket via `parse_ticket_to_proposal`, creates `refund_intents` row, optionally auto-approves/auto-dispatches within policy limits. |
| `POST /api/refunds/{intent_id}/approve` | `ApproveRequest` | `ActionResponseOut` | Records human approval (`approved_params_hash`) and optionally dispatches. |
| `POST /api/refunds/{intent_id}/dispatch` | `DispatchRequest` | `ActionResponseOut` | Returns HTTP `200` with the dispatch outcome (`200`, `504`, or `409`) in `dispatch_result.http_status`. An intent ineligible for dispatch returns HTTP `400`. |
| `POST /api/refunds/{intent_id}/reconcile` | — | `ActionResponseOut` | Checks the provider ledger for an `OUTCOME_UNKNOWN` intent. Returns HTTP `400` for other statuses and HTTP `404` for a missing intent. |
| `POST /api/naive/refund` | `NaiveRefundRequest` | `DispatchResultOut` | Calls mock provider with `idempotency_key=None` to demonstrate that naive retries create duplicate `provider_refunds` rows. |
| `POST /api/benchmark` | — | `BenchmarkReportOut` | Runs four synthetic cases and collects latency measurements using the fallback parser and an isolated temporary SQLite database. |

### Non-idempotent dispatch and reconciliation

`provider_idempotent` defaults to `true`. Setting it to `false` on propose, approve, or dispatch selects non-idempotent provider mode for the intent. Subsequent requests inherit the stored mode even when they use the default. In this mode the gateway omits the provider idempotency key. A dispatch of an already completed intent with matching parameters returns the stored receipt.

A provider `504` in non-idempotent mode sets the intent to `OUTCOME_UNKNOWN` and records `UPSTREAM_RESPONSE_LOST_NON_IDEMPOTENT` in `last_error`. The gateway logs `OUTCOME_UNKNOWN_RECONCILE_REQUIRED`. Switching to non-idempotent mode after a keyed dispatch committed with a lost response also requires reconciliation. While the outcome is unknown, dispatch returns `dispatch_result.http_status=409` and `error="BLIND_RETRY_BLOCKED_NON_IDEMPOTENT"` and logs `BLIND_RETRY_BLOCKED`.

Reconciliation checks the latest provider refund matching the intent's order, amount, and currency. A match sets the intent to `COMPLETED`, stores the receipt, and returns `replayed=true` with `RECONCILED_EXISTING_REFUND` recorded in the event log. If the ledger has no match, the intent returns to `APPROVED` for another dispatch, the result has `replayed=false` and `receipt_id=null`, and the gateway logs `RECONCILED_NOT_FOUND_SAFE_TO_RETRY`. Both outcomes clear `last_error` without creating a provider refund. The state metric `duplicate_refunds_prevented` counts `IDEMPOTENT_REPLAY` and `RECONCILED_EXISTING_REFUND` events.

### Synthetic benchmark

Each run seeds a temporary SQLite database and uses the deterministic fallback parser. The benchmark reports the naive duplicate payout, idempotent recovery of the same receipt, non-idempotent recovery through reconciliation, and the tampered replay and prompt injection guards. The guard case counts only attempts and rows from the tampered replay and injection requests, excluding its setup refund.

Latency covers 20 sequential propose-and-dispatch operations and 20 corresponding replays. The report gives each operation's median and nearest-rank p95 in milliseconds, rounded to two decimal places. The temporary database is discarded when the benchmark finishes.

---

## 4. SQLite Schema (WAL Mode, Integer Paise)

Database connections MUST enable SQLite WAL mode (`PRAGMA journal_mode=WAL;`) and store all monetary amounts as integer paise (`INTEGER`).

```sql
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_name TEXT NOT NULL,
    total_paise INTEGER NOT NULL,
    refunded_paise INTEGER NOT NULL,
    currency TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS refund_intents (
    intent_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    currency TEXT NOT NULL,
    reason TEXT NOT NULL,
    params_hash TEXT NOT NULL,
    approved_params_hash TEXT,
    status TEXT NOT NULL,
    attempt_count INTEGER NOT NULL,
    provider_receipt_id TEXT,
    last_error TEXT,
    parser_source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    provider_idempotent INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS provider_refunds (
    receipt_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    order_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL,
    currency TEXT NOT NULL,
    params_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS execution_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    intent_id TEXT,
    actor TEXT NOT NULL,
    event_type TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);
```

Initialization and reset add `provider_idempotent` to existing tables that lack it. Existing intents default to idempotent mode.
