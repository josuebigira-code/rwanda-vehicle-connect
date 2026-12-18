"""Shared validators for phone numbers and uploaded files."""
import os
import re

from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator

PHONE_DOCUMENT_EXTENSIONS = ["pdf", "jpg", "jpeg", "png"]
IMAGE_EXTENSIONS = ["jpg", "jpeg", "png", "webp"]
MAX_DOCUMENT_SIZE = 5 * 1024 * 1024  # 5 MB
MAX_IMAGE_SIZE = 5 * 1024 * 1024  # 5 MB

_RWANDA_PHONE_RE = re.compile(r"^(?:\+?250|0)?7[2389]\d{7}$")


def normalize_rwanda_phone(value: str) -> str:
    """Validate and normalise a Rwandan mobile number to +2507XXXXXXXX.

    Accepts 078..., 072..., 073..., 079..., 25078..., +25078...
    """
    if not value:
        raise ValidationError("Enter a phone number.")
    cleaned = re.sub(r"[\s\-()]", "", str(value))
    if not _RWANDA_PHONE_RE.match(cleaned):
        raise ValidationError("Enter a valid Rwandan mobile number, for example 0788123456.")
    digits = cleaned[-9:]
    return f"+250{digits}"


def validate_document_file(file):
    FileExtensionValidator(PHONE_DOCUMENT_EXTENSIONS)(file)
    if file.size > MAX_DOCUMENT_SIZE:
        raise ValidationError("Documents must be 5 MB or smaller.")


def validate_image_file(file):
    FileExtensionValidator(IMAGE_EXTENSIONS)(file)
    if file.size > MAX_IMAGE_SIZE:
        raise ValidationError("Images must be 5 MB or smaller.")
    ext = os.path.splitext(file.name)[1].lower().lstrip(".")
    if ext == "webp":
        # Pillow supports webp only when built with it; validate via Pillow when possible.
        try:
            from PIL import Image

            Image.open(file).verify()
        except Exception:
            raise ValidationError("Upload a valid image file (JPG, PNG or WebP).")


def validate_image_with_pillow(file):
    """Full content check for uploaded vehicle images."""
    validate_image_file(file)
    from PIL import Image

    try:
        img = Image.open(file)
        img.verify()
    except Exception:
        raise ValidationError("The uploaded file is not a valid image.")
    finally:
        try:
            file.seek(0)
        except Exception:
            pass

def rwanda_momo_phone_validator(value):
    """Validate an MTN (078) or Airtel (079) Rwanda mobile number."""
    from django.core.exceptions import ValidationError

    normalized = normalize_rwanda_phone(value)
    import re

    if not re.fullmatch(r"\+2507[89]\d{7}", normalized):
        raise ValidationError("Enter a valid Rwanda mobile number (MTN 078 or Airtel 079).")
    return normalized
