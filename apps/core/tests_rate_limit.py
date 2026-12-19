from django.test import TestCase, override_settings
from django.urls import path

from apps.core.decorators import rate_limit
from django.http import HttpResponse


def _make_view(limit=2, window=60):
    @rate_limit("test_scope", limit=limit, window_seconds=window)
    def view(request):
        return HttpResponse("ok")

    return view


class RateLimitDecoratorTests(TestCase):
    def test_allows_requests_under_limit(self):
        view = _make_view(limit=2, window=60)
        request = self.client.request().wsgi_request if False else None
        from django.test import RequestFactory

        rf = RequestFactory()
        req = rf.get("/")
        req.META["REMOTE_ADDR"] = "10.0.0.1"
        self.assertEqual(view(req).status_code, 200)
        self.assertEqual(view(req).status_code, 200)

    def test_blocks_requests_over_limit(self):
        view = _make_view(limit=2, window=60)
        from django.test import RequestFactory

        rf = RequestFactory()
        req = rf.get("/")
        req.META["REMOTE_ADDR"] = "10.0.0.2"
        self.assertEqual(view(req).status_code, 200)
        self.assertEqual(view(req).status_code, 200)
        response = view(req)
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)

    def test_different_ips_are_independent(self):
        view = _make_view(limit=1, window=60)
        from django.test import RequestFactory

        rf = RequestFactory()
        req_a = rf.get("/")
        req_a.META["REMOTE_ADDR"] = "10.0.0.3"
        req_b = rf.get("/")
        req_b.META["REMOTE_ADDR"] = "10.0.0.4"
        self.assertEqual(view(req_a).status_code, 200)
        self.assertEqual(view(req_b).status_code, 200)