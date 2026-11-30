import sqlite3
from contextlib import nullcontext
from uuid import uuid4

from verigate.db import utc_now
from verigate.schemas import DispatchResultOut


def find_provider_refund(
    conn: sqlite3.Connection, order_id: str, amount_paise: int, currency: str
) -> dict | None:
    row = conn.execute(
        """
        SELECT * FROM provider_refunds
        WHERE order_id = ? AND amount_paise = ? AND currency = ?
        ORDER BY created_at DESC, rowid DESC
        LIMIT 1
        """,
        (order_id, amount_paise, currency),
    ).fetchone()
    return dict(row) if row is not None else None


def process_provider_refund(
    conn: sqlite3.Connection,
    idempotency_key: str | None,
    order_id: str,
    amount_paise: int,
    currency: str,
    params_hash: str,
    fault_mode: str,
) -> DispatchResultOut:
    # Gateway dispatch owns the transaction when it updates the intent and ledger together.
    with (nullcontext() if conn.in_transaction else conn):
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if idempotency_key is not None:
            existing = conn.execute(
                "SELECT receipt_id, params_hash FROM provider_refunds WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                if existing["params_hash"] == params_hash:
                    return DispatchResultOut(
                        ok=True,
                        http_status=200,
                        replayed=True,
                        receipt_id=existing["receipt_id"],
                        detail="Idempotent replay: returned original receipt without creating a second refund",
                    )
                return DispatchResultOut(
                    ok=False,
                    http_status=409,
                    replayed=False,
                    error="IDEMPOTENCY_PARAM_MISMATCH",
                    detail="Same Idempotency-Key reused with altered refund parameters",
                )

        receipt_id = f"rcpt_{uuid4().hex[:10]}"
        conn.execute(
            """
            INSERT INTO provider_refunds (
                receipt_id, idempotency_key, order_id, amount_paise, currency, params_hash, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (receipt_id, idempotency_key, order_id, amount_paise, currency, params_hash, utc_now()),
        )
        conn.execute(
            "UPDATE orders SET refunded_paise = refunded_paise + ? WHERE order_id = ?",
            (amount_paise, order_id),
        )

    if fault_mode == "drop_after_commit":
        return DispatchResultOut(
            ok=False,
            http_status=504,
            replayed=False,
            receipt_id=None,
            error="UPSTREAM_RESPONSE_LOST_AFTER_COMMIT",
            detail="Provider committed refund row, then connection dropped before response reached gateway",
        )
    return DispatchResultOut(
        ok=True,
        http_status=200,
        replayed=False,
        receipt_id=receipt_id,
        detail="Refund committed and settled",
    )
