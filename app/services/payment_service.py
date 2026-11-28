"""Tembo MoMo Collection v2 integration.

Docs: https://tembo.gitbook.io/tembo (Initiate MoMo Collection, Get Collection,
Webhook Notification, Idempotency Key). Only documented endpoints are used:
  POST /v2/collection
  GET  /v2/collection/{id}
  GET  /v2/collection/idempotency-key/{idempotencyKey}
"""
import logging
import uuid
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models.group import GroupBill, GroupStatus
from app.models.participant import Participant, PaymentStatus
from app.models.payment import Payment, PaymentRecordStatus
from app.services import notification_service, snippe_client
from app.utils.id_generator import generate_id

logger = logging.getLogger(__name__)

TZ_CHANNELS = ("TZ-VODACOM-C2B", "TZ-AIRTEL-C2B", "TZ-TIGO-C2B", "TZ-HALOTEL-C2B")
CHANNEL_NAMES = {
    "TZ-VODACOM-C2B": "M-Pesa",
    "TZ-AIRTEL-C2B": "Airtel Money",
    "TZ-TIGO-C2B": "Mixx by Yas",
    "TZ-HALOTEL-C2B": "HaloPesa",
}
# Tanzanian mobile prefixes (the two digits after 255) -> Tembo channel
PREFIX_CHANNEL = {
    "74": "TZ-VODACOM-C2B", "75": "TZ-VODACOM-C2B", "76": "TZ-VODACOM-C2B", "79": "TZ-VODACOM-C2B",
    "68": "TZ-AIRTEL-C2B", "69": "TZ-AIRTEL-C2B", "78": "TZ-AIRTEL-C2B",
    "65": "TZ-TIGO-C2B", "67": "TZ-TIGO-C2B", "71": "TZ-TIGO-C2B", "77": "TZ-TIGO-C2B",
    "61": "TZ-HALOTEL-C2B", "62": "TZ-HALOTEL-C2B",
}
# Tanzania per-transaction limits (Tembo "Transaction Limits" page)
MIN_AMOUNT = 1_000
MAX_AMOUNT = 5_000_000

ACCEPTED = "PAYMENT_ACCEPTED"
FINAL_FAILED = {"PAYMENT_FAILED", "PAYMENT_EXPIRED"}


class TemboError(Exception):
    """A Tembo request failed. `status_code` is Tembo's HTTP status (or 503/502 for local issues)."""

    def __init__(self, status_code: int, reason: str, message: Optional[str] = None):
        self.status_code = status_code
        self.reason = reason
        self.message = message or reason
        super().__init__(f"Tembo {status_code} {reason}: {self.message}")


def detect_channel(msisdn: str) -> Optional[str]:
    """Guess the mobile-money network from a 255XXXXXXXXX number."""
    return PREFIX_CHANNEL.get(msisdn[3:5]) if msisdn.startswith("255") else None


def is_configured() -> bool:
    return bool(settings.TEMBO_ACCOUNT_ID and settings.TEMBO_SECRET_KEY)


def _request(method: str, path: str, json: Optional[dict] = None) -> dict:
    if not is_configured():
        raise TemboError(503, "NOT_CONFIGURED", "TEMBO_ACCOUNT_ID / TEMBO_SECRET_KEY are not set in .env")
    headers = {
        "Content-Type": "application/json",
        "x-account-id": settings.TEMBO_ACCOUNT_ID,
        "x-secret-key": settings.TEMBO_SECRET_KEY,
        "x-request-id": str(uuid.uuid4()),  # new per request (tracing only)
    }
    try:
        resp = httpx.request(method, settings.TEMBO_BASE_URL.rstrip("/") + path,
                             headers=headers, json=json, timeout=30)
    except httpx.HTTPError as exc:
        raise TemboError(502, "NETWORK_ERROR", str(exc)) from exc
    if resp.status_code >= 400:
        try:
            body = resp.json()
        except ValueError:
            body = {}
        raise TemboError(resp.status_code, body.get("reason", "HTTP_ERROR"), body.get("message"))
    return resp.json()


def _using_snippe() -> bool:
    return settings.PAYMENT_PROVIDER == "snippe"


def _snippe(call, *args, **kwargs):
    """Run a Snippe call, re-raising its errors as the provider-neutral TemboError."""
    try:
        return call(*args, **kwargs)
    except snippe_client.SnippeError as exc:
        raise TemboError(exc.status_code, exc.reason, exc.message) from exc


def min_amount() -> int:
    return snippe_client.MIN_AMOUNT if _using_snippe() else MIN_AMOUNT


def max_amount() -> Optional[int]:
    return None if _using_snippe() else MAX_AMOUNT  # Snippe documents no maximum


def new_idempotency_key() -> str:
    # Snippe allows at most 30 characters; Tembo at most 36.
    return f"lp-{uuid.uuid4().hex[:24]}" if _using_snippe() else str(uuid.uuid4())


