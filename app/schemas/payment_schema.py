"""Payment schemas."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

from app.schemas.group_schema import validate_phone
from pydantic import field_validator

Channel = Literal["TZ-VODACOM-C2B", "TZ-AIRTEL-C2B", "TZ-TIGO-C2B", "TZ-HALOTEL-C2B"]


class PaymentInitiateRequest(BaseModel):
    """Initiate payment request."""

    group_id: str
    phone_number: str
    # Optional: detected from the phone number prefix when omitted.
    channel: Optional[Channel] = None

    @field_validator("phone_number")
    @classmethod
    def phone_valid(cls, v: str) -> str:
        return validate_phone(v)


class PaymentInitiateResponse(BaseModel):
    """Initiate payment response."""

    transaction_id: str
    provider_reference: Optional[str] = None  # Tembo collection id
    amount: int
    channel: str
    status: str  # INITIATED | SUCCESS | FAILED
    provider_status: Optional[str] = None
    payment_url: Optional[str] = None  # Tembo uses a USSD push, so there is no payment link
    message: str


class PaymentStatusResponse(BaseModel):
    transaction_id: str
    participant_id: str
    group_id: str
    amount: int
    channel: Optional[str] = None
    status: str
    provider_status: Optional[str] = None
    provider_status_code: Optional[str] = None
    provider_error: Optional[str] = None


class TemboCallback(BaseModel):
    """Tembo collection callback. Only `id` is trusted; the status is re-fetched from Tembo."""

    model_config = ConfigDict(extra="allow")

    id: str
    idempotencyKey: Optional[str] = None
    status: Optional[str] = None
