"""Group bill / collection campaign API routes."""
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.group import GroupBill, GroupStatus
from app.models.participant import Participant, PaymentStatus
from app.models.notification import Notification
from app.models.payment import Payment
from app.schemas.group_schema import (
    GroupCreate,
    GroupListItem,
    GroupResponse,
    GroupSummaryResponse,
    ParticipantResponse,
    RemindRequest,
)
from app.services import ai_service, notification_service, payment_service, prediction_service
from app.utils.id_generator import generate_id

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


def _get_group(db: Session, group_id: str) -> GroupBill:
    group = db.query(GroupBill).filter(GroupBill.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="Kampeni haikupatikana")
    return group


def _participants(db: Session, group_id: str) -> list[Participant]:
    return (
        db.query(Participant)
        .filter(Participant.group_id == group_id)
        .order_by(Participant.created_at)
        .all()
    )


@router.get("", response_model=list[GroupListItem])
def list_groups(db: Session = Depends(get_db)):
    """List all collection campaigns, newest first."""
    groups = db.query(GroupBill).order_by(GroupBill.created_at.desc()).all()
    out = []
    for g in groups:
        parts = g.participants
        out.append(GroupListItem(
            id=g.id,
            title=g.title,
            total_amount=g.total_amount,
            total_collected=sum(p.amount_paid for p in parts),
            status=g.status.value,
            participants_count=len(parts),
            paid_count=sum(1 for p in parts if p.payment_status == PaymentStatus.PAID),
            created_at=g.created_at,
        ))
    return out


@router.post("/create", response_model=GroupSummaryResponse)
def create_group_bill(payload: GroupCreate, db: Session = Depends(get_db)):
    """
    Create a collection campaign.

    Give `amount_due` for every participant to set custom amounts (they must add up
    to `total_amount`), or omit it to split `total_amount` equally.
    """
    n = len(payload.participants)
    custom = payload.participants[0].amount_due is not None
    share_amount = payload.total_amount // n
    remainder = payload.total_amount % n

    group_id = generate_id(12)
    group = GroupBill(
        id=group_id,
        title=payload.title,
        total_amount=payload.total_amount,
        share_amount=share_amount,
        status=GroupStatus.OPEN,
    )
    db.add(group)

    for i, p_in in enumerate(payload.participants):
        amount_due = p_in.amount_due if custom else share_amount + (1 if i < remainder else 0)
        db.add(Participant(
            id=generate_id(12),
            group_id=group_id,
            phone_number=p_in.phone_number,
            name=p_in.name,
            amount_due=amount_due,
            amount_paid=0,
            payment_status=PaymentStatus.PENDING,
        ))

    db.commit()
    db.refresh(group)
    participants = _participants(db, group_id)
    message = (
        "Kampeni imeundwa, kila mteja na kiasi chake."
        if custom else f"Kampeni imeundwa. Kila mteja anadaiwa takriban {share_amount:,} TZS."
    )
    if payload.notify_customers:
        sent = sum(notification_service.notify(db, p, "debt_created")["sent"] for p in participants)
        message += f" SMS zimetumwa kwa wateja {sent} kati ya {len(participants)}."
    return GroupSummaryResponse(
        id=group_id,
        title=payload.title,
        total_amount=payload.total_amount,
        share_amount=share_amount,
        participants_count=n,
        participants=[_participant_to_response(p) for p in participants],
        status=group.status.value,
        message=message,
    )


@router.get("/{group_id}", response_model=GroupResponse)
def get_group_status(group_id: str, db: Session = Depends(get_db)):
    """Get group info, participants, and payment progress."""
    group = _get_group(db, group_id)
    participants = _participants(db, group_id)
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


@router.get("/{group_id}/dashboard")
def get_dashboard(
    group_id: str,
    include_insight: bool = Query(True, description="Ask Nebius for a plain-language insight"),
    lang: str = Query("sw", pattern="^(en|sw)$"),
    db: Session = Depends(get_db),
):
    """Collection progress, payment predictions, expected-collection forecast and an AI insight."""
    group = _get_group(db, group_id)
    participants = _participants(db, group_id)
    total_expected = sum(p.amount_due for p in participants)
    total_collected = sum(p.amount_paid for p in participants)
    paid = sum(1 for p in participants if p.payment_status == PaymentStatus.PAID)
    result = prediction_service.predict_group(db, group_id)

    dashboard = {
        "group_id": group.id,
        "title": group.title,
        "status": group.status.value,
        "total_expected": total_expected,
        "total_collected": total_collected,
        "outstanding": total_expected - total_collected,
        "customers_paid": paid,
        "customers_total": len(participants),
        "completion_pct": round(total_collected / total_expected * 100, 1) if total_expected else 0.0,
        "forecast": result["forecast"],
        "predictions": result["predictions"],
    }
    if include_insight:
        dashboard["insight"] = ai_service.campaign_insight(dashboard, lang)
    return dashboard


