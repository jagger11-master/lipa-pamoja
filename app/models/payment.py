"""Payment model."""
from sqlalchemy import Column, String, Integer, DateTime, Enum, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base
import enum


class PaymentRecordStatus(str, enum.Enum):
    """Payment record status."""

    INITIATED = "INITIATED"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class Payment(Base):
    """One mobile-money collection attempt sent to Tembo."""

    __tablename__ = "payments"

    id = Column(String(36), primary_key=True, index=True)  # also sent to Tembo as `reference`
    participant_id = Column(
        String(36),
        ForeignKey("participants.id"),
        nullable=False
    )
    group_id = Column(
        String(36),
        ForeignKey("group_bills.id"),
        nullable=False
    )
    phone_number = Column(String(20), nullable=False)
    amount = Column(Integer, nullable=False)
    status = Column(
        Enum(PaymentRecordStatus),
        default=PaymentRecordStatus.INITIATED,
        nullable=False
    )
    # Tembo collection `id`
    provider_reference = Column(String(100), nullable=True, unique=True, index=True)
    # Tembo idempotencyKey (UUID, stored before the request is sent)
    idempotency_key = Column(String(36), nullable=True, unique=True, index=True)
    channel = Column(String(30), nullable=True)
    provider_status = Column(String(30), nullable=True)
    provider_status_code = Column(String(40), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    participant = relationship("Participant", back_populates="payments")
    group = relationship("GroupBill", back_populates="payments")
