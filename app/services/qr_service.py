"""QR code generation service."""
import io
import qrcode
from fastapi.responses import Response

from app.config import settings


def generate_qr_png(content: str, size: int = 10, border: int = 2) -> bytes:
    """
    Generate QR code as PNG bytes.

    Args:
        content: URL or text to encode
        size: QR box size in pixels
        border: Border size in boxes

    Returns:
        PNG image bytes
    """
    qr = qrcode.QRCode(version=1, box_size=size, border=border)
    qr.add_data(content)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


def get_payment_qr_url(group_id: str) -> str:
    """Build payment URL for QR code."""
    return f"{settings.APP_BASE_URL}/pay/{group_id}"
