"""MTN Mobile Money (MoMo Collections) gateway adapter.

Implements the documented MoMo Collections API flow with the standard library
only. Requires PAYMENT_GATEWAY=mtn_momo and the MTN_MOMO_* credentials.

Security notes:
  - MoMo callbacks are not signed. A callback is therefore treated as a hint
    only (`verified_with_provider=False`), and the payment is confirmed only
    after a server-to-server GET /requesttopay/{referenceId} returns SUCCESSFUL
    and the amount matches.
  - `PAYMENT_CALLBACK_BASE_URL` must be a public HTTPS URL for production.
"""
import base64
import json
import logging
import time
import urllib.error
import urllib.request
import uuid
from decimal import Decimal, InvalidOperation

from django.conf import settings
from .base import BaseGateway, CallbackResult, GatewayNotConfigured, InitiationResult, RefundResult

logger = logging.getLogger(__name__)


class MtnMomoGateway(BaseGateway):
    name = "mtn_momo"
    display_name = "MTN Mobile Money"

    def __init__(self):
        self.cfg = settings.PAYMENTS["MTN_MOMO"]
        self._token = None
        self._token_expires_at = 0

    def is_configured(self) -> bool:
        return all(
            [
                self.cfg.get("SUBSCRIPTION_KEY"),
                self.cfg.get("API_USER"),
                self.cfg.get("API_KEY"),
                self.cfg.get("BASE_URL"),
            ]
        )

    def _require_config(self):
        if not self.is_configured():
            raise GatewayNotConfigured(
                "MTN Mobile Money is not configured. Set MTN_MOMO_SUBSCRIPTION_KEY, MTN_MOMO_API_USER and MTN_MOMO_API_KEY."
            )

    def _http(self, method, path, body=None, headers=None, timeout=25):
        url = f"{self.cfg['BASE_URL'].rstrip('/')}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8") or "{}"
                return response.status, json.loads(raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace") or "{}"
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = {"raw": raw}
            return exc.code, parsed
        except (urllib.error.URLError, TimeoutError) as exc:
            logger.warning("MTN MoMo request failed: %s", exc)
            return 0, {"error": str(exc)}

    def _get_token(self) -> str:
        self._require_config()
        if self._token and time.time() < self._token_expires_at:
            return self._token
        credentials = base64.b64encode(f"{self.cfg['API_USER']}:{self.cfg['API_KEY']}".encode()).decode()
        status, payload = self._http(
            "POST",
            "/collection/token/",
            headers={
                "Authorization": f"Basic {credentials}",
                "Ocp-Apim-Subscription-Key": self.cfg["SUBSCRIPTION_KEY"],
            },
        )
        if status != 200 or "access_token" not in payload:
            raise GatewayNotConfigured(f"Could not authenticate with MTN MoMo (HTTP {status}).")
        self._token = payload["access_token"]
        self._token_expires_at = time.time() + int(payload.get("expires_in", 3600)) - 60
        return self._token

    def initiate(self, payment) -> InitiationResult:
        try:
            self._require_config()
        except GatewayNotConfigured as exc:
            return InitiationResult(ok=False, error=str(exc))
        phone_digits = "".join(ch for ch in (payment.payer.phone or "") if ch.isdigit())
        if phone_digits.startswith("0"):
            phone_digits = "250" + phone_digits[1:]
        if not phone_digits:
            return InitiationResult(ok=False, error="Your profile has no phone number for Mobile Money.")
        try:
            token = self._get_token()
        except GatewayNotConfigured as exc:
            return InitiationResult(ok=False, error=str(exc))
        reference_id = str(uuid.uuid4())
        callback_url = f"{settings.PAYMENTS['CALLBACK_BASE_URL'].rstrip('/')}/payments/callback/mtn_momo/"
        body = {
            "amount": str(int(payment.amount)),
            "currency": self.cfg["CURRENCY"],
            "externalId": payment.reference,
            "payer": {"partyIdType": "MSISDN", "partyId": phone_digits},
            "payerMessage": f"Rwanda Vehicle Connect {payment.reference}"[:60],
            "payeeNote": "Transport marketplace payment",
        }
        status, payload = self._http(
            "POST",
            "/collection/v1_0/requesttopay",
            body=body,
            headers={
                "Authorization": f"Bearer {token}",
                "X-Reference-Id": reference_id,
                "X-Target-Environment": self.cfg["TARGET_ENVIRONMENT"],
                "Ocp-Apim-Subscription-Key": self.cfg["SUBSCRIPTION_KEY"],
                "X-Callback-Url": callback_url,
            },
        )
        if status in (200, 202):
            return InitiationResult(
                ok=True,
                checkout_url="",
                gateway_reference=reference_id,
                instructions="We sent a payment request to your phone. Approve it in MTN MoMo. This page updates automatically when the payment is confirmed.",
            )
        return InitiationResult(ok=False, error=f"MTN MoMo rejected the payment request (HTTP {status}).")

    def verify_callback(self, *, headers, body: bytes) -> CallbackResult:
        """Parse an unsigned callback. Never trusted alone: service verifies status."""
        try:
            payload = json.loads((body or b"").decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return CallbackResult(valid=False, error="Malformed MoMo callback.")
        reference_id = str(payload.get("referenceId") or "")
        if not reference_id:
            return CallbackResult(valid=False, error="Missing referenceId.")
        status = str(payload.get("status") or "").upper()
        mapped = "successful" if status == "SUCCESSFUL" else "failed" if status in ("FAILED", "REJECTED", "TIMEOUT") else "pending"
        return CallbackResult(
            valid=True,
            event_id=f"{reference_id}:{status}",
            gateway_reference=reference_id,
            status=mapped,
            raw=payload,
            verified_with_provider=False,
        )

    def verify_status(self, payment) -> CallbackResult | None:
        if not payment.gateway_reference:
            return None
        try:
            token = self._get_token()
        except GatewayNotConfigured:
            return None
        status, payload = self._http(
            "GET",
            f"/collection/v1_0/requesttopay/{payment.gateway_reference}",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Target-Environment": self.cfg["TARGET_ENVIRONMENT"],
                "Ocp-Apim-Subscription-Key": self.cfg["SUBSCRIPTION_KEY"],
            },
        )
        if status != 200:
            return None
        provider_status = str(payload.get("status") or "").upper()
        mapped = "successful" if provider_status == "SUCCESSFUL" else "failed" if provider_status in ("FAILED", "REJECTED", "TIMEOUT") else "pending"
        amount = None
        try:
            if payload.get("amount") is not None:
                amount = Decimal(str(payload["amount"]))
        except (InvalidOperation, ValueError):
            amount = None
        return CallbackResult(
            valid=True,
            event_id=f"{payment.gateway_reference}:{provider_status}",
            reference=payment.reference,
            gateway_reference=payment.gateway_reference,
            status=mapped,
            amount=amount,
            raw=payload,
            verified_with_provider=True,
        )

    def refund(self, payment, refund) -> RefundResult:
        try:
            token = self._get_token()
        except GatewayNotConfigured as exc:
            return RefundResult(ok=False, error=str(exc))
        reference_id = str(uuid.uuid4())
        status, _payload = self._http(
            "POST",
            "/collection/v1_0/refund",
            body={
                "amount": str(int(refund.amount)),
                "currency": self.cfg["CURRENCY"],
                "externalId": f"REF-{refund.pk}",
                "payerMessage": "Rwanda Vehicle Connect refund"[:60],
                "payeeNote": "Booking refund",
            },
            headers={
                "Authorization": f"Bearer {token}",
                "X-Reference-Id": reference_id,
                "X-Target-Environment": self.cfg["TARGET_ENVIRONMENT"],
                "Ocp-Apim-Subscription-Key": self.cfg["SUBSCRIPTION_KEY"],
            },
        )
        if status in (200, 202):
            return RefundResult(ok=True, gateway_reference=reference_id)
        return RefundResult(ok=False, error=f"MTN MoMo rejected the refund (HTTP {status}).")
