# VeriGate — Deterministic Refund Execution Gateway for Agentic DPI

**BUILD 2036 — Frontier 03: Digital Infrastructure**

AI support agents can parse customer tickets into refund parameters, but LLM text guardrails cannot prevent duplicate payouts when a payment provider commits a write and drops the HTTP response (`504`). **VeriGate** sits between the AI proposal layer and downstream financial write-APIs, enforcing deterministic policy limits, cryptographic approval binding, durable intent IDs, provider-side idempotency, and safe reconciliation for legacy non-idempotent rails.

- **Live Cloud Run Demo:** https://verigate-rawkpsrlva-el.a.run.app
- **Health Check:** https://verigate-rawkpsrlva-el.a.run.app/api/health
- **AI Runtime:** Google Cloud Vertex AI (`google-genai` SDK with `vertexai=True`, `gemini-3.5-flash-lite`, authenticated via IAM / Application Default Credentials — zero static API keys on Cloud Run) with an automatic deterministic regex fallback (`use_fallback=True` or when `GOOGLE_CLOUD_PROJECT` is unset).

---

## Architecture: Gateway vs. Payment Provider Boundary

VeriGate separates untrusted AI ticket parsing from deterministic execution state and the payment provider ledger inside an isolated SQLite WAL-mode boundary (`INTEGER` paise arithmetic throughout):

```text
  Support Ticket
        │
        ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  1. AI Proposal Layer (verigate/ai_parser.py)                              │
│     • Vertex AI Gemini (gemini-3.5-flash-lite, temperature=0.0,            │
│       structured JSON schema -> RefundProposal) via IAM/ADC                │
│     • Automatic deterministic regex fallback when offline or forced        │
└───────────────────────────────────┬────────────────────────────────────────┘
                                    │ RefundProposal(order_id, amount_paise, currency)
                                    ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  2. VeriGate Deterministic Gateway (verigate/gateway.py)                   │
│     • Policy Check: order exists, currency matches, amount > 0 & <= rem.   │
│     • Auto-Approve <= ₹2,000 (200,000 paise); > ₹2,000 -> PENDING_APPROVAL │
│     • Parameter Hash Binding: params_hash = sha256(order|paise|ccy)[:16]   │
│     • Durable Intent: intent_id = "intent_<uuid>" persisted BEFORE call    │
│     • At-Least-Once Dispatch: retries reuse same intent_id; legacy mode    │
│       blocks blind retries on 504 (OUTCOME_UNKNOWN -> 409) until reconcile │
└───────────────────────────────────┬────────────────────────────────────────┘
                                    │
        ════════════════════════════╪════════════════════════════
          GATEWAY / PROVIDER BOUNDARY (Idempotency-Key = intent_id)
        ════════════════════════════╪════════════════════════════
                                    ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  3. Mock Payment Provider Ledger (verigate/provider.py)                    │
│     • provider_refunds table with UNIQUE(idempotency_key)                  │
│     • Same key + matching params_hash  -> 200 Idempotent Replay (1 row)    │
│     • Same key + altered params_hash   -> 409 IDEMPOTENCY_PARAM_MISMATCH   │
│     • Fault Injection (drop_after_commit) -> commits row, drops 504        │
│     • Legacy Non-Idempotent Mode (idempotency_key = NULL) -> reconciled    │
│       via find_provider_refund() before any retry is allowed               │
└────────────────────────────────────────────────────────────────────────────┘
```

---

## Deterministic Invariants Implemented (`gateway.py` & `provider.py`)

1. **Integer-Paise Policy Gate & Injection Rejection (`_policy_rejection` in `verigate/gateway.py`):**
   Every AI-parsed `RefundProposal` is validated deterministically against SQLite `orders` before any write can occur: the order must exist, `currency` must match, `amount_paise` must be strictly positive, and `amount_paise <= (total_paise - refunded_paise)`. Prompt-injected tickets requesting amounts above remaining order balance (e.g., `₹50,000` on `ORD-1004` with `₹1,000` remaining) are marked `REJECTED` (`POLICY_REJECTED`) with zero provider rows written.

2. **Human Approval & Cryptographic Parameter Hash Binding (`compute_params_hash`, `approve_intent`):**
   VeriGate computes `params_hash = sha256(f"{order_id}|{amount_paise}|{currency}").hexdigest()[:16]`. Refunds up to `AUTO_APPROVE_LIMIT_PAISE` (`200000` paise = `₹2,000`) are auto-approved with `approved_params_hash = params_hash`. Refunds above `₹2,000` pause in `PENDING_APPROVAL` until `POST /api/refunds/{intent_id}/approve` records `approved_params_hash`. `dispatch_intent` refuses execution (`HTTP 400`) unless `approved_params_hash == params_hash` and the intent is in an eligible state.

