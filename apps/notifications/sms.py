"""SMS delivery for notifications.

Providers (set SMS_PROVIDER):
  - console        : logs the message. Default for development and tests.
  - africastalking : Africa's Talking SMS API (username + API key).
  - twilio         : Twilio Programmable SMS (account SID, auth token, from number).
"""
import base64
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)


class SmsError(Exception):
    """The SMS could not be sent."""


def sms_provider() -> str:
    return (getattr(settings, "SMS_PROVIDER", "console") or "console").strip().lower()


def normalise_phone(phone: str) -> str:
    """Turn a Rwandan number into +2507XXXXXXXX. Returns '' when empty."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if not digits:
        return ""
    if digits.startswith("250") and len(digits) == 12:
        return "+" + digits
    if digits.startswith("0") and len(digits) == 10:
        return "+250" + digits[1:]
    if len(digits) == 9:
        return "+250" + digits
    return "+" + digits


def sms_is_configured() -> bool:
    provider = sms_provider()
    if provider == "console":
        return True
    if provider == "africastalking":
        return bool(settings.AFRICASTALKING_USERNAME and settings.AFRICASTALKING_API_KEY)
    if provider == "twilio":
        return bool(settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN and settings.TWILIO_FROM_NUMBER)
    return False


def _post(url: str, payload: bytes, headers: dict) -> tuple[int, str]:
    request = urllib.request.Request(url, data=payload, method="POST")
    for key, value in headers.items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=settings.SMS_TIMEOUT) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError) as exc:
        raise SmsError(f"SMS provider request failed: {exc}") from exc


def send_sms(phone: str, message: str) -> dict:
    """Send one SMS. Raises SmsError when the provider rejects it."""
    to = normalise_phone(phone)
    if not to:
        raise SmsError("No phone number is available for SMS.")
    body = (message or "").strip()[:480]
    if not body:
        raise SmsError("The SMS message is empty.")
    provider = sms_provider()

    if provider == "console":
        logger.info("SMS (console) to %s: %s", to, body)
        return {"ok": True, "provider": "console", "to": to}

    if provider == "africastalking":
        if not sms_is_configured():
            raise SmsError("Africa's Talking is not configured. Set AFRICASTALKING_USERNAME and AFRICASTALKING_API_KEY.")
        url = settings.AFRICASTALKING_BASE_URL.rstrip("/") + "/version1/messaging"
        form = urllib.parse.urlencode(
            {
                "username": settings.AFRICASTALKING_USERNAME,
                "to": to,
                "message": body,
                "from": settings.SMS_SENDER_ID,
            }
        ).encode("utf-8")
        status, raw = _post(
            url,
            form,
            {
                "apiKey": settings.AFRICASTALKING_API_KEY,
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
        )
        if status not in (200, 201):
            raise SmsError(f"Africa's Talking returned HTTP {status}.")
        try:
            data = json.loads(raw or "{}")
        except ValueError as exc:
            raise SmsError("Africa's Talking returned an unreadable response.") from exc
        recipients = data.get("SMSMessageData", {}).get("Recipients") or []
        if not recipients or str(recipients[0].get("statusCode")) not in ("100", "101"):
            detail = recipients[0].get("status") if recipients else "no recipient status"
            raise SmsError(f"Africa's Talking did not accept the message: {detail}")
        return {
            "ok": True,
            "provider": "africastalking",
            "to": to,
            "message_id": str(recipients[0].get("messageId") or ""),
        }

    if provider == "twilio":
        if not sms_is_configured():
            raise SmsError("Twilio is not configured. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER.")
        url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.TWILIO_ACCOUNT_SID}/Messages.json"
        form = urllib.parse.urlencode(
            {"From": settings.TWILIO_FROM_NUMBER, "To": to, "Body": body}
        ).encode("utf-8")
        auth = base64.b64encode(
            f"{settings.TWILIO_ACCOUNT_SID}:{settings.TWILIO_AUTH_TOKEN}".encode("utf-8")
        ).decode("ascii")
        status, raw = _post(
            url,
            form,
            {
                "Authorization": f"Basic {auth}",
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
        )
        if status not in (200, 201):
            raise SmsError(f"Twilio returned HTTP {status}.")
        try:
            data = json.loads(raw or "{}")
        except ValueError:
            data = {}
        return {"ok": True, "provider": "twilio", "to": to, "message_id": str(data.get("sid") or "")}

    raise SmsError(f"Unknown SMS provider '{provider}'. Use console, africastalking or twilio.")
