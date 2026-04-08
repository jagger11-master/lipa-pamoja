"""ID generation utilities."""
import uuid


def generate_id(length: int = 12) -> str:
    """Generate a short unique ID for groups, participants, payments."""
    return uuid.uuid4().hex[:length]
