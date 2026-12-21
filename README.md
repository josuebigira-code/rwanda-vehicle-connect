# Rwanda Vehicle Connect

A full-stack marketplace for **vehicle rentals** (Module A) and **shared passenger transport** (Module B) in Rwanda, covering all 30 districts.

Built with **Django 5.2** and **Django REST Framework**, with server-rendered templates (Bootstrap 5, HTMX, Alpine.js, Chart.js). No React or Next.js.

## Features

### Module A: Vehicle rentals
- Six categories: Cars, SUVs, Minivans, Vans, Buses and more (editable by admins).
- Instant booking by default. Providers can switch a vehicle to manual approval.
- No overlapping confirmed bookings: a row lock on the vehicle and an overlap check run in one database transaction.
- Pricing snapshots on every booking: daily, weekly and monthly rates, plus chauffeur fees.
- Self-drive or chauffeur-driven arrangements.
- Refundable deposit, and three payment policies set by the admin: `record_only`, `deposit`, `full_online`.

### Module B: Shared passenger transport
- Scheduled departures. Trips leave at the published time, never "when full".
- Trip statuses: scheduled, boarding, departed, arrived, delayed, cancelled.
- Seat selection on a seat map with held seats during payment.
- Online payment before confirmation, and a digital ticket with a signed QR payload.
- Route requests are demand signals, **not** bookings. Verified providers see demand and can publish a trip.
- Segment fields (`from_stop_order`, `to_stop_order`) prepare for intermediate-stop reservations.
- Recurring schedules generate trips for the next 7 days.
- Provider manifest with passenger check-in.

### Payments, commission and subscriptions
- Gateways: `sandbox` (HMAC-SHA256 signed test gateway, development only), `mtn_momo` and `airtel_money`.
- A payment is **never** marked paid because of a browser redirect. Only a verified callback (valid signature, or server-to-server status check) changes the status.
- Callbacks are idempotent: each gateway event is stored once with a unique idempotency key.
- Amount mismatches fail the payment and release seats.
- Refunds (full or partial), automatic refund when money arrives after a hold expired.
- Commission is recorded as **owed** (`accrued`) when a booking is confirmed. Example: 5% of RWF 100,000 = RWF 5,000. It becomes `settled` only when an admin marks a settlement as paid.
- Subscription plans: Free, Basic, Premium, Business. Free plans activate immediately. Paid plans activate only after payment verification.

### Security and operations
- Custom user model (`accounts.User`) with e-mail login and roles: customer, provider, driver, admin.
- Role-based access for customer, provider and admin dashboards.
- Object-level checks on bookings, payments, manifests and private documents.
- Private provider and vehicle documents are stored outside public media and served only through permission-checked views.
- Upload validation: images (JPEG, PNG, WebP, max 5 MB, checked with Pillow) and PDF documents.
- CSRF protection, password hashing, rate limiting on login, audit log for money and security events.
- Timezone `Africa/Kigali`, currency RWF.

## Quick start (local, SQLite)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        # optional for local SQLite development

python manage.py migrate
python manage.py seed_platform     # settings, categories, subscription plans
python manage.py seed_locations    # 30 districts, sectors, cells, villages, places
python manage.py create_admin --email admin@example.com --password "ChooseAStrongPass1!" --name "Admin"

python manage.py runserver 127.0.0.1:8000
```

Open http://127.0.0.1:8000.

Other useful commands:

```bash
python manage.py seed_all                 # seed_platform + seed_locations
python manage.py expire_seat_holds        # release expired seat holds (also a Celery beat task)
python manage.py test                     # run the test suite
```

## Configuration

All configuration is read from environment variables. See `.env.example` for the full list.

| Variable | Purpose |
| --- | --- |
| `DJANGO_SECRET_KEY` | Secret key. Set a long random value in production. |
| `DJANGO_DEBUG` | `True` for local development. Must be `False` in production. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names. |
| `DATABASE_URL` | Empty for SQLite. Use `postgres://user:pass@host:5432/db` in production. |
| `REDIS_URL`, `CELERY_TASK_ALWAYS_EAGER` | Celery broker for background tasks. Leave empty to run tasks inline. |
| `CRON_SECRET` | Shared secret for the scheduled-task endpoint `/internal/tasks/run/`. Empty disables it. |
| `STORAGE_BACKEND`, `AWS_*` | Durable media storage: `local` (default) or `s3` for AWS S3, Backblaze B2, Cloudflare R2, MinIO and DigitalOcean Spaces. See below. |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `EMAIL_TIMEOUT`, `DEFAULT_FROM_EMAIL` | SMTP e-mail delivery. `EMAIL_TIMEOUT` is in seconds (default 10). |
| `SMS_PROVIDER`, `SMS_SENDER_ID`, `AFRICASTALKING_*`, `TWILIO_*` | SMS notifications. `SMS_PROVIDER` is `console`, `africastalking` or `twilio`. See below. |
| `PAYMENT_GATEWAY` | `sandbox`, `mtn_momo` or `airtel_money`. The sandbox gateway is disabled when `DJANGO_DEBUG=False`. |
| `MTN_MOMO_*` | MTN Mobile Money API credentials. |
| `AIRTEL_MONEY_*` | Airtel Money API credentials. |
| `SITE_BASE_URL` | Public base URL used in e-mails and callbacks. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME` | Create the first administrator during the build step (`create_admin`). On Render, set `ADMIN_EMAIL` and `ADMIN_PASSWORD` in the dashboard; otherwise no admin account exists. |

### Durable media storage
By default, uploaded files are saved on local disk (`MEDIA_ROOT`). On hosts with an ephemeral filesystem such as Render, uploads are lost on redeploy or restart. To keep files, set `STORAGE_BACKEND=s3` and the `AWS_*` variables in `.env.example`. If the variables are missing, local development stays on the local filesystem.

- **Backblaze B2**: set the bucket, endpoint, region and a bucket-limited application key (see below).
- **AWS S3**: set the bucket, region and access keys. Set `AWS_S3_CUSTOM_DOMAIN` (or use CloudFront) if files are served from a CDN.
- **Cloudflare R2**: set `AWS_S3_REGION_NAME=auto` and `AWS_S3_ENDPOINT_URL=https://<account_id>.r2.cloudflarestorage.com`.
- **MinIO / DigitalOcean Spaces**: set the matching endpoint URL.

