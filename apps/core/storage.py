"""Storage backends for sensitive documents and public media.

Private documents (identity, licences, vehicle papers) are never written under
the public MEDIA_ROOT. They are served only by permission-checked views.

When durable S3-compatible storage is enabled (STORAGE_BACKEND=s3 or
AWS_STORAGE_BUCKET_NAME is set), private documents go to a private bucket
(or the ``private/`` prefix of the media bucket) with signed URLs disabled for
public access. Locally they stay on disk under PRIVATE_MEDIA_ROOT.
"""
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateDocumentStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(location=str(settings.PRIVATE_MEDIA_ROOT), base_url=None)


def _private_s3_storage():
    """Private S3-compatible storage (AWS S3, Cloudflare R2, MinIO, Spaces)."""
    from storages.backends.s3 import S3Storage

    bucket = getattr(settings, "AWS_PRIVATE_STORAGE_BUCKET_NAME", "") or settings.AWS_STORAGE_BUCKET_NAME
    location = getattr(settings, "AWS_PRIVATE_STORAGE_PREFIX", "private")
    # Do not send an ACL header: Cloudflare R2 and many buckets with ACLs
    # disabled reject it. The bucket stays private; access uses signed URLs.
    return S3Storage(
        bucket_name=bucket,
        location=location,
        default_acl=None,
        querystring_auth=True,
        custom_domain=None,
        file_overwrite=False,
    )


def private_document_storage():
    if getattr(settings, "USE_S3_STORAGE", False):
        return _private_s3_storage()
    return PrivateDocumentStorage()