def create_collection(*, idempotency_key: str, reference: str, channel: str, msisdn: str,
                      amount: int, narration: str, callback_url: str,
                      customer_name: Optional[str] = None, group_id: Optional[str] = None) -> dict:
    """Send a USSD push asking the customer to approve the payment with their PIN."""
    if _using_snippe():
        return _snippe(snippe_client.create_payment, idempotency_key=idempotency_key, reference=reference,
                       msisdn=msisdn, amount=amount, customer_name=customer_name, group_id=group_id,
                       webhook_url=settings.snippe_webhook_url)
    return _request("POST", "/v2/collection", json={
        "idempotencyKey": idempotency_key,
        "reference": reference,
        "channel": channel,
        "msisdn": msisdn,
        "amount": amount,
        "narration": narration,
        "callbackUrl": callback_url,
    })


def get_collection(collection_id: str) -> dict:
    if _using_snippe():
        return _snippe(snippe_client.get_payment, collection_id)
    return _request("GET", f"/v2/collection/{collection_id}")


def get_collection_by_key(idempotency_key: str) -> dict:
    if _using_snippe():
        raise TemboError(404, "NOT_SUPPORTED", "Snippe has no lookup by idempotency key")
    return _request("GET", f"/v2/collection/idempotency-key/{idempotency_key}")


def repush(collection_id: str) -> None:
    """Send the USSD prompt again for a pending payment (Snippe only)."""
    if not _using_snippe():
        raise TemboError(400, "NOT_SUPPORTED", "Re-sending a prompt is only supported with Snippe")
    _snippe(snippe_client.repush, collection_id)


# ---------- applying Tembo results to our records ----------

def update_group_status(db: Session, group_id: str) -> None:
    """Recalculate group status (PAID, PARTIAL, OPEN) from its participants."""
    participants = db.query(Participant).filter(Participant.group_id == group_id).all()
    group = db.query(GroupBill).filter(GroupBill.id == group_id).first()
    if not group:
        return
    paid = sum(1 for p in participants if p.payment_status == PaymentStatus.PAID)
    collected = sum(p.amount_paid for p in participants)
    if participants and paid == len(participants):
        group.status = GroupStatus.PAID
    elif collected > 0:
        group.status = GroupStatus.PARTIAL
    else:
        group.status = GroupStatus.OPEN


def apply_collection(db: Session, payment: Payment, collection: dict) -> str:
    """Update a payment (and its participant/group) from a Tembo collection object.

    Final statuses never change, so repeated or late callbacks are harmless.
    Returns: "paid", "failed", "pending", "already_final", "amount_mismatch" or "duplicate_success".
    """
    if payment.status != PaymentRecordStatus.INITIATED:
        return "already_final"

    status = collection.get("status")
    payment.provider_status = status
    payment.provider_status_code = collection.get("statusCode")
    if collection.get("id") and not payment.provider_reference:
        payment.provider_reference = collection["id"]

    if status == ACCEPTED:
        if int(collection.get("amount") or 0) != payment.amount:
            logger.error("Tembo amount %s != expected %s for payment %s",
                         collection.get("amount"), payment.amount, payment.id)
            return "amount_mismatch"
        payment.status = PaymentRecordStatus.SUCCESS
        participant = (
            db.query(Participant).filter(Participant.id == payment.participant_id)
            .with_for_update().first()
        )
        if participant.payment_status == PaymentStatus.PAID:
            logger.warning("Second successful payment %s for already-paid participant %s",
                           payment.id, participant.id)
            return "duplicate_success"
        participant.amount_paid = min(participant.amount_due, participant.amount_paid + payment.amount)
        if participant.amount_paid >= participant.amount_due:
            participant.payment_status = PaymentStatus.PAID
        update_group_status(db, payment.group_id)
        return "paid"

    if status in FINAL_FAILED or (status and status.startswith("PAYMENT_") and status != ACCEPTED):
        payment.status = PaymentRecordStatus.FAILED
        return "failed"

    return "pending"


def finalize(db: Session, payment: Payment, collection: dict) -> str:
    """Apply a provider result, save it, then SMS the customer exactly once per final outcome."""
    outcome = apply_collection(db, payment, collection)
    db.commit()
    if outcome in ("paid", "failed"):
        participant = db.query(Participant).filter(Participant.id == payment.participant_id).first()
        kind = "payment_received" if outcome == "paid" else "payment_failed"
        result = notification_service.notify(db, participant, kind, amount=payment.amount)
        if not result["sent"]:
            logger.warning("%s SMS for payment %s failed: %s", kind, payment.id, result["error"])
    return outcome


