# Storage migration

1. Create an S3-compatible bucket (AWS S3, Cloudflare R2, MinIO, Spaces).
2. Set `STORAGE_BACKEND=s3` and the `AWS_*` variables in the environment.
3. For private documents, keep the bucket private and set
   `AWS_PRIVATE_STORAGE_PREFIX=private` (or a separate bucket).
4. Copy existing files from `MEDIA_ROOT` and `PRIVATE_MEDIA_ROOT` to the
   bucket, preserving relative paths.
5. Deploy and run `python manage.py storage_check`.
6. Verify a vehicle image and a provider document load through their
   permission-checked URLs.
