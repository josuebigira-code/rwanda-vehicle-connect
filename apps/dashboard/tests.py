from django.test import TestCase
from django.urls import reverse

from apps.core.testing import make_admin, make_customer, make_provider


class DashboardAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.customer = make_customer()
        cls.provider = make_provider()
        cls.admin = make_admin()

    def test_anonymous_user_is_sent_to_login(self):
        self.client.logout()
        response = self.client.get(reverse("dashboard:admin_home"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_customer_cannot_open_admin_dashboard(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("dashboard:admin_home"))
        self.assertEqual(response.status_code, 403)

    def test_customer_is_redirected_away_from_provider_dashboard(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("dashboard:provider_home"))
        self.assertEqual(response.status_code, 302)

    def test_provider_cannot_open_admin_dashboard(self):
        self.client.force_login(self.provider.user)
        response = self.client.get(reverse("dashboard:admin_home"))
        self.assertEqual(response.status_code, 403)

    def test_admin_can_open_admin_dashboard(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard:admin_home"))
        self.assertEqual(response.status_code, 200)
