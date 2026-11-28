"""Customer SMS notifications through Briq, with a log of every message.

All messages are Kiswahili and kept within one SMS (160 characters).
"""
from typing import Optional

from sqlalchemy.orm import Session

from app.models.group import GroupBill
from app.models.notification import Notification
from app.models.participant import Participant
from app.services.sms_service import send_sms
from app.utils.id_generator import generate_id

KINDS = ("debt_created", "reminder", "prompt_sent", "payment_received", "payment_failed")


def _title(group: GroupBill, limit: int = 30) -> str:
    return group.title if len(group.title) <= limit else group.title[: limit - 3] + "..."


def _name(p: Participant) -> str:
    return (p.name or "").split()[0] if p.name else ""


def _fit(message: str) -> str:
    return message if len(message) <= 160 else message[:157] + "..."


def build_message(kind: str, p: Participant, group: GroupBill, amount: Optional[int] = None) -> str:
    owed = max(p.amount_due - p.amount_paid, 0)
    t, n = _title(group), _name(p)
    if kind == "debt_created":
        msg = (f"One Trust: Habari {n}, umeongezwa kwenye '{t}'. Kiasi unachodaiwa: {owed:,} TZS. "
               "Utapokea ombi la malipo kwenye simu yako.")
    elif kind == "reminder":
        msg = (f"One Trust: Habari {n}, kumbusho: unadaiwa {owed:,} TZS kwa '{t}'. "
               "Tafadhali lipa mapema. Asante!")
    elif kind == "prompt_sent":
        msg = (f"One Trust: Habari {n}, tumekutumia ombi la malipo la {amount:,} TZS kwa '{t}'. "
               "Weka PIN yako kwenye simu kukamilisha.")
    elif kind == "payment_received":
        rest = f" Salio: {owed:,} TZS." if owed else " Deni limekamilika."
        msg = f"One Trust: Asante {n}! Tumepokea {amount:,} TZS kwa '{t}'.{rest}"
    elif kind == "payment_failed":
        msg = (f"One Trust: Habari {n}, malipo ya {amount:,} TZS kwa '{t}' hayakukamilika. "
               "Utatumiwa ombi jipya. Asante.")
    else:
        raise ValueError(f"Unknown notification kind: {kind}")
    return _fit(msg)


def notify(db: Session, participant: Participant, kind: str, amount: Optional[int] = None) -> dict:
    """Send one SMS through Briq and log the result. Never raises on delivery failure."""
    group = db.query(GroupBill).filter(GroupBill.id == participant.group_id).first()
    message = build_message(kind, participant, group, amount)
    result = send_sms(participant.phone_number, message)
    db.add(Notification(
        id=generate_id(12),
        group_id=participant.group_id,
        participant_id=participant.id,
        phone_number=participant.phone_number,
        kind=kind,
        message=message,
        sent=bool(result["sent"]),
        job_id=result.get("job_id"),
        error=(result.get("error") or None) and str(result["error"])[:255],
    ))
    db.commit()
    return {"kind": kind, "message": message, **result}
