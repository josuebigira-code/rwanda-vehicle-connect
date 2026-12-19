from django.urls import path

from . import views

app_name = "payments"

urlpatterns = [
    # Gateway callback must come before the generic <reference> patterns,
    # otherwise "callback/sandbox/" is captured as reference="callback".
    path("export/payments.csv", views.export_payments_csv, name="export_payments"),
    path("callback/<str:gateway_name>/", views.gateway_callback, name="callback"),
    path("<str:reference>/checkout/", views.checkout, name="checkout"),
    path("<str:reference>/pending/", views.payment_pending, name="pending"),
    path("<str:reference>/return/", views.payment_return, name="return"),
    path("<str:reference>/status/", views.payment_status, name="status"),
    path("<str:reference>/invoice/", views.payment_invoice, name="invoice"),
    path("<str:reference>/sandbox/", views.sandbox_checkout, name="sandbox_checkout"),
    path("<str:reference>/sandbox/simulate/", views.sandbox_simulate, name="sandbox_simulate"),
]
