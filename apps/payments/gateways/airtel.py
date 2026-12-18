"""Airtel Money gateway adapter (structure, requires credentials).

Implements the documented Airtel Money Collection flow with the standard
library only. Requires PAYMENT_GATEWAY=airtel_money and Airtel credentials.

Security notes:
  - Callbacks are treated as hints (`verified_with_provider=False`).
    A payment is confirmed only after a server-to-server status query
    (GET /standard/v1/payments/{id}) reports a successful transaction status.
  - Refund API support is not implemented in this adapter. Admin must
    process refunds manually; the refund stays pending.
"""
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from decimal import Decimal, InvalidOperation

from django.conf import settings
from .base import BaseGateway, CallbackResult, GatewayNotConfigured, InitiationResult, RefundResult

logger = logging.getLogger(__name__)

# Airtel transaction status codes: TS = successful, TF = failed, TA = ambiguous/pending, TIP = in progress.
SUCCESS_CODES = {"TS"}
FAILED_CODES = {"TF", "TAT"}


class AirtelGateway(BaseGateway):
    name = "airtel_money"
    display_name = "Airtel Money"

    def __init__(self):
        self.cfg = settings.PAYMENTS["AIRTEL"]
        self._token = None
        self._token_expires_at = 0

    def is_configured(self) -> bool:
        return all([self.cfg.get("CLIENT_ID"), self.cfg.get("CLIENT_SECRET"), self.cfg.get("BASE_URL")])

    def _require_config(self):
        if not self.is_configured():
            raise GatewayNotConfigured(
                "Airtel Money is not configured. Set AIRTEL_MONEY_CLIENT_ID and AIRTEL_MONEY_CLIENT_SECRET."
            )

    def _http(self, method, path, body=None, headers=None, form=False, timeout=25):
        url = f"{self.cfg['BASE_URL'].rstrip('/')}{path}"
        if form and body is not None:
            data = urllib.parse.urlencode(body).encode("utf-8")
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
        else:
            data = None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Accept", "*/*")
        if form and body is not None:
            request.add_header("Content-Type", "application/x-www-form-urlencoded")
        elif body is not None:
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
            logger.warning("Airtel Money request failed: %s", exc)
            return 0, {"error": str(exc)}

    def _get_token(self) -> str:
        self._require_config()
        if self._token and time.time() < self._token_expires_at:
            return self._token
        status, payload = self._http(
            "POST",
            "/auth/oauth2/token",
            body={
                "client_id": self.cfg["CLIENT_ID"],
                "client_secret": self.cfg["CLIENT_SECRET"],
                "grant_type": "client_credentials",
            },
            form=True,
        )
        if status != 200 or "access_token" not in payload:
            raise GatewayNotConfigured(f"Could not authenticate with Airtel Money (HTTP {status}).")
        self._token = payload["access_token"]
        self._token_expires_at = time.time() + int(payload.get("expires_in", 3600)) - 60
        return self._token

    def _msisdn(self, phone: str) -> str:
        digits = "".join(ch for ch in (phone or "") if ch.isdigit())
        if digits.startswith("0"):
            digits = "250" + digits[1:]
        if not digits.startswith("250") and len(digits) == 9:
            digits = "250" + digits
        return digits

    def initiate(self, payment) -> InitiationResult:
        try:
            self._require_config()
            token = self._get_token()
        except GatewayNotConfigured as exc:
            return InitiationResult(ok=False, error=str(exc))
        msisdn = self._msisdn(payment.payer.phone or "")
        if not msisdn:
            return InitiationResult(ok=False, error="Your profile has no phone number for Airtel Money.")
        airtel_id = str(uuid.uuid4())
        status, payload = self._http(
            "POST",
            "/merchant/v1/payments/",
            body={
                "reference": f"RVC {payment.reference}",
                "subscriber": {"country": self.cfg["COUNTRY"], "currency": self.cfg["CURRENCY"], "msisdn": msisdn},
                "transaction": {
                    "amount": int(payment.amount),
                    "country": self.cfg["COUNTRY"],
                    "currency": self.cfg["CURRENCY"],
                    "id": airtel_id,
                },
            },
            headers={
                "Authorization": f"Bearer {token}",
                "X-Country": self.cfg["COUNTRY"],
                "X-Currency": self.cfg["CURRENCY"],
            },
        )
        if status in (200, 201) and str(payload.get("status", "")).upper() in ("SUCCESS", "S"):
            return InitiationResult(
                ok=True,
                checkout_url="",
                gateway_reference=airtel_id,
                instructions="We sent an Airtel Money payment prompt to your phone. Approve it to confirm your booking. This page updates automatically.",
            )
        return InitiationResult(ok=False, error=f"Airtel Money rejected the payment request (HTTP {status}).")

    def verify_callback(self, *, headers, body: bytes) -> CallbackResult:
        try:
            payload = json.loads((body or b"").decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return CallbackResult(valid=False, error="Malformed Airtel callback.")
        transaction = payload.get("transaction") or {}
        airtel_id = str(transaction.get("id") or payload.get("id") or "")
        code = str(transaction.get("status_code") or transaction.get("airtel_money_id_status") or "").upper()
        if not airtel_id:
            return CallbackResult(valid=False, error="Missing transaction id.")
        mapped = "successful" if code in SUCCESS_CODES else "pending" if code in ("TA", "TIP", "") else "failed"
        return CallbackResult(
            valid=True,
            event_id=f"{airtel_id}:{code or 'UNKNOWN'}",
            gateway_reference=airtel_id,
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
            f"/standard/v1/payments/{payment.gateway_reference}",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Country": self.cfg["COUNTRY"],
                "X-Currency": self.cfg["CURRENCY"],
            },
        )
        if status != 200:
            return None
        data = payload.get("data") or {}
        transaction = data.get("transaction") or {}
        code = str(transaction.get("status_code") or data.get("status") or "").upper()
        mapped = "successful" if code in SUCCESS_CODES else "failed" if code in FAILED_CODES else "pending"
        amount = None
        try:
            if transaction.get("amount") is not None:
                amount = Decimal(str(transaction["amount"]))
        except (InvalidOperation, ValueError):
            amount = None
        return CallbackResult(
            valid=True,
            event_id=f"{payment.gateway_reference}:{code}",
            reference=payment.reference,
            gateway_reference=payment.gateway_reference,
            status=mapped,
            amount=amount,
            raw=payload,
            verified_with_provider=True,
        )

    def refund(self, payment, refund) -> RefundResult:
        return RefundResult(
            ok=False,
            error="Airtel Money refunds are not automated. Process this refund in the Airtel Money portal and mark it done.",
        )