def refresh_payment(db: Session, payment: Payment) -> str:
    """Ask Tembo for the latest status of a pending payment and apply it."""
    if payment.status != PaymentRecordStatus.INITIATED:
        return "already_final"
    if payment.provider_reference:
        collection = get_collection(payment.provider_reference)
    else:
        collection = get_collection_by_key(payment.idempotency_key)
    return finalize(db, payment, collection)


# ---------- starting a payment (used by /payments/initiate and reminders) ----------

class PaymentRequestError(Exception):
    """A payment could not be started. `http_status` and `detail` map onto the API response."""

    def __init__(self, http_status: int, detail):
        self.http_status = http_status
        self.detail = detail
        super().__init__(str(detail))

    @property
    def message(self) -> str:
        return self.detail["message"] if isinstance(self.detail, dict) else str(self.detail)


def start_payment(db: Session, participant: Participant, channel: Optional[str] = None,
                  notify_sms: bool = False) -> Payment:
    """Send a real USSD payment prompt for what the participant still owes.

    Starting a payment notifies the customer once: the PIN prompt itself. `notify_sms`
    (off by default) additionally sends an SMS saying the prompt is coming.
    """
    if participant.payment_status == PaymentStatus.PAID:
        raise PaymentRequestError(400, "Mteja huyu ameshalipa")

    # Only one payment in flight per customer: prevents double charging.
    pending = (
        db.query(Payment)
        .filter(Payment.participant_id == participant.id, Payment.status == PaymentRecordStatus.INITIATED)
        .first()
    )
    if pending:
        try:
            refresh_payment(db, pending)
        except TemboError:
            pass
        if pending.status == PaymentRecordStatus.INITIATED:
            raise PaymentRequestError(409, {
                "message": "Ombi la malipo kwa mteja huyu tayari linasubiri PIN. "
                           "Angalia hali yake kabla ya kutuma lingine.",
                "transaction_id": pending.id,
            })
        db.refresh(participant)
        if participant.payment_status == PaymentStatus.PAID:
            raise PaymentRequestError(400, "Mteja huyu ameshalipa")

    amount = participant.amount_due - participant.amount_paid
    low, high = min_amount(), max_amount()
    provider = settings.PAYMENT_PROVIDER.capitalize()
    if amount < low or (high and amount > high):
        limits = f"{low:,}–{high:,}" if high else f"angalau {low:,}"
        raise PaymentRequestError(400, f"{provider} inapokea {limits} TZS kwa malipo moja; "
                                       f"mteja huyu anadaiwa {amount:,} TZS.")

    channel = channel or detect_channel(participant.phone_number)
    if not channel:
        if _using_snippe():
            channel = "AUTO"  # Snippe detects the network from the phone number
        else:
            raise PaymentRequestError(400, "Imeshindwa kutambua mtandao wa pesa wa namba hii. "
                                           f"Chagua mtandao: {list(TZ_CHANNELS)}.")

    # Store the idempotency key before calling Tembo (as the Tembo docs require).
    payment = Payment(
        id=generate_id(12),
        participant_id=participant.id,
        group_id=participant.group_id,
        phone_number=participant.phone_number,
        amount=amount,
        status=PaymentRecordStatus.INITIATED,
        idempotency_key=new_idempotency_key(),
        channel=channel,
    )
    db.add(payment)
    db.commit()

    group = db.query(GroupBill).filter(GroupBill.id == participant.group_id).first()
    try:
        collection = create_collection(
            idempotency_key=payment.idempotency_key,
            reference=payment.id,
            channel=channel,
            msisdn=participant.phone_number,
            amount=amount,
            narration=f"One Trust {group.title}"[:60],
            callback_url=settings.tembo_callback_url,
            customer_name=participant.name,
            group_id=participant.group_id,
        )
    except TemboError as exc:
        collection = None
        if exc.reason == "NETWORK_ERROR" or exc.status_code >= 500:
            # The request may still have reached Tembo: look it up by idempotency key.
            try:
                collection = get_collection_by_key(payment.idempotency_key)
            except TemboError:
                collection = None
        if collection is None:
            payment.status = PaymentRecordStatus.FAILED
            payment.provider_status = "REQUEST_REJECTED"
            payment.provider_status_code = exc.reason
            db.commit()
            status = 503 if exc.reason == "NOT_CONFIGURED" else 400 if exc.status_code == 400 else 502
            raise PaymentRequestError(status, {
                "message": f"{settings.PAYMENT_PROVIDER.capitalize()} imekataa ombi la malipo: {exc.reason}",
                "provider_status_code": exc.status_code,
                "provider_reason": exc.reason,
                "provider_message": exc.message,
                "transaction_id": payment.id,
            })

    finalize(db, payment, collection)
    if notify_sms and payment.status == PaymentRecordStatus.INITIATED:
        notification_service.notify(db, participant, "prompt_sent", amount=amount)
    return payment
