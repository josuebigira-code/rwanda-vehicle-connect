import json
import uuid
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

import csv
from django.http import HttpResponse

from apps.core.decorators import rate_limit
from apps.core.services import log_audit
from .gateways import get_gateway
from .gateways.sandbox import SandboxGateway
from .models import Payment
from .services import initiate_payment, process_gateway_callback

PAYMENT_ACCESS_STATUSES = (
    Payment.Status.PENDING,
    Payment.Status.PROCESSING,
    Payment.Status.FAILED,
    Payment.Status.SUCCESSFUL,
    Payment.Status.PARTIALLY_REFUNDED,
    Payment.Status.REFUNDED,
    Payment.Status.CANCELLED,
)


def _can_view_payment(user, payment: Payment) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_platform_admin or payment.payer_id == user.pk:
        return True
    return bool(payment.provider and payment.provider.user_id == user.pk)


@login_required
@require_GET
@rate_limit("payments", limit=60, window_seconds=60)
def checkout(request, reference):
    """Start or resume a payment with the selected gateway."""
    payment = get_object_or_404(Payment.objects.select_related("payer"), reference=reference)
    if payment.payer_id != request.user.pk and not request.user.is_platform_admin:
        raise Http404("Payment not found.")
    if payment.status == Payment.Status.SUCCESSFUL:
        return redirect("payments:return", reference=payment.reference)
    if payment.status in (Payment.Status.FAILED, Payment.Status.CANCELLED, Payment.Status.REFUNDED):
        return redirect("payments:return", reference=payment.reference)
    if payment.status == Payment.Status.PENDING or not payment.checkout_url:
        payment = initiate_payment(payment)
    if payment.checkout_url:
        return redirect(payment.checkout_url)
    return redirect("payments:pending", reference=payment.reference)


@login_required
@require_GET
def payment_pending(request, reference):
    """Shown while a push payment (Mobile Money prompt) awaits confirmation."""
    payment = get_object_or_404(Payment, reference=reference)
    if not _can_view_payment(request.user, payment):
        raise Http404("Payment not found.")
    if payment.status == Payment.Status.SUCCESSFUL:
        return redirect("payments:return", reference=payment.reference)
    return render(request, "payments/pending.html", {"payment": payment})


@login_required
@require_GET
def payment_return(request, reference):
    """Gateway return page. Status always comes from the database, never from the URL."""
    payment = get_object_or_404(Payment.objects.select_related("payer", "provider"), reference=reference)
    if not _can_view_payment(request.user, payment):
        raise Http404("Payment not found.")
    next_url = None
    if payment.is_successful:
        if payment.passenger_booking_id:
            next_url = reverse("shared_transport:booking_detail", args=[payment.passenger_booking.reference])
        elif payment.rental_booking_id:
            next_url = reverse("rentals:detail", args=[payment.rental_booking.reference])
        elif payment.purpose == Payment.Purpose.SUBSCRIPTION:
            next_url = reverse("dashboard:provider_subscription")
    return render(request, "payments/return.html", {"payment": payment, "next_url": next_url})


@login_required
@require_GET
def payment_status(request, reference):
    """JSON status for polling (HTMX / fetch)."""
    payment = get_object_or_404(Payment, reference=reference)
    if not _can_view_payment(request.user, payment):
        raise Http404("Payment not found.")
    return JsonResponse(
        {
            "reference": payment.reference,
            "status": payment.status,
            "is_successful": payment.is_successful,
            "failure_reason": payment.failure_reason,
            "redirect_url": reverse("payments:return", args=[payment.reference]),
        }
    )


# --------------------------------------------------------------------------- #
# Sandbox gateway (development only)
# --------------------------------------------------------------------------- #
def _sandbox_available(payment) -> bool:
    demo_mode = settings.DEBUG or getattr(settings, "DEMO_MODE", False)
    return demo_mode and settings.PAYMENTS.get("GATEWAY", "sandbox") == "sandbox"


@login_required
@require_GET
def sandbox_checkout(request, reference):
    """Test checkout page. Approves or declines a test payment. No real money."""
    payment = get_object_or_404(Payment, reference=reference)
    if payment.payer_id != request.user.pk and not request.user.is_platform_admin:
        raise Http404("Payment not found.")
    if not _sandbox_available(payment) or payment.gateway not in ("", "sandbox"):
        raise Http404("Sandbox checkout is not available.")
    if payment.status == Payment.Status.SUCCESSFUL:
        return redirect("payments:return", reference=payment.reference)
    if payment.status == Payment.Status.PENDING:
        payment = initiate_payment(payment, "sandbox")
    return render(request, "payments/sandbox_checkout.html", {"payment": payment})


