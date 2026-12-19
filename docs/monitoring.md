# Monitoring and security

## Rate limits

Public forms (registration, login, contact, messaging, route requests,
payments) are limited per client IP by `apps.core.decorators.rate_limit`.
Tune limits in the view decorators or replace the cache backend with Redis.

## Error tracking

Set `SENTRY_DSN` to enable Sentry. `SENTRY_ENVIRONMENT` and
`SENTRY_TRACES_SAMPLE_RATE` are optional.

## Logging

Logs go to the console by default. `DJANGO_LOG_LEVEL` and `APP_LOG_LEVEL`
control verbosity. Database and request errors are logged by Django.

## API tokens

Tokens expire after `API_TOKEN_EXPIRY_DAYS` days (default 30). The
`expire_api_tokens` scheduled task removes stale rows.

## Database backups

See `docs/backups.md`. Turn on automated backups on Render for production.
