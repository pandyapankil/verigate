from typing import Literal

from pydantic import BaseModel


class RefundProposal(BaseModel):
    order_id: str
    amount_paise: int
    currency: str = "INR"
    reason: str
    confidence_note: str


class ProposeRequest(BaseModel):
    ticket_text: str
    use_fallback: bool = False
    auto_dispatch: bool = False
    fault_mode: Literal["none", "drop_after_commit"] = "none"
    provider_idempotent: bool = True


class ApproveRequest(BaseModel):
    reviewer: str = "ops-lead"
    auto_dispatch: bool = True
    fault_mode: Literal["none", "drop_after_commit"] = "none"
    provider_idempotent: bool = True


class DispatchRequest(BaseModel):
    fault_mode: Literal["none", "drop_after_commit"] = "none"
    tamper_amount_paise: int | None = None
    provider_idempotent: bool = True


class NaiveRefundRequest(BaseModel):
    order_id: str
    amount_paise: int
    currency: str = "INR"
    fault_mode: Literal["none", "drop_after_commit"] = "none"


class DispatchResultOut(BaseModel):
    ok: bool
    http_status: int
    replayed: bool = False
    receipt_id: str | None = None
    error: str | None = None
    detail: str | None = None


class OrderOut(BaseModel):
    order_id: str
    customer_name: str
    total_paise: int
    refunded_paise: int
    remaining_paise: int
    currency: str
    status: str


class RefundIntentOut(BaseModel):
    intent_id: str
    order_id: str
    amount_paise: int
    currency: str
    reason: str
    params_hash: str
    approved_params_hash: str | None
    status: str
    attempt_count: int
    provider_receipt_id: str | None
    last_error: str | None
    parser_source: str
    created_at: str
    updated_at: str
    provider_idempotent: bool = True


class ProviderRefundOut(BaseModel):
    receipt_id: str
    idempotency_key: str | None
    order_id: str
    amount_paise: int
    currency: str
    params_hash: str
    created_at: str


class ExecutionEventOut(BaseModel):
    id: int
    intent_id: str | None
    actor: str
    event_type: str
    detail: str
    created_at: str


class MetricsOut(BaseModel):
    total_attempts: int
    provider_refund_rows: int
    duplicate_refunds_prevented: int


class StateSnapshotOut(BaseModel):
    orders: list[OrderOut]
    intents: list[RefundIntentOut]
    provider_refunds: list[ProviderRefundOut]
    events: list[ExecutionEventOut]
    metrics: MetricsOut


class ProposeResponseOut(BaseModel):
    intent: RefundIntentOut
    parser_source: str
    dispatch_result: DispatchResultOut | None = None


class ActionResponseOut(BaseModel):
    intent: RefundIntentOut
    dispatch_result: DispatchResultOut | None = None


class BenchmarkCaseOut(BaseModel):
    name: str
    attempts: int
    provider_rows: int
    duplicates: int
    status: str
    passed: bool


class BenchmarkLatencyOut(BaseModel):
    samples: int
    propose_dispatch_median_ms: float
    propose_dispatch_p95_ms: float
    replay_median_ms: float
    replay_p95_ms: float


class BenchmarkReportOut(BaseModel):
    synthetic_label: str
    cases: list[BenchmarkCaseOut]
    latency: BenchmarkLatencyOut