@login_required
@require_POST
@rate_limit("payments", limit=30, window_seconds=60)
def sandbox_simulate(request, reference):
    """Build an HMAC-signed callback (as the sandbox provider would) and process it."""
    payment = get_object_or_404(Payment, reference=reference)
    if payment.payer_id != request.user.pk and not request.user.is_platform_admin:
        raise Http404("Payment not found.")
    if not _sandbox_available(payment) or payment.gateway not in ("", "sandbox"):
        raise Http404("Sandbox checkout is not available.")
    if payment.status == Payment.Status.SUCCESSFUL:
        return redirect("payments:return", reference=payment.reference)

    decision = request.POST.get("decision", "approve")
    status = "successful" if decision == "approve" else "failed"
    gateway = SandboxGateway()
    payload = {
        "event_id": str(uuid.uuid4()),
        "reference": payment.reference,
        "gateway_reference": payment.gateway_reference or f"SBX-{payment.reference}",
        "status": status,
        "amount": str(Decimal(payment.amount)),
        "reason": "Declined by payer in sandbox checkout." if status == "failed" else "",
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = {gateway.SIGNATURE_HEADER: gateway.sign(raw)}
    process_gateway_callback("sandbox", headers, raw)
    return redirect("payments:return", reference=payment.reference)


# --------------------------------------------------------------------------- #
# Real gateway callback endpoint
# --------------------------------------------------------------------------- #
CALLBACK_MAX_BYTES = 64 * 1024
CALLBACK_RATE_LIMIT = 60
CALLBACK_RATE_WINDOW = 60


@csrf_exempt
@require_POST
def gateway_callback(request, gateway_name):
    """CSRF-exempt endpoint for payment providers. Authenticated by signature
    verification / server-to-server confirmation inside the service layer."""
    from django.core.cache import cache
    from apps.core.services import client_ip

    ip = client_ip(request) or "unknown"
    rate_key = f"payment_callback:{ip}"
    count = cache.get(rate_key, 0)
    if count >= CALLBACK_RATE_LIMIT:
        log_audit(None, "payment.callback_rate_limited", description=f"{gateway_name} from {ip}", request=request)
        return JsonResponse({"received": False, "error": "Rate limited."}, status=429)
    cache.set(rate_key, count + 1, CALLBACK_RATE_WINDOW)

    try:
        body = request.body
    except Exception:
        body = b""
    if len(body) > CALLBACK_MAX_BYTES:
        log_audit(None, "payment.callback_rejected", description=f"{gateway_name}: payload too large from {ip}", request=request)
        return JsonResponse({"received": False, "error": "Payload too large."}, status=413)
    headers = {key: value for key, value in request.headers.items()}
    result = process_gateway_callback(gateway_name, headers, body)
    if result.get("ok"):
        return JsonResponse({"received": True, "status": result.get("status", "pending")})
    log_audit(None, "payment.callback_rejected", description=f"{gateway_name}: {result.get('error', '')}"[:300], request=request)
    return JsonResponse({"received": False, "error": result.get("error", "Rejected")}, status=400)


@login_required
@require_GET
def payment_invoice(request, reference):
    """Download a PDF invoice/receipt for a payment."""
    payment = get_object_or_404(Payment.objects.select_related("payer", "provider"), reference=reference)
    if not _can_view_payment(request.user, payment):
        raise Http404("Payment not found.")

    from io import BytesIO
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 60
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(50, y, "Rwanda Vehicle Connect - Invoice")
    y -= 30
    pdf.setFont("Helvetica", 11)
    lines = [
        f"Invoice reference: {payment.reference}",
        f"Payer: {payment.payer.get_full_name()} ({payment.payer.email})",
        f"Provider: {getattr(payment.provider, 'business_name', '') or getattr(payment.provider, 'user', '')}",
        f"Purpose: {payment.get_purpose_display() if hasattr(payment, 'get_purpose_display') else payment.purpose}",
        f"Amount: {payment.amount} RWF",
        f"Status: {payment.get_status_display() if hasattr(payment, 'get_status_display') else payment.status}",
        f"Date: {payment.created_at.strftime('%Y-%m-%d %H:%M')}",
    ]
    for line in lines:
        pdf.drawString(50, y, line)
        y -= 20
    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="invoice-{payment.reference}.pdf"'
    return response


@login_required
@require_GET
def export_payments_csv(request):
    """Download a CSV export of payments (admin only)."""
    if not getattr(request.user, "is_platform_admin", False):
        raise Http404("Not found.")
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="payments.csv"'
    writer = csv.writer(response)
    writer.writerow(["reference", "payer", "provider", "purpose", "method", "status", "amount", "created_at", "paid_at"])
    for payment in Payment.objects.select_related("payer", "provider").order_by("-created_at"):
        writer.writerow([
            payment.reference,
            getattr(payment.payer, "email", ""),
            getattr(payment.provider, "display_name", "") or getattr(payment.provider, "business_name", ""),
            payment.purpose,
            payment.method,
            payment.status,
            payment.amount,
            payment.created_at.isoformat() if payment.created_at else "",
            payment.paid_at.isoformat() if payment.paid_at else "",
        ])
    return response
