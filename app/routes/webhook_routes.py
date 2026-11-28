"""Webhook routes for payment provider callbacks."""
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.payment import Payment
from app.schemas.payment_schema import TemboCallback
from app.services import payment_service as provider
from app.services import snippe_client

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


def _verify_and_apply(db: Session, payment: Payment, collection_id: str) -> dict:
    """Re-fetch the payment from the provider (the source of truth) and apply it."""
    try:
        verified = provider.get_collection(collection_id)
    except provider.TemboError as exc:
        # Non-2xx makes the provider retry later.
        raise HTTPException(status_code=502, detail=f"Could not verify payment with provider: {exc.reason}")
    if verified.get("reference") and verified["reference"] != payment.id:
        logger.warning("Provider payment %s does not belong to payment %s", collection_id, payment.id)
        return {"message": "Payment does not match our records, ignored"}
    outcome = provider.finalize(db, payment, verified)
    logger.info("Callback %s -> %s (%s)", collection_id, outcome, payment.status.value)
    return {"message": "Processed", "outcome": outcome, "status": payment.status.value}


@router.post("/snippe")
async def snippe_webhook(request: Request, db: Session = Depends(get_db)):
    """
    Snippe payment webhook.

    The HMAC-SHA256 signature (X-Webhook-Signature over "{timestamp}.{raw body}") and the
    timestamp (max 5 minutes old) are checked when SNIPPE_WEBHOOK_SECRET is set. In every
    case the payment is re-fetched from Snippe before anything is recorded, and final
    statuses never change, so duplicate deliveries are harmless.
    """
    raw = await request.body()
    if settings.SNIPPE_WEBHOOK_SECRET and not snippe_client.verify_webhook(
        raw, request.headers.get("X-Webhook-Timestamp"), request.headers.get("X-Webhook-Signature")
    ):
        raise HTTPException(status_code=400, detail="Invalid or expired webhook signature")
    try:
        event = json.loads(raw)
        reference = event["data"]["reference"]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=400, detail="Malformed webhook payload")

    if not str(event.get("type", "")).startswith("payment."):
        return {"message": "Event type ignored"}
    payment = db.query(Payment).filter(Payment.provider_reference == reference).first()
    if not payment:
        logger.warning("Snippe webhook for unknown payment %s ignored", reference)
        return {"message": "Unknown payment, ignored"}
    return _verify_and_apply(db, payment, reference)


@router.post("/payment")
def payment_webhook(payload: TemboCallback, db: Session = Depends(get_db)):
    """
    Tembo collection callback.

    Tembo does not sign callbacks, so the payload's status is never trusted: the
    collection is re-fetched from Tembo with our own credentials before anything is
    recorded. Repeated callbacks are harmless (final statuses never change).
    """
    payment = db.query(Payment).filter(Payment.provider_reference == payload.id).first()
    if not payment and payload.idempotencyKey:
        payment = db.query(Payment).filter(Payment.idempotency_key == payload.idempotencyKey).first()
    if not payment:
        logger.warning("Callback for unknown Tembo collection %s ignored", payload.id)
        return {"message": "Unknown collection, ignored"}
    return _verify_and_apply(db, payment, payload.id)
