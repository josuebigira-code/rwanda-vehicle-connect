# Payment gateway setup

## Sandbox (default)

No credentials needed. `PAYMENT_GATEWAY=sandbox` runs a local HMAC-signed
gateway for testing. It is disabled when `DEBUG=False` unless `DEMO_MODE=True`.

## MTN MoMo

Set `PAYMENT_GATEWAY=mtn_momo` and `MTN_MOMO_SUBSCRIPTION_KEY`,
`MTN_MOMO_API_USER`, `MTN_MOMO_API_KEY`, `MTN_MOMO_TARGET_ENV`. Run
`python manage.py payment_gateway_check --test-auth`.

## Airtel Money

Set `PAYMENT_GATEWAY=airtel_money` and `AIRTEL_MONEY_CLIENT_ID`,
`AIRTEL_MONEY_CLIENT_SECRET`. Refunds are processed in the Airtel portal and
marked done by an admin.

## Callbacks

Gateway callbacks arrive at `/payments/callback/<gateway>/`. They are
signature-verified and idempotent. The scheduled task `refresh_pending_payments`
confirms payments when a callback was lost.
