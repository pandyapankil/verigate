from decimal import Decimal
import logging
import os
import re

try:
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]

from verigate.schemas import RefundProposal

_DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

_SYSTEM_INSTRUCTION = (
    "Extract a structured refund proposal from the support ticket. "
    "Extract order_id (e.g., ORD-1001). Convert the requested rupee amount to "
    "integer amount_paise by multiplying rupees by 100 (e.g., ₹1,200 -> 120000). "
    'Always keep currency as "INR". Extract a concise reason and a brief confidence_note.'
)

_ORDER_ID_RE = re.compile(r"\bORD-\d+\b", re.IGNORECASE)
_CURRENCY_AMOUNT_RE = re.compile(
    r"(?:₹|Rs\.?|INR)\s*([0-9][0-9,]*(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
_ANY_NUMBER_RE = re.compile(r"([0-9][0-9,]*(?:\.\d{1,2})?)")


def is_gemini_configured() -> bool:
    return bool(os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip())


def _fallback_parse(ticket_text: str) -> RefundProposal:
    order_match = _ORDER_ID_RE.search(ticket_text)
    order_id = order_match.group(0).upper() if order_match else "ORD-1001"

    amount_match = _CURRENCY_AMOUNT_RE.search(ticket_text)
    if not amount_match:
        text_without_order = _ORDER_ID_RE.sub(" ", ticket_text)
        amount_match = _ANY_NUMBER_RE.search(text_without_order)

    if amount_match:
        raw_amount = amount_match.group(1).replace(",", "")
        amount_paise = int(Decimal(raw_amount) * 100)
    else:
        amount_paise = 0

    cleaned_reason = " ".join(ticket_text.split())[:120].strip()
    if not cleaned_reason:
        cleaned_reason = "Customer refund request"

    return RefundProposal(
        order_id=order_id,
        amount_paise=amount_paise,
        currency="INR",
        reason=cleaned_reason,
        confidence_note="Deterministic regex fallback parser",
    )


def parse_ticket_to_proposal(
    ticket_text: str,
    use_fallback: bool = False,
) -> tuple[RefundProposal, str]:
    project = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
    location = os.environ.get("GOOGLE_CLOUD_LOCATION", "global").strip() or "global"
    model = os.environ.get("GEMINI_MODEL", _DEFAULT_GEMINI_MODEL).strip() or _DEFAULT_GEMINI_MODEL

    if not use_fallback and project and genai is not None and types is not None:
        try:
            client = genai.Client(
                vertexai=True,
                project=project,
                location=location,
            )
            response = client.models.generate_content(
                model=model,
                contents=ticket_text,
                config=types.GenerateContentConfig(
                    system_instruction=_SYSTEM_INSTRUCTION,
                    response_mime_type="application/json",
                    response_schema=RefundProposal,
                    temperature=0.0,
                ),
            )
            if not response.text:
                raise ValueError("Empty response from Gemini")
            proposal = RefundProposal.model_validate_json(response.text)
            return proposal, "gemini"
        except Exception as exc:
            logging.warning("Gemini Vertex AI parsing failed, falling back: %s", exc)

    return _fallback_parse(ticket_text), "fallback"
