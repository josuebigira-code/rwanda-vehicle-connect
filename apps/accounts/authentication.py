"""Token authentication that honours API_TOKEN_EXPIRY_HOURS."""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework import exceptions
from rest_framework.authentication import TokenAuthentication


class ExpiringTokenAuthentication(TokenAuthentication):
    def authenticate_credentials(self, key):
        model = self.get_model()
        try:
            token = model.objects.select_related("user").get(key=key)
        except model.DoesNotExist:
            raise exceptions.AuthenticationFailed("Invalid token.")

        if not token.user.is_active:
            raise exceptions.AuthenticationFailed("User inactive or deleted.")

        hours = getattr(settings, "API_TOKEN_EXPIRY_HOURS", None)
        if hours is None:
            hours = getattr(settings, "API_TOKEN_EXPIRY_DAYS", 30) * 24
        if token.created < timezone.now() - timedelta(hours=int(hours)):
            token.delete()
            raise exceptions.AuthenticationFailed("Token has expired.")

        return (token.user, token)


# Common spellings.
ExpiringAuthTokenAuthentication = ExpiringTokenAuthentication
TokenExpiryAuthentication = ExpiringTokenAuthentication