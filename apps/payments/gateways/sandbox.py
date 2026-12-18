"""Local sandbox gateway for development and automated tests.

Moves no real money. Callbacks use the same HMAC-SHA256 verification path as
production gateways so the callback-handling code is exercised for real.
Enabled only while DEBUG=True (see gateways/__init__.py).
"""
import hashlib
import hmac
import json
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.urls import reverse

from .base import BaseGateway, CallbackResult, InitiationResult, RefundResult


class SandboxGateway(BaseGateway):
    name = "sandbox"
    display_name = "Sandbox test gateway (no real money)"
    SIGNATURE_HEADER = "X-Sandbox-Signature"

    def __init__(self):
        secret = settings.PAYMENTS.get("SANDBOX_SECRET") or ""
        if not secret:
            # Deterministic development fallback derived from SECRET_KEY.
            secret = hashlib.sha256(f"rvc-sandbox:{settings.SECRET_KEY}".encode()).hexdigest()
        self.secret = secret

    def is_configured(self) -> bool:
        return True

    def sign(self, raw_body: bytes) -> str:
        return hmac.new(self.secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()

    def initiate(self, payment) -> InitiationResult:
        gateway_reference = f"SBX-{payment.reference}"
        return InitiationResult(
            ok=True,
            checkout_url=reverse("payments:sandbox_checkout", args=[payment.reference]),
            gateway_reference=gateway_reference,
            instructions="Sandbox gateway: approve or decline the test payment on the next page. No real money moves.",
        )

    def verify_callback(self, *, headers, body: bytes) -> CallbackResult:
        signature = ""
        for key in headers.keys():
            if key.lower() == self.SIGNATURE_HEADER.lower():
                signature = headers[key]
                break
        expected = self.sign(body or b"")
        if not signature or not hmac.compare_digest(str(signature), expected):
            return CallbackResult(valid=False, error="Invalid sandbox signature.")
        try:
            payload = json.loads((body or b"").decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return CallbackResult(valid=False, error="Malformed sandbox payload.")
        reference = str(payload.get("reference") or "")
        event_id = str(payload.get("event_id") or "")
        status = str(payload.get("status") or "")
        if not reference or not event_id or status not in ("successful", "failed"):
            return CallbackResult(valid=False, error="Incomplete sandbox payload.")
        amount = None
        if payload.get("amount") is not None:
            try:
                amount = Decimal(str(payload["amount"]))
            except (InvalidOperation, ValueError):
                return CallbackResult(valid=False, error="Invalid amount in sandbox payload.")
        return CallbackResult(
            valid=True,
            event_id=event_id,
            reference=reference,
            gateway_reference=str(payload.get("gateway_reference") or ""),
            status=status,
            amount=amount,
            raw=payload,
            verified_with_provider=True,  # HMAC signature verified above
        )

    def refund(self, payment, refund) -> RefundResult:
        return RefundResult(ok=True, gateway_reference=f"SBXREF-{refund.pk}")
