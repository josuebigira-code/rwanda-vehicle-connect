"""Check that public and private file storage accept writes and reads."""
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from apps.core.storage import private_document_storage


class Command(BaseCommand):
    help = "Write, read and delete a small test file in public and private storage."

    def _check(self, label, storage):
        name = f"storage-check/{uuid.uuid4().hex}.txt"
        payload = b"rwanda-vehicle-connect storage check"
        saved = storage.save(name, ContentFile(payload))
        try:
            with storage.open(saved, "rb") as handle:
                data = handle.read()
            if data != payload:
                raise CommandError(f"{label} storage returned different content than it stored.")
            self.stdout.write(f"{label}: OK ({saved})")
        finally:
            try:
                storage.delete(saved)
            except Exception:  # pragma: no cover - best effort cleanup
                pass

    def handle(self, *args, **options):
        mode = "s3" if getattr(settings, "USE_S3_STORAGE", False) else "local"
        self.stdout.write(f"Storage mode: {mode}")
        try:
            self._check("Public media", default_storage)
            self._check("Private documents", private_document_storage())
        except CommandError:
            raise
        except Exception as exc:
            raise CommandError(f"Storage check failed: {exc}") from exc
        self.stdout.write(self.style.SUCCESS("Storage check passed."))
