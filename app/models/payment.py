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
    """Payment attempt record."""

    __tablename__ = "payments"

    id = Column(String(36), primary_key=True, index=True)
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
    provider_reference = Column(String(100), nullable=True, unique=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    participant = relationship("Participant", back_populates="payments")
    group = relationship("GroupBill", back_populates="payments")
