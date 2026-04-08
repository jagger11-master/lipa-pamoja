"""Participant model."""
from sqlalchemy import Column, String, Integer, DateTime, Enum, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base
import enum


class PaymentStatus(str, enum.Enum):
    """Participant payment status."""

    PENDING = "PENDING"
    PAID = "PAID"


class Participant(Base):
    """Participant in a group bill."""

    __tablename__ = "participants"

    id = Column(String(36), primary_key=True, index=True)
    group_id = Column(String(36), ForeignKey("group_bills.id"), nullable=False)
    phone_number = Column(String(20), nullable=False, index=True)
    name = Column(String(255), nullable=True)
    amount_due = Column(Integer, nullable=False)
    amount_paid = Column(Integer, default=0, nullable=False)
    payment_status = Column(
        Enum(PaymentStatus),
        default=PaymentStatus.PENDING,
        nullable=False
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    group = relationship("GroupBill", back_populates="participants")
    payments = relationship(
        "Payment",
        back_populates="participant",
        cascade="all, delete-orphan"
    )
