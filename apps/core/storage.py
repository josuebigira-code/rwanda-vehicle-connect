"""Private storage for sensitive documents (identity, licences, vehicle papers).

Files are written under PRIVATE_MEDIA_ROOT, outside the public MEDIA_ROOT, and
are only served by permission-checked views.
"""
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateDocumentStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(location=str(settings.PRIVATE_MEDIA_ROOT), base_url=None)


def private_document_storage():
    return PrivateDocumentStorage()
