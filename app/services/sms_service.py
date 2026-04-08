"""SMS service placeholder for BRIQ or similar provider."""
import logging

logger = logging.getLogger(__name__)


def send_sms(phone: str, message: str) -> bool:
    """
    Placeholder for sending SMS via BRIQ API or similar.

    Currently logs the message. In production, integrate with BRIQ SMS API.
    """
    logger.info("SMS [placeholder] to %s: %s", phone, message)
    return True
