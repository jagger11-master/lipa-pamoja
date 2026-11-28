"""Snippe Payments API client (API version 2026-01-25).

Docs: https://docs.snippe.sh/docs/2026-01-25 (see .claude/skills/snippe-integration).
Endpoints used:
  POST /v1/payments                    create a mobile-money payment (USSD push)
  GET  /v1/payments/{reference}        payment status
  POST /v1/payments/{reference}/push   re-trigger the USSD push

Responses are normalised to the collection shape used by payment_service:
  {"id": reference, "status": PAYMENT_ACCEPTED | PAYMENT_FAILED | PAYMENT_EXPIRED | PENDING_ACK,
   "statusCode": <snippe status>, "amount": int, "reference": <our payment id or None>}
"""
import hashlib
import hmac
import time
from typing import Optional

import httpx

from app.config import settings

MIN_AMOUNT = 500  # Snippe minimum for payments; no maximum is documented

STATUS_MAP = {
    "completed": "PAYMENT_ACCEPTED",
    "failed": "PAYMENT_FAILED",
    "voided": "PAYMENT_FAILED",
    "expired": "PAYMENT_EXPIRED",
    "pending": "PENDING_ACK",
}


class SnippeError(Exception):
    def __init__(self, status_code: int, reason: str, message: Optional[str] = None):
        self.status_code = status_code
        self.reason = reason
        self.message = message or reason
        super().__init__(f"Snippe {status_code} {reason}: {self.message}")


def is_configured() -> bool:
    return bool(settings.SNIPPE_API_KEY and settings.SNIPPE_CUSTOMER_EMAIL)


def _request(method: str, path: str, json: Optional[dict] = None, idempotency_key: Optional[str] = None) -> dict:
    if not settings.SNIPPE_API_KEY:
        raise SnippeError(503, "NOT_CONFIGURED", "SNIPPE_API_KEY is not set in .env")
    headers = {"Authorization": f"Bearer {settings.SNIPPE_API_KEY}", "Content-Type": "application/json"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    try:
        resp = httpx.request(method, settings.SNIPPE_BASE_URL.rstrip("/") + path,
                             headers=headers, json=json, timeout=30)
    except httpx.HTTPError as exc:
        raise SnippeError(502, "NETWORK_ERROR", str(exc)) from exc
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code >= 400 or body.get("status") == "error":
        raise SnippeError(resp.status_code, body.get("error_code") or "HTTP_ERROR", body.get("message"))
    return body.get("data") or {}


def _amount(value) -> int:
    if isinstance(value, dict):
        return int(value.get("value") or 0)
    return int(value or 0)


def normalise(data: dict) -> dict:
    raw = (data.get("status") or "").lower()
    metadata = data.get("metadata") or {}
    return {
        "id": data.get("reference"),
        "status": STATUS_MAP.get(raw, "PAYMENT_FAILED" if raw else "PENDING_ACK"),
        "statusCode": raw.upper() or None,
        "amount": _amount(data.get("amount")),
        "reference": metadata.get("payment_id"),
    }


def _split_name(name: Optional[str]) -> tuple[str, str]:
    parts = (name or "").split()
    if not parts:
        return "Customer", "One Trust"
    return parts[0], " ".join(parts[1:]) or parts[0]


def create_payment(*, idempotency_key: str, reference: str, msisdn: str, amount: int,
                   customer_name: Optional[str], group_id: str, webhook_url: Optional[str]) -> dict:
    if not settings.SNIPPE_CUSTOMER_EMAIL:
        raise SnippeError(503, "NOT_CONFIGURED",
                          "SNIPPE_CUSTOMER_EMAIL is not set in .env (Snippe requires a customer email)")
    firstname, lastname = _split_name(customer_name)
    body = {
        "payment_type": "mobile",
        "details": {"amount": amount, "currency": "TZS"},
        "phone_number": msisdn,
        "customer": {"firstname": firstname, "lastname": lastname, "email": settings.SNIPPE_CUSTOMER_EMAIL},
        "metadata": {"payment_id": reference, "group_id": group_id},
    }
    if webhook_url and webhook_url.startswith("https://"):
        body["webhook_url"] = webhook_url  # Snippe rejects non-HTTPS webhook URLs
    return normalise(_request("POST", "/v1/payments", json=body, idempotency_key=idempotency_key))


def get_payment(reference: str) -> dict:
    return normalise(_request("GET", f"/v1/payments/{reference}"))


def repush(reference: str) -> None:
    """Ask Snippe to send the USSD prompt to the customer's phone again."""
    _request("POST", f"/v1/payments/{reference}/push")


def verify_webhook(raw_body: bytes, timestamp: Optional[str], signature: Optional[str],
                   max_age: int = 300) -> bool:
    """HMAC-SHA256 over "{timestamp}.{raw_body}" with the webhook signing key; rejects stale events."""
    secret = settings.SNIPPE_WEBHOOK_SECRET
    if not (secret and timestamp and signature):
        return False
    try:
        if time.time() - int(timestamp) > max_age:
            return False
    except ValueError:
        return False
    message = timestamp.encode() + b"." + raw_body
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
