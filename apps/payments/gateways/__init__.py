"""Payment gateway registry.

Selected with the `PAYMENT_GATEWAY` environment setting:
  - sandbox     : local HMAC-signed test gateway. Development only. No real money.
  - mtn_momo    : MTN Mobile Money Collections API (requires credentials).
  - airtel_money: Airtel Money Collection API (requires credentials).
"""
from django.conf import settings

from .airtel import AirtelGateway
from .base import (
    BaseGateway,
    CallbackResult,
    GatewayNotConfigured,
    InitiationResult,
    PaymentGatewayError,
    RefundResult,
)
from .mtn_momo import MtnMomoGateway
from .sandbox import SandboxGateway

GATEWAYS = {
    SandboxGateway.name: SandboxGateway,
    MtnMomoGateway.name: MtnMomoGateway,
    AirtelGateway.name: AirtelGateway,
}


def get_gateway(name=None) -> BaseGateway:
    name = name or settings.PAYMENTS.get("GATEWAY", "sandbox")
    if name not in GATEWAYS:
        raise GatewayNotConfigured(f"Unknown payment gateway '{name}'.")
    if name == SandboxGateway.name and not (settings.DEBUG or getattr(settings, "DEMO_MODE", False)):
        raise GatewayNotConfigured(
            "The sandbox payment gateway is disabled outside debug/demo mode. "
            "Configure a real gateway or set DEMO_MODE=True."
        )
    return GATEWAYS[name]()


__all__ = [
    "BaseGateway",
    "CallbackResult",
    "GatewayNotConfigured",
    "InitiationResult",
    "PaymentGatewayError",
    "RefundResult",
    "get_gateway",
    "GATEWAYS",
]
