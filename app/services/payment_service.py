"""Mock mobile money payment service."""
import logging
from app.utils.id_generator import generate_id

logger = logging.getLogger(__name__)


def initiate_payment(phone: str, amount: int) -> str:
    """
    Simulate mobile money payment initiation.

    In production, this would call Tembo API or similar.
    Returns a provider_reference for webhook idempotency.
    """
    provider_reference = f"txn_{generate_id(8)}"
    logger.info(
        "Mock: Initiated payment of %s TZS to %s, ref=%s",
        amount, phone, provider_reference
    )
    return provider_reference
