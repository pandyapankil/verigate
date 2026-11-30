import sqlite3
from contextlib import closing
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException

from verigate.ai_parser import parse_ticket_to_proposal
from verigate.db import get_connection, utc_now
from verigate.fixtures import AUTO_APPROVE_LIMIT_PAISE
from verigate.provider import process_provider_refund
from verigate.schemas import (
    ActionResponseOut,
    ApproveRequest,
    DispatchRequest,
    DispatchResultOut,
    ExecutionEventOut,
    MetricsOut,
    NaiveRefundRequest,
    OrderOut,
    ProposeRequest,
    ProposeResponseOut,
    ProviderRefundOut,
    RefundIntentOut,
    RefundProposal,
    StateSnapshotOut,
)


def compute_params_hash(order_id: str, amount_paise: int, currency: str) -> str:
    return sha256(f"{order_id}|{amount_paise}|{currency}".encode()).hexdigest()[:16]


def _log_event(
    conn: sqlite3.Connection,
    intent_id: str | None,
    actor: str,
    event_type: str,
    detail: str,
) -> None:
    conn.execute(
        """
        INSERT INTO execution_events (intent_id, actor, event_type, detail, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (intent_id, actor, event_type, detail, utc_now()),
    )


def _get_intent(conn: sqlite3.Connection, intent_id: str) -> RefundIntentOut:
    row = conn.execute(
        "SELECT * FROM refund_intents WHERE intent_id = ?", (intent_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Refund intent not found")
    return RefundIntentOut(**dict(row))


def _policy_rejection(conn: sqlite3.Connection, proposal: RefundProposal) -> str | None:
    order = conn.execute(
        "SELECT * FROM orders WHERE order_id = ?", (proposal.order_id,)
    ).fetchone()
    if order is None:
        return f"Order {proposal.order_id} not found"
    if proposal.currency != order["currency"]:
        return f"Refund currency must match order currency {order['currency']}"
    if proposal.amount_paise <= 0:
        return "Refund amount must be positive"
    remaining_paise = order["total_paise"] - order["refunded_paise"]
    if proposal.amount_paise > remaining_paise:
        return f"Refund amount exceeds the remaining {remaining_paise} paise"
    return None


def propose_refund(req: ProposeRequest) -> ProposeResponseOut:
    proposal, parser_source = parse_ticket_to_proposal(
        req.ticket_text, use_fallback=req.use_fallback
    )
    intent_id = f"intent_{uuid4().hex}"
    params_hash = compute_params_hash(proposal.order_id, proposal.amount_paise, proposal.currency)

    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _log_event(conn, intent_id, "LLM", "PROPOSAL_PARSED", f"{parser_source}: {proposal.confidence_note}")
        rejection = _policy_rejection(conn, proposal)
        approved_params_hash = None
        if rejection is not None:
            status = "REJECTED"
            event_type = "POLICY_REJECTED"
            detail = rejection
        elif proposal.amount_paise <= AUTO_APPROVE_LIMIT_PAISE:
            status = "APPROVED"
            approved_params_hash = params_hash
            event_type = "POLICY_AUTO_APPROVED"
            detail = f"Auto-approved refund with parameters hash {params_hash}"
        else:
            status = "PENDING_APPROVAL"
            event_type = "POLICY_HOLD_FOR_APPROVAL"
            detail = f"Refund exceeds auto-approval limit of {AUTO_APPROVE_LIMIT_PAISE} paise"

        now = utc_now()
        conn.execute(
            """
            INSERT INTO refund_intents (
                intent_id, order_id, amount_paise, currency, reason, params_hash,
                approved_params_hash, status, attempt_count, parser_source, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                intent_id, proposal.order_id, proposal.amount_paise, proposal.currency,
                proposal.reason, params_hash, approved_params_hash, status, parser_source, now, now,
            ),
        )
        _log_event(conn, intent_id, "GATEWAY", event_type, detail)
        intent = _get_intent(conn, intent_id)

    if status == "APPROVED" and req.auto_dispatch:
        action = dispatch_intent(intent_id, DispatchRequest(fault_mode=req.fault_mode))
        return ProposeResponseOut(
            intent=action.intent, parser_source=parser_source, dispatch_result=action.dispatch_result
        )
    return ProposeResponseOut(intent=intent, parser_source=parser_source)


