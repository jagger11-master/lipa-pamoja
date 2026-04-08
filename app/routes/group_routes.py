"""Group bill API routes."""
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.group import GroupBill, GroupStatus
from app.models.participant import Participant, PaymentStatus
from app.schemas.group_schema import (
    GroupCreate,
    GroupResponse,
    GroupSummaryResponse,
    ParticipantResponse,
)
from app.utils.id_generator import generate_id
from app.services.sms_service import send_sms

router = APIRouter(prefix="/groups", tags=["Groups"])


def _participant_to_response(p: Participant) -> ParticipantResponse:
    return ParticipantResponse(
        id=p.id,
        phone_number=p.phone_number,
        name=p.name,
        amount_due=p.amount_due,
        amount_paid=p.amount_paid,
        payment_status=p.payment_status.value,
        created_at=p.created_at,
    )


@router.post("/create", response_model=GroupSummaryResponse)
def create_group_bill(payload: GroupCreate, db: Session = Depends(get_db)):
    """
    Create a group bill and split the cost among participants.

    Share is calculated as total_amount / len(participants).
    """
    share_amount = payload.total_amount // len(payload.participants)
    remainder = payload.total_amount % len(payload.participants)

    group_id = generate_id(12)
    group = GroupBill(
        id=group_id,
        title=payload.title,
        total_amount=payload.total_amount,
        share_amount=share_amount,
        status=GroupStatus.OPEN,
    )
    db.add(group)

    participants_resp = []
    for i, p_in in enumerate(payload.participants):
        amount_due = share_amount + (1 if i < remainder else 0)
        pid = generate_id(12)
        participant = Participant(
            id=pid,
            group_id=group_id,
            phone_number=p_in.phone_number,
            name=p_in.name,
            amount_due=amount_due,
            amount_paid=0,
            payment_status=PaymentStatus.PENDING,
        )
        db.add(participant)
        participants_resp.append(
            ParticipantResponse(
                id=pid,
                phone_number=p_in.phone_number,
                name=p_in.name,
                amount_due=amount_due,
                amount_paid=0,
                payment_status="PENDING",
                created_at=group.created_at or datetime.now(timezone.utc),
            )
        )

    db.commit()
    db.refresh(group)

    return GroupSummaryResponse(
        id=group_id,
        title=payload.title,
        total_amount=payload.total_amount,
        share_amount=share_amount,
        participants_count=len(payload.participants),
        participants=participants_resp,
        status=group.status.value,
        message=f"Group bill created. Each participant owes {share_amount} TZS.",
    )


@router.get("/{group_id}", response_model=GroupResponse)
def get_group_status(group_id: str, db: Session = Depends(get_db)):
    """Get group info, participants, and payment progress."""
    group = db.query(GroupBill).filter(GroupBill.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    participants = (
        db.query(Participant)
        .filter(Participant.group_id == group_id)
        .order_by(Participant.created_at)
        .all()
    )
    paid_count = sum(1 for p in participants if p.payment_status == PaymentStatus.PAID)
    total_collected = sum(p.amount_paid for p in participants)

    return GroupResponse(
        id=group.id,
        title=group.title,
        total_amount=group.total_amount,
        share_amount=group.share_amount,
        status=group.status.value,
        participants_count=len(participants),
        paid_count=paid_count,
        total_collected=total_collected,
        participants=[_participant_to_response(p) for p in participants],
        created_at=group.created_at,
    )


@router.post("/{group_id}/remind")
def send_payment_reminder(group_id: str, db: Session = Depends(get_db)):
    """Send SMS reminder to all unpaid participants."""
    group = db.query(GroupBill).filter(GroupBill.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    participants = (
        db.query(Participant)
        .filter(
            Participant.group_id == group_id,
            Participant.payment_status == PaymentStatus.PENDING,
        )
        .all()
    )
    for p in participants:
        msg = (
            f"LipaPamoja: Reminder - You owe {p.amount_due} TZS for '{group.title}'. "
            f"Pay at {group_id}"
        )
        send_sms(p.phone_number, msg)

    return {"message": f"Reminders sent to {len(participants)} participant(s)"}
