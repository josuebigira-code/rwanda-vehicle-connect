# Storage migration

1. Create an S3-compatible bucket (AWS S3, Backblaze B2, Cloudflare R2, MinIO, Spaces).
2. Set `STORAGE_BACKEND=s3` and the `AWS_*` variables in the environment.
   For Backblaze B2 use a private bucket (`rwanda-vehicle-connect`), endpoint
   `https://s3.us-east-005.backblazeb2.com`, region `us-east-005`, and a
   bucket-limited application key (the master key does not work with the S3 API).
3. For private documents, keep the bucket private and set
   `AWS_PRIVATE_STORAGE_PREFIX=private` (or a separate bucket).
4. Copy existing files from `MEDIA_ROOT` and `PRIVATE_MEDIA_ROOT` to the
   bucket, preserving relative paths.
5. Deploy and run `python manage.py storage_check`.
6. Verify a vehicle image and a provider document load through their
   permission-checked URLs.
