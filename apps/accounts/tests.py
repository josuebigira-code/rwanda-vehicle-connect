from decimal import Decimal
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.providers.models import ProviderProfile
from .models import User


class UserModelTests(TestCase):
    def test_create_user_uses_email_as_identifier(self):
        user = User.objects.create_user(email="Ana@Example.com", password="Str0ng-Pass!23", full_name="Ana Uwase", phone="+250788111222")
        self.assertEqual(user.email, "ana@example.com")
        self.assertEqual(user.role, "customer")
        self.assertTrue(user.check_password("Str0ng-Pass!23"))
        self.assertTrue(hasattr(user, "profile"))

    def test_superuser_is_platform_admin(self):
        admin = User.objects.create_superuser(email="admin@example.com", password="Str0ng-Pass!23")
        self.assertTrue(admin.is_platform_admin)
        self.assertTrue(admin.has_capability("customer"))


class RegistrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.locations.models import District

        cls.district = District.objects.create(name="Gasabo", province="kigali", slug="gasabo")

    def test_customer_registration(self):
        response = self.client.post(
            reverse("accounts:register_customer"),
            {
                "full_name": "Keza Aline",
                "email": "keza@example.com",
                "phone": "0788123456",
                "district": self.district.pk,
                "password1": "Str0ng-Pass!23",
                "password2": "Str0ng-Pass!23",
                "accept_terms": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(email="keza@example.com")
        self.assertEqual(user.role, "customer")
        self.assertEqual(user.phone, "+250788123456")
        self.assertEqual(user.profile.district, self.district)

    def test_duplicate_email_rejected(self):
        User.objects.create_user(email="dup@example.com", password="Str0ng-Pass!23", full_name="Dup")
        response = self.client.post(
            reverse("accounts:register_customer"),
            {
                "full_name": "Second",
                "email": "dup@example.com",
                "phone": "0788000000",
                "district": self.district.pk,
                "password1": "Str0ng-Pass!23",
                "password2": "Str0ng-Pass!23",
                "accept_terms": "on",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "An account with this e-mail already exists.")


class ProviderRegistrationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp_media = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_media, ignore_errors=True)
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        from apps.locations.models import District

        cls.district = District.objects.create(name="Kicukiro", province="kigali", slug="kicukiro-test")

    def test_provider_registration_creates_pending_profile_and_credentials(self):
        with override_settings(MEDIA_ROOT=self.tmp_media):
            doc = SimpleUploadedFile("id.pdf", b"%PDF-1.4 test", content_type="application/pdf")
            response = self.client.post(
                reverse("accounts:register_provider"),
                {
                    "full_name": "Jean Provider",
                    "email": "provider@example.com",
                    "phone": "0789000001",
                    "district": self.district.pk,
                    "provider_category": "individual_owner",
                    "business_name": "",
                    "address": "Kimironko",
                    "id_document_type": "national_id",
                    "id_document_number": "1199080012345678",
                    "id_document": doc,
                    "password1": "Str0ng-Pass!23",
                    "password2": "Str0ng-Pass!23",
                    "accept_terms": "on",
                },
            )
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(email="provider@example.com")
        self.assertEqual(user.role, "provider")
        provider = ProviderProfile.objects.get(user=user)
        self.assertEqual(provider.status, ProviderProfile.Status.PENDING)
        self.assertFalse(provider.is_verified)
        self.assertEqual(provider.credentials.count(), 1)
        self.assertIn("provider@example.com", str(ProviderProfile.objects.get(pk=provider.pk).email))
