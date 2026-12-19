# Backup and restore

## Database

Render PostgreSQL includes automated backups on paid plans. On the free plan,
export manually:

```bash
pg_dump "$DATABASE_URL" > backup-$(date +%F).sql
```

Restore:

```bash
psql "$DATABASE_URL" < backup-YYYY-MM-DD.sql
```

## Media files

Local disk is ephemeral. For durable storage set `STORAGE_BACKEND=s3` and the
`AWS_*` variables, then run `python manage.py storage_check`.

To migrate existing local files to S3, copy `MEDIA_ROOT` and
`PRIVATE_MEDIA_ROOT` into the bucket under the configured prefixes, keeping
the relative paths.

## API tokens

Stale tokens are removed by the `expire_api_tokens` scheduled task. Set
`API_TOKEN_EXPIRY_DAYS` (default 30) to change the lifetime.