def approve_intent(intent_id: str, req: ApproveRequest) -> ActionResponseOut:
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        intent = _get_intent(conn, intent_id)
        if intent.status != "PENDING_APPROVAL":
            raise HTTPException(status_code=400, detail="Refund intent is not pending approval")
        conn.execute(
            """
            UPDATE refund_intents
            SET approved_params_hash = params_hash, status = 'APPROVED', updated_at = ?
            WHERE intent_id = ?
            """,
            (utc_now(), intent_id),
        )
        _log_event(
            conn, intent_id, "HUMAN", "APPROVED_WITH_HASH_BINDING",
            f"{req.reviewer} approved refund with parameters hash {intent.params_hash}",
        )
        intent = _get_intent(conn, intent_id)

    if req.auto_dispatch:
        return dispatch_intent(intent_id, DispatchRequest(fault_mode=req.fault_mode))
    return ActionResponseOut(intent=intent)


def dispatch_intent(intent_id: str, req: DispatchRequest) -> ActionResponseOut:
    with closing(get_connection()) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            updated = conn.execute(
                """
                UPDATE refund_intents
                SET attempt_count = attempt_count + 1,
                    status = CASE WHEN status = 'COMPLETED' THEN status ELSE 'DISPATCHING' END,
                    updated_at = ?
                WHERE intent_id = ? AND status IN ('APPROVED', 'DISPATCHING', 'COMPLETED')
                    AND approved_params_hash = params_hash
                """,
                (utc_now(), intent_id),
            )
            if updated.rowcount == 0:
                raise HTTPException(status_code=400, detail="Refund intent is not approved for dispatch")
            intent = _get_intent(conn, intent_id)

        amount_paise = intent.amount_paise
        if req.tamper_amount_paise is not None:
            amount_paise = req.tamper_amount_paise
        dispatch_hash = compute_params_hash(intent.order_id, amount_paise, intent.currency)
        result = process_provider_refund(
            conn, intent_id, intent.order_id, amount_paise, intent.currency, dispatch_hash, req.fault_mode
        )

        with conn:
            conn.execute("BEGIN IMMEDIATE")
            now = utc_now()
            if result.ok:
                event_type = "IDEMPOTENT_REPLAY" if result.replayed else "SETTLED"
                conn.execute(
                    """
                    UPDATE refund_intents
                    SET status = 'COMPLETED', provider_receipt_id = ?, last_error = NULL, updated_at = ?
                    WHERE intent_id = ?
                    """,
                    (result.receipt_id, now, intent_id),
                )
            elif result.http_status == 504:
                event_type = "RESPONSE_LOST_504"
                # A concurrent replay may already have completed the intent.
                conn.execute(
                    """
                    UPDATE refund_intents SET last_error = ?, updated_at = ?
                    WHERE intent_id = ? AND status = 'DISPATCHING'
                    """,
                    (result.error, now, intent_id),
                )
            else:
                event_type = "PARAM_MISMATCH_409"
                conn.execute(
                    "UPDATE refund_intents SET last_error = ?, updated_at = ? WHERE intent_id = ?",
                    (result.error, now, intent_id),
                )
            _log_event(conn, intent_id, "PROVIDER", event_type, result.detail or event_type)
            intent = _get_intent(conn, intent_id)

    return ActionResponseOut(intent=intent, dispatch_result=result)


def naive_refund(req: NaiveRefundRequest) -> DispatchResultOut:
    params_hash = compute_params_hash(req.order_id, req.amount_paise, req.currency)
    with closing(get_connection()) as conn:
        result = process_provider_refund(
            conn, None, req.order_id, req.amount_paise, req.currency, params_hash, req.fault_mode
        )
        _log_event(
            conn, None, "PROVIDER", "NAIVE_REFUND_ATTEMPT",
            f"{req.order_id}, {req.amount_paise} paise, provider HTTP {result.http_status}: {result.detail}",
        )
    return result


def get_state_snapshot() -> StateSnapshotOut:
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN")
        orders = [
            OrderOut(**dict(row))
            for row in conn.execute(
                "SELECT *, total_paise - refunded_paise AS remaining_paise FROM orders ORDER BY order_id"
            )
        ]
        intents = [
            RefundIntentOut(**dict(row))
            for row in conn.execute("SELECT * FROM refund_intents ORDER BY created_at, intent_id")
        ]
        provider_refunds = [
            ProviderRefundOut(**dict(row))
            for row in conn.execute("SELECT * FROM provider_refunds ORDER BY created_at, receipt_id")
        ]
        events = [
            ExecutionEventOut(**dict(row))
            for row in conn.execute("SELECT * FROM execution_events ORDER BY id")
        ]

    return StateSnapshotOut(
        orders=orders,
        intents=intents,
        provider_refunds=provider_refunds,
        events=events,
        metrics=MetricsOut(
            total_attempts=sum(intent.attempt_count for intent in intents),
            provider_refund_rows=len(provider_refunds),
            duplicate_refunds_prevented=sum(event.event_type == "IDEMPOTENT_REPLAY" for event in events),
        ),
    )