@router.get("/{group_id}/payments")
def list_group_payments(group_id: str, db: Session = Depends(get_db)):
    """All payment attempts for a campaign, newest first."""
    _get_group(db, group_id)
    names = {p.id: p.name for p in _participants(db, group_id)}
    payments = (
        db.query(Payment).filter(Payment.group_id == group_id)
        .order_by(Payment.created_at.desc()).all()
    )
    return [{
        "transaction_id": p.id,
        "participant_id": p.participant_id,
        "name": names.get(p.participant_id),
        "phone_number": p.phone_number,
        "amount": p.amount,
        "channel": p.channel,
        "status": p.status.value,
        "provider_status": p.provider_status,
        "provider_status_code": p.provider_status_code,
        "provider_reference": p.provider_reference,
        "created_at": p.created_at,
    } for p in payments]


@router.get("/{group_id}/notifications")
def list_notifications(group_id: str, db: Session = Depends(get_db)):
    """Every SMS sent (or attempted) for this campaign, newest first."""
    _get_group(db, group_id)
    names = {p.id: p.name for p in _participants(db, group_id)}
    rows = (
        db.query(Notification).filter(Notification.group_id == group_id)
        .order_by(Notification.created_at.desc()).all()
    )
    return [{
        "id": n.id, "participant_id": n.participant_id, "name": names.get(n.participant_id),
        "phone_number": n.phone_number, "kind": n.kind, "message": n.message,
        "sent": n.sent, "job_id": n.job_id, "error": n.error, "created_at": n.created_at,
    } for n in rows]


@router.post("/{group_id}/remind")
def send_payment_reminder(group_id: str, payload: Optional[RemindRequest] = Body(default=None),
                          db: Session = Depends(get_db)):
    """
    Remind unpaid customers.

    - `push` (default): real mobile-money USSD payment prompt only (one notification).
      With Snippe, a payment already in progress gets its prompt re-sent; with Tembo it is skipped.
    - `sms`: Briq SMS debt reminder only (works on any phone, no payment prompt).
    - `both`: SMS reminder and payment prompt.
    """
    payload = payload or RemindRequest()
    _get_group(db, group_id)
    query = db.query(Participant).filter(
        Participant.group_id == group_id,
        Participant.payment_status == PaymentStatus.PENDING,
    )
    if payload.participant_ids:
        query = query.filter(Participant.id.in_(payload.participant_ids))
    participants = query.all()

    if payload.method == "sms":
        results = []
        for p in participants:
            r = notification_service.notify(db, p, "reminder")
            results.append({"participant_id": p.id, "name": p.name, "phone_number": p.phone_number,
                            "sms_sent": r["sent"], "message": r["message"], "error": r["error"]})
        sent = sum(1 for r in results if r["sms_sent"])
        return {"message": f"Vikumbusho vya SMS vimetumwa kwa wateja {sent} kati ya {len(results)} wanaodaiwa",
                "method": "sms", "sms_sent": sent, "results": results}

    results = []
    for p in participants:
        base = {"participant_id": p.id, "name": p.name, "phone_number": p.phone_number}
        if payload.method == "both":
            base["sms_sent"] = notification_service.notify(db, p, "reminder")["sent"]
        try:
            pay = payment_service.start_payment(db, p)
            results.append({**base, "pushed": True, "transaction_id": pay.id, "amount": pay.amount,
                            "channel": pay.channel, "provider_status": pay.provider_status, "error": None})
        except payment_service.PaymentRequestError as exc:
            in_progress = exc.http_status == 409
            txn = exc.detail.get("transaction_id") if isinstance(exc.detail, dict) else None
            entry = {**base, "pushed": False, "already_in_progress": in_progress,
                     "transaction_id": txn, "error": exc.message}
            if in_progress and settings.PAYMENT_PROVIDER == "snippe":
                # Re-send the prompt for the payment already in progress instead of creating a new one.
                pending = db.query(Payment).filter(Payment.id == txn).first()
                try:
                    payment_service.repush(pending.provider_reference)
                    entry.update(pushed=True, repushed=True, error=None)
                except payment_service.TemboError as push_exc:
                    entry["error"] = f"Re-push failed: {push_exc.reason} {push_exc.message}"
            results.append(entry)

    pushed = sum(1 for r in results if r["pushed"])
    return {
        "message": f"Maombi ya malipo yametumwa kwa wateja {pushed} kati ya {len(results)} wanaodaiwa",
        "method": payload.method,
        "pushed": pushed,
        "skipped_or_failed": len(results) - pushed,
        "results": results,
    }
