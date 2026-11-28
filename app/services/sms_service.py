"""Briq (Karibu) SMS integration.

Docs: https://docs.briq.tz — POST /v1/message/send-instant with the X-API-Key header.
There is no sandbox: every successful call sends a real SMS and uses credit.
"""
import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def is_configured() -> bool:
    return bool(settings.BRIQ_API_KEY and settings.BRIQ_SENDER_ID)


def _error_message(status_code: int, body) -> str:
    if isinstance(body, dict):
        errors = body.get("errors")
        if errors:
            return f"HTTP {status_code}: {errors[0].get('code')} - {errors[0].get('message')}"
        detail = body.get("detail")
        if isinstance(detail, dict):
            return f"HTTP {status_code}: {detail.get('error') or detail.get('message')}"
        if body.get("message"):
            return f"HTTP {status_code}: {body['message']}"
    return f"HTTP {status_code}"


def send_sms(phone: str, message: str) -> dict:
    """Send one SMS. Returns {"sent": bool, "job_id": str | None, "error": str | None}."""
    if not is_configured():
        return {"sent": False, "job_id": None,
                "error": "Briq is not configured (BRIQ_API_KEY / BRIQ_SENDER_ID missing in .env)"}
    try:
        resp = httpx.post(
            settings.BRIQ_BASE_URL.rstrip("/") + "/v1/message/send-instant",
            headers={"X-API-Key": settings.BRIQ_API_KEY, "Content-Type": "application/json"},
            json={"content": message, "recipients": [phone], "sender_id": settings.BRIQ_SENDER_ID},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        logger.warning("Briq network error: %s", exc)
        return {"sent": False, "job_id": None, "error": f"Network error: {exc}"}
    try:
        body = resp.json()
    except ValueError:
        body = None
    if resp.status_code == 200 and isinstance(body, dict) and body.get("success"):
        return {"sent": True, "job_id": body.get("job_id"), "error": None}
    error = _error_message(resp.status_code, body)
    logger.warning("Briq SMS to %s failed: %s", phone, error)
    return {"sent": False, "job_id": None, "error": error}
