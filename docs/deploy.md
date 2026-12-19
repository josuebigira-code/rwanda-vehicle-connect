# Deploy runbook

## Build

Render builds with `pip install -r requirements.txt`, compiles messages, collects
static files, runs migrations, seeds platform data, and creates the admin user.
The health check is `/healthz/`.

## Required environment

- `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=False`
- `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`
- `DATABASE_URL` (Render PostgreSQL)
- `CRON_SECRET` (long random string) for scheduled tasks
- `SITE_BASE_URL`, `PAYMENT_CALLBACK_BASE_URL`

## Scheduled tasks

Free plan: set `CRON_SECRET` and GitHub secrets `CRON_SECRET` and
`PRODUCTION_URL`. The workflow `.github/workflows/scheduled-tasks.yml` calls
`POST /internal/tasks/run/` every 5 minutes.

Paid plan: run `celery -A config worker` and `celery -A config beat`, or a
Render cron job running `python manage.py run_scheduled_tasks`.

## After a deploy

1. Open `/healthz/` and confirm `{"status": "ok"}`.
2. Open `/api/docs/` and `/api/redoc/`.
3. Check the Render build log for migration or seed errors.
4. Run `python manage.py storage_check` if storage variables changed.