Public media uses the main bucket. Private documents (identity, licence, vehicle papers) use the `AWS_PRIVATE_STORAGE_PREFIX` prefix (default `private/`) or a separate private bucket with `AWS_PRIVATE_STORAGE_BUCKET_NAME`. Keep that bucket private. Private files are served only by permission-checked views. On Backblaze B2 the media files are in the private bucket too, so Django returns signed URLs with an expiry (`AWS_QUERYSTRING_EXPIRE`, default 3600 seconds). Existing local files are not migrated automatically; copy them to the bucket before switching.

#### Backblaze B2 setup
Use a private bucket named `rwanda-vehicle-connect`. The project region is `us-east-005` and the endpoint is `https://s3.us-east-005.backblazeb2.com`.

The Backblaze **master application key does not work with the S3-compatible API**. Make a limited key for each place that uses the bucket (local and Render):

1. In Backblaze B2 open **Application Keys** and click **Add a New Application Key**.
2. Set the name (for example `rwanda-vehicle-connect-render`).
3. Choose the bucket `rwanda-vehicle-connect` and access type **Read and Write**.
4. Enable **Allow List All Bucket Names**. This is needed for S3 SDKs.
5. Copy the `keyID` and the `applicationKey` when they appear. The `applicationKey` is shown only once.

Set these variables on Render under **Environment**:

| Variable | Value |
| --- | --- |
| `STORAGE_BACKEND` | `s3` |
| `AWS_STORAGE_BUCKET_NAME` | `rwanda-vehicle-connect` |
| `AWS_S3_ENDPOINT_URL` | `https://s3.us-east-005.backblazeb2.com` |
| `AWS_S3_REGION_NAME` | `us-east-005` |
| `AWS_ACCESS_KEY_ID` | the `keyID` of the limited key (secret, never commit it) |
| `AWS_SECRET_ACCESS_KEY` | the `applicationKey` of the limited key (secret, never commit it) |
| `AWS_QUERYSTRING_AUTH` | `True` (signed URLs for the private bucket) |
| `AWS_PRIVATE_STORAGE_PREFIX` | `private` |

On the Render service open **Environment**, add these keys, then save. Render restarts the service. On the free plan there is no persistent disk, so uploaded photos and documents survive a restart only when these variables are set.

After setting the variables, check the connection from the host shell:

```bash
python manage.py storage_check
```

The command writes, reads and deletes one small test file in public media and in private documents.

### Background jobs
Celery tasks run inline when `REDIS_URL` is empty. In production choose one option:

**Option A: external cron (works on the Render free plan).**
1. Set `CRON_SECRET` to a long random string in the server environment.
2. Add two GitHub repository secrets: `CRON_SECRET` (same value) and `PRODUCTION_URL` (for example `https://rwanda-vehicle-connect.onrender.com`).
3. The workflow `.github/workflows/scheduled-tasks.yml` calls `POST /internal/tasks/run/` every 5 minutes with the header `X-Cron-Key`. You can also start it by hand from the Actions tab.

The endpoint returns 404 when `CRON_SECRET` is empty and 403 for a wrong key. The same jobs run from the shell with `python manage.py run_scheduled_tasks`. Any other cron service can call the endpoint too.

**Option B: Celery worker and Beat (paid plan with Redis).** Set `REDIS_URL` and `CELERY_TASK_ALWAYS_EAGER=False`, then run:

```bash
celery -A config worker --loglevel=info
celery -A config beat --loglevel=info
```

Or on Render use a cron job that runs `python manage.py run_scheduled_tasks` every 5 minutes (see the commented entry in `render.yaml`).

