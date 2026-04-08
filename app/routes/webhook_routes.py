"""Webhook routes for payment provider callbacks."""
import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.payment import Payment, PaymentRecordStatus
from app.models.participant import Participant, PaymentStatus
from app.models.group import GroupBill, GroupStatus
from app.schemas.payment_schema import WebhookPayload

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


def _update_group_progress(db: Session, group_id: str) -> None:
    """Recalculate group status (PAID, PARTIAL, OPEN) based on participants."""
    participants = (
        db.query(Participant)
        .filter(Participant.group_id == group_id)
        .all()
    )
    paid_count = sum(1 for p in participants if p.payment_status == PaymentStatus.PAID)
    total = len(participants)

    group = db.query(GroupBill).filter(GroupBill.id == group_id).first()
    if not group:
        return

    if paid_count == total:
        group.status = GroupStatus.PAID
    elif paid_count > 0:
        group.status = GroupStatus.PARTIAL
    else:
        group.status = GroupStatus.OPEN


@router.post("/payment")
def payment_webhook(payload: WebhookPayload, db: Session = Depends(get_db)):
    """
    Simulate payment callback from Tembo/Snippe.

    Idempotent: repeated SUCCESS for same provider_reference is a no-op.
    """
    payment = (
        db.query(Payment)
        .filter(Payment.provider_reference == payload.provider_reference)
        .first()
    )
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")

    if payment.status == PaymentRecordStatus.SUCCESS:
        return {"message": "Already processed", "status": "SUCCESS"}

    if payload.status.upper() == "SUCCESS":
        payment.status = PaymentRecordStatus.SUCCESS

        participant = db.query(Participant).filter(Participant.id == payment.participant_id).first()
        if participant:
            participant.amount_paid = participant.amount_due
            participant.payment_status = PaymentStatus.PAID

        _update_group_progress(db, payment.group_id)
        db.commit()
        logger.info("Payment %s marked SUCCESS", payload.provider_reference)
        return {"message": "Payment recorded", "status": "SUCCESS"}

    if payload.status.upper() == "FAILED":
        payment.status = PaymentRecordStatus.FAILED
        db.commit()
        return {"message": "Payment marked failed", "status": "FAILED"}

    return {"message": "Unknown status", "status": payload.status}