3. **At-Least-Once Durable Intent Delivery + Provider `UNIQUE(idempotency_key)` + `409` Tamper Guard:**
   The gateway persists each `intent_id` in `refund_intents` inside a `BEGIN IMMEDIATE` SQLite WAL transaction before dispatching. Delivery from gateway to provider is **at-least-once**: if `fault_mode="drop_after_commit"` commits the provider row and drops the response (`504 UPSTREAM_RESPONSE_LOST_AFTER_COMMIT`), the intent stays in `DISPATCHING` and retries reuse the exact same `intent_id` as `idempotency_key`. On the provider side (`process_provider_refund` in `verigate/provider.py`), `provider_refunds.idempotency_key` is `UNIQUE`:
   - Matching `params_hash` returns `200` (`replayed=True`) with the original `receipt_id` (`IDEMPOTENT_REPLAY`) without inserting a duplicate row or double-debiting `orders.refunded_paise`.
   - Altered `params_hash` (e.g., `tamper_amount_paise`) is rejected with `409 IDEMPOTENCY_PARAM_MISMATCH`.
   - Under concurrent retry bursts (verified with 5 parallel workers in `tests/test_verigate.py`), SQLite WAL + `BEGIN IMMEDIATE` guarantees one provider row and one identical receipt.

4. **`OUTCOME_UNKNOWN` Reconciliation for Non-Idempotent Providers (`POST /api/refunds/{intent_id}/reconcile`):**
   When `provider_idempotent=False` (simulating a legacy bank/UPI rail without idempotency keys), `gateway.py` omits the idempotency key (`idempotency_key=None`) and guards against key-dropping after a committed keyed attempt. If a `504` occurs in non-idempotent mode:
   - The gateway transitions the intent to `OUTCOME_UNKNOWN` (`UPSTREAM_RESPONSE_LOST_NON_IDEMPOTENT`) and blocks all blind `/dispatch` retries with `409 BLIND_RETRY_BLOCKED_NON_IDEMPOTENT`.
   - Calling `POST /api/refunds/{intent_id}/reconcile` (`reconcile_intent` in `verigate/gateway.py` + `find_provider_refund` in `verigate/provider.py`) checks the provider ledger by `(order_id, amount_paise, currency)`. If a committed row exists, it closes the intent as `COMPLETED` with the recovered `receipt_id` (`RECONCILED_EXISTING_REFUND`); if no row exists, it resets the intent to `APPROVED` (`RECONCILED_NOT_FOUND_SAFE_TO_RETRY`) so a single safe retry can proceed.

---

## Measured Verification (Local Synthetic Benchmark)

All 11 automated tests in `tests/test_verigate.py` pass against an isolated temporary SQLite database (`11 passed, 2 warnings in 1.36s`), covering naive duplicate payouts, auto-approve, human approval hash binding, prompt injection rejection, `504` commit-before-drop idempotent recovery, `409` parameter-tamper rejection, 5-thread concurrent retry bursts, `OUTCOME_UNKNOWN` blind-retry blocking + ledger reconciliation (both found and not-found paths), and isolated `/api/benchmark` execution.

### Synthetic Local Benchmark (Measured)

> **Note:** Local synthetic benchmark executed via `pytest -v -s` using FastAPI `TestClient`, SQLite WAL on local disk, and `use_fallback=True` (deterministic regex parser). These numbers measure gateway + ledger execution overhead excluding external LLM network latency.

| Operation | Samples | Median (ms) | p95 (ms) |
| --- | ---: | ---: | ---: |
| Propose + Dispatch (`use_fallback=True`) | 20 | 5.56 | 7.74 |
| Idempotent Replay (`/dispatch`) | 20 | 4.66 | 8.49 |
| End-to-End Propose + Dispatch + Replay | 20 | 10.19 | 16.01 |

**Test suite summary:** `11 passed, 2 warnings in 1.36s` (`pytest -v -s`).

---

## Local Setup, Vertex AI & Pytest Commands

### 1. Install Dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Run the Automated Test Suite & Synthetic Benchmark

```bash
pytest -v -s
```

### 3. Run Locally with Deterministic Fallback (No GCP Credentials Required)

```bash
uvicorn verigate.main:app --host 0.0.0.0 --port 8080
```

Open `http://localhost:8080` in your browser. `/api/health` will report `"gemini_configured": false` and the parser will cleanly use the deterministic regex fallback.

### 4. Run Locally with Google Cloud Vertex AI (IAM / ADC — No Static API Keys)

```bash
gcloud auth application-default login
export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
export GOOGLE_CLOUD_LOCATION="global"
export GEMINI_MODEL="gemini-3.5-flash-lite"

uvicorn verigate.main:app --host 0.0.0.0 --port 8080
```

### 5. Deploy to Google Cloud Run

```bash
./deploy.sh
```

`deploy.sh` deploys from source to Cloud Run (`asia-south1`, `512Mi`, `--max-instances 1`) with `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION=global`, and `GEMINI_MODEL=gemini-3.5-flash-lite` authenticated via the Cloud Run service account's IAM permissions.