The jobs are: seat-hold release, unpaid rental expiry, pending Mobile Money status refresh, 24-hour trip reminders, and subscription expiry. They are safe to run more often than their schedule.

### E-mail delivery
In production the SMTP backend is the default. Set `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_PORT`, `EMAIL_USE_TLS` and `DEFAULT_FROM_EMAIL` in the environment. Any SMTP provider works (your mail host, Gmail with an app password, Brevo, Resend, Mailgun). Test it with:

```bash
python manage.py send_test_email --to you@example.com
```

Example for Brevo (values for the Render dashboard):

| Variable | Value |
| --- | --- |
| `DJANGO_EMAIL_BACKEND` | `django.core.mail.backends.smtp.EmailBackend` |
| `EMAIL_HOST` | `smtp-relay.brevo.com` |
| `EMAIL_PORT` | `587` |
| `EMAIL_USE_TLS` | `True` |
| `EMAIL_HOST_USER` | your Brevo SMTP login (looks like `xxxxxxx@smtp-brevo.com`) |
| `EMAIL_HOST_PASSWORD` | your Brevo SMTP key (secret, never commit it) |
| `DEFAULT_FROM_EMAIL` | `VEHICLE <josuebigira@gmail.com>` (must be verified in Brevo) |
| `EMAIL_TIMEOUT` | `10` |

On the Render service open **Environment**, add these keys, then save. Render restarts the service.

E-mails cover password reset, booking and payment notifications, and support replies.

Note: password reset sends nothing if the e-mail address is not registered, by design (so attackers cannot discover which addresses have accounts). On Render, the administrator account is created only when `ADMIN_EMAIL` and `ADMIN_PASSWORD` are set; otherwise a reset requested for the admin e-mail silently does nothing.

### SMS notifications
Users can switch SMS on in Notification settings. `SMS_PROVIDER=console` (the default) writes the message to the log. To send real SMS, set `SMS_PROVIDER`:

- **africastalking**: set `AFRICASTALKING_USERNAME`, `AFRICASTALKING_API_KEY` and `SMS_SENDER_ID` (an approved sender ID, or leave the default).
- **twilio**: set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `TWILIO_FROM_NUMBER` (a Twilio number that can reach Rwanda).

Test it from the host shell:

```bash
python manage.py send_test_sms --to 0788123456
```

SMS is sent only to users who enabled the SMS switch and have a phone number in their profile.

### Payment gateway check
Check the payment setup without moving money:

```bash
python manage.py payment_gateway_check
python manage.py payment_gateway_check --test-auth
```

The command shows the selected gateway, checks its credentials, and with `--test-auth` asks the provider for an access token. The scheduled task `refresh_pending_payments` checks payments still processing and confirms them with the provider when a callback was lost.

### API documentation and versioning
The REST API is versioned under `/api/v1/`. The old `/api/` paths stay available as an alias. Interactive documentation:

- Swagger UI: `/api/docs/`
- ReDoc: `/api/redoc/`
- OpenAPI schema: `/api/schema/`

### Pending external integrations
- **MTN MoMo and Airtel Money**: adapters exist and are covered by offline tests with mocked responses, but they have not been tested against live credentials. Set the credentials in `.env` and run `python manage.py payment_gateway_check --test-auth` with each provider's sandbox before production. Airtel Money refunds are not automated; an admin processes them in the Airtel portal and marks the refund done.
- **Translations**: key public pages (navigation, footer, home, sign in, registration choice, vehicle search, trip search) are translated for Kinyarwanda, French and Swahili. Dashboard and remaining pages are still English only. After editing a `.po` file run `python tools/compile_messages.py` to rebuild the `.mo` files without GNU gettext.

## Project structure

```
config/                 Settings, URLs, Celery
apps/
  accounts/             Custom user, registration, profile, auth
  core/                 Settings, audit log, private storage, validators, shared template tags
  locations/            Districts, sectors, cells, villages, places (NISR seed data)
  providers/            Provider profiles, verification, credentials, drivers
  vehicles/             Vehicle listings, images, documents, availability, categories
  rentals/              Rental pricing, booking, approval, cancellation
  shared_transport/     Routes, trips, seats, holds, bookings, tickets, manifests
  route_requests/       Passenger route requests and provider interest (demand board)
  payments/             Payments, gateways, refunds, commissions, settlements
  subscriptions/        Subscription plans and provider subscriptions
  messaging/            Customer <-> provider conversations
  notifications/        In-app notifications and preferences
  reviews/              Reviews and rating aggregates
  dashboard/            Customer, provider and admin dashboards
  organizations/        Organisation records for larger providers
templates/              Django templates (public pages + dashboards)
static/                 CSS and JavaScript
docs/                   Project documentation
```

## Testing

The suite covers registration, rental pricing and booking rules, seat holds and payment confirmation, gateway callback signature checks and idempotency, refunds, commissions and settlements, and renders every public, customer, provider and admin page.

```bash
python manage.py test
```

## License

Source location data comes from the NISR administrative dataset (see `apps/locations/data/`).
