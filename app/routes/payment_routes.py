"""Payment API routes (real Tembo mobile-money collections)."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.group import GroupBill
from app.models.participant import Participant
from app.models.payment import Payment, PaymentRecordStatus
from app.schemas.payment_schema import (
    PaymentInitiateRequest,
    PaymentInitiateResponse,
    PaymentStatusResponse,
)
from app.services import payment_service as tembo
from app.services.qr_service import generate_qr_png, get_payment_qr_url

router = APIRouter(prefix="/payments", tags=["Payments"])


@router.post("/initiate", response_model=PaymentInitiateResponse)
def initiate_payment_link(payload: PaymentInitiateRequest, db: Session = Depends(get_db)):
    """
    Send a real mobile-money payment request (USSD push via Tembo) to a participant.

    The customer approves it on their phone with their PIN. The result arrives via the
    Tembo callback (`/webhooks/payment`) or by polling `GET /payments/{transaction_id}/status`.
    """
    participant = (
        db.query(Participant)
        .filter(
            Participant.group_id == payload.group_id,
            Participant.phone_number == payload.phone_number,
        )
        .first()
    )
    if not participant:
        raise HTTPException(status_code=404, detail="Mteja hayupo kwenye kampeni hii")
    try:
        payment = tembo.start_payment(db, participant, payload.channel)
    except tembo.PaymentRequestError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.detail)

    channel = payment.channel
    return PaymentInitiateResponse(
        transaction_id=payment.id,
        provider_reference=payment.provider_reference,
        amount=payment.amount,
        channel=channel,
        status=payment.status.value,
        provider_status=payment.provider_status,
        message=f"Ombi la malipo limetumwa kupitia {tembo.CHANNEL_NAMES.get(channel, channel)}. "
                "Mteja athibitishe kwenye simu yake kwa PIN.",
    )


@router.get("/{transaction_id}/status", response_model=PaymentStatusResponse)
def get_payment_status(transaction_id: str, db: Session = Depends(get_db)):
    """Current status of a payment. Pending payments are re-checked with Tembo."""
    payment = db.query(Payment).filter(Payment.id == transaction_id).first()
    if not payment:
        raise HTTPException(status_code=404, detail="Malipo hayakupatikana")
    provider_error = None
    if payment.status == PaymentRecordStatus.INITIATED:
        try:
            tembo.refresh_payment(db, payment)
        except tembo.TemboError as exc:
            provider_error = f"{exc.status_code} {exc.reason}: {exc.message}"
    return PaymentStatusResponse(
        transaction_id=payment.id,
        participant_id=payment.participant_id,
        group_id=payment.group_id,
        amount=payment.amount,
        channel=payment.channel,
        status=payment.status.value,
        provider_status=payment.provider_status,
        provider_status_code=payment.provider_status_code,
        provider_error=provider_error,
    )


@router.get("/{group_id}/qr")
def get_payment_qr(group_id: str, db: Session = Depends(get_db)):
    """
    Generate QR code containing payment URL for the group.

    The QR encodes: {APP_BASE_URL}/pay/{group_id}
    """
    group = db.query(GroupBill).filter(GroupBill.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="Kampeni haikupatikana")

    url = get_payment_qr_url(group_id)
    png_bytes = generate_qr_png(url)

    return Response(content=png_bytes, media_type="image/png")
