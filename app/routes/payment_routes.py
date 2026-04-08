"""Payment API routes."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.participant import Participant
from app.models.payment import Payment, PaymentRecordStatus
from app.schemas.payment_schema import (
    PaymentInitiateRequest,
    PaymentInitiateResponse,
)
from app.utils.id_generator import generate_id
from app.services.payment_service import initiate_payment
from app.services.qr_service import generate_qr_png, get_payment_qr_url
from app.config import settings

router = APIRouter(prefix="/payments", tags=["Payments"])


@router.post("/initiate", response_model=PaymentInitiateResponse)
def initiate_payment_link(payload: PaymentInitiateRequest, db: Session = Depends(get_db)):
    """
    Generate a payment link for a participant.

    Finds participant, creates payment record, initiates mobile money request.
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
        raise HTTPException(status_code=404, detail="Participant not found in this group")

    if participant.payment_status.value == "PAID":
        raise HTTPException(status_code=400, detail="Participant has already paid")

    provider_ref = initiate_payment(participant.phone_number, participant.amount_due)
    txn_id = generate_id(12)

    payment = Payment(
        id=txn_id,
        participant_id=participant.id,
        group_id=participant.group_id,
        phone_number=participant.phone_number,
        amount=participant.amount_due,
        status=PaymentRecordStatus.INITIATED,
        provider_reference=provider_ref,
    )
    db.add(payment)
    db.commit()

    payment_url = f"{settings.APP_BASE_URL}/pay/{provider_ref}"

    return PaymentInitiateResponse(
        payment_url=payment_url,
        amount=participant.amount_due,
        transaction_id=txn_id,
        provider_reference=provider_ref,
    )


@router.get("/{group_id}/qr")
def get_payment_qr(group_id: str, db: Session = Depends(get_db)):
    """
    Generate QR code containing payment URL for the group.

    The QR encodes: https://lipapamoja.co.tz/pay/{group_id}
    """
    from app.models.group import GroupBill

    group = db.query(GroupBill).filter(GroupBill.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    url = get_payment_qr_url(group_id)
    png_bytes = generate_qr_png(url)

    return Response(content=png_bytes, media_type="image/png")
