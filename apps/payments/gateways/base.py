"""Common payment gateway interface and result objects."""
from dataclasses import dataclass, field
from decimal import Decimal


class PaymentGatewayError(Exception):
    """Base error for payment gateway problems."""


class GatewayNotConfigured(PaymentGatewayError):
    """The gateway has no credentials or is disabled."""


@dataclass
class InitiationResult:
    ok: bool
    checkout_url: str = ""
    gateway_reference: str = ""
    instructions: str = ""
    error: str = ""


@dataclass
class CallbackResult:
    """Normalised result of a gateway callback or status verification.

    `verified_with_provider` is True only when the result was authenticated
    (valid signature) or confirmed by a server-to-server status query.
    """

    valid: bool
    event_id: str = ""
    reference: str = ""
    gateway_reference: str = ""
    status: str = "pending"  # successful | failed | pending
    amount: Decimal | None = None
    raw: dict = field(default_factory=dict)
    verified_with_provider: bool = False
    error: str = ""


@dataclass
class RefundResult:
    ok: bool
    gateway_reference: str = ""
    error: str = ""


class BaseGateway:
    name = "base"
    display_name = "Base gateway"

    def is_configured(self) -> bool:
        return False

    def initiate(self, payment) -> InitiationResult:
        raise NotImplementedError

    def verify_callback(self, *, headers, body: bytes) -> CallbackResult:
        """Authenticate and parse a callback. Must never trust the body alone."""
        raise NotImplementedError

    def verify_status(self, payment) -> CallbackResult | None:
        """Server-to-server status query. Return None when unsupported."""
        return None

    def refund(self, payment, refund) -> RefundResult:
        return RefundResult(ok=False, error="Refunds are not implemented for this gateway. Process the refund manually.")
