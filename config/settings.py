"""
Django settings for Rwanda Vehicle Connect.

Environment-driven configuration. See `.env.example` for every variable.
Local development defaults to SQLite; production uses PostgreSQL through
`DATABASE_URL` (dj-database-url).
"""
from pathlib import Path
import os

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


# --------------------------------------------------------------------------- #
# Core
# --------------------------------------------------------------------------- #
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
DEBUG = env_bool("DJANGO_DEBUG", False)
if not DEBUG and not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY must be set when DEBUG is False.")
if not SECRET_KEY:
    SECRET_KEY = "dev-only-insecure-secret-key-change-me"
# Separate from DEBUG: allows the clearly-labelled sandbox/test payment gateway
# to run in a deployed demo environment. Never enable for real money flows.
DEMO_MODE = env_bool("DEMO_MODE", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,.localhost")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "")
# Public base URL used in e-mails and payment callbacks.
SITE_BASE_URL = os.getenv("SITE_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
# Shared secret for the scheduled-task trigger endpoint (/internal/tasks/run/).
# Leave empty to disable the endpoint.
CRON_SECRET = os.getenv("CRON_SECRET", "")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # Third-party
    "rest_framework",
    "rest_framework.authtoken",
    "drf_spectacular",
    "django_otp",
    "django_otp.plugins.otp_totp",
    # Platform apps
    "apps.core",
    "apps.accounts",
    "apps.locations",
    "apps.providers",
    "apps.vehicles",
    "apps.rentals",
    "apps.shared_transport",
    "apps.route_requests",
    "apps.payments",
    "apps.subscriptions",
    "apps.messaging",
    "apps.notifications",
    "apps.reviews",
    "apps.organizations",
    "apps.dashboard",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.site_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    f"sqlite:///{(BASE_DIR / 'db.sqlite3').as_posix()}",
)
DATABASES = {
    "default": dj_database_url.parse(
        DATABASE_URL,
        conn_max_age=env_int("DB_CONN_MAX_AGE", 60),
        conn_health_checks=True,
    )
}

# --------------------------------------------------------------------------- #
# Authentication
# --------------------------------------------------------------------------- #
AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "core:home"

# --------------------------------------------------------------------------- #
# Internationalisation
# --------------------------------------------------------------------------- #
LANGUAGE_CODE = "en"
LANGUAGES = [
    ("en", "English"),
    ("rw", "Kinyarwanda"),
    ("fr", "French"),
    ("sw", "Swahili"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Africa/Kigali"
USE_I18N = True
USE_TZ = True

# --------------------------------------------------------------------------- #
# Static files and media
# --------------------------------------------------------------------------- #
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.getenv("DJANGO_MEDIA_ROOT", BASE_DIR / "media"))
# Identity and vehicle documents are stored outside MEDIA_ROOT and served only
# through permission-checked views.
PRIVATE_MEDIA_ROOT = Path(os.getenv("DJANGO_PRIVATE_MEDIA_ROOT", BASE_DIR / "private_media"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024

# Durable external media storage (S3-compatible: AWS S3, Backblaze B2,
# Cloudflare R2, MinIO, DigitalOcean Spaces). Set STORAGE_BACKEND=s3 or
# provide a bucket name.
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local").strip().lower()
USE_S3_STORAGE = STORAGE_BACKEND == "s3" or bool(os.getenv("AWS_STORAGE_BUCKET_NAME", "").strip())

if USE_S3_STORAGE:
    AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "")
    AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "")
    AWS_STORAGE_BUCKET_NAME = os.getenv("AWS_STORAGE_BUCKET_NAME", "")
    # Cloudflare R2 uses region "auto" and an endpoint such as
    # https://<account_id>.r2.cloudflarestorage.com. Leave endpoint empty for AWS S3.
    AWS_S3_REGION_NAME = os.getenv("AWS_S3_REGION_NAME", "auto")
    AWS_S3_ENDPOINT_URL = os.getenv("AWS_S3_ENDPOINT_URL", "") or None
    AWS_S3_CUSTOM_DOMAIN = os.getenv("AWS_S3_CUSTOM_DOMAIN", "").strip() or None
    AWS_S3_SIGNATURE_VERSION = "s3v4"
    # Public media uses a public bucket or CDN. Private documents always use
    # a private bucket/prefix and signed access, handled in apps.core.storage.
    AWS_DEFAULT_ACL = os.getenv("AWS_DEFAULT_ACL", "") or None
    AWS_QUERYSTRING_AUTH = env_bool("AWS_QUERYSTRING_AUTH", not bool(AWS_S3_CUSTOM_DOMAIN))
    AWS_QUERYSTRING_EXPIRE = env_int("AWS_QUERYSTRING_EXPIRE", 3600)
    AWS_S3_FILE_OVERWRITE = False
    AWS_LOCATION = os.getenv("AWS_LOCATION", "media")
    AWS_PRIVATE_STORAGE_BUCKET_NAME = os.getenv("AWS_PRIVATE_STORAGE_BUCKET_NAME", "")
    AWS_PRIVATE_STORAGE_PREFIX = os.getenv("AWS_PRIVATE_STORAGE_PREFIX", "private")
    if AWS_S3_CUSTOM_DOMAIN:
        MEDIA_URL = f"https://{AWS_S3_CUSTOM_DOMAIN}/"

_staticfiles_backend = (
    "whitenoise.storage.CompressedManifestStaticFilesStorage"
    if not DEBUG
    else "django.contrib.staticfiles.storage.StaticFilesStorage"
)
if USE_S3_STORAGE:
    STORAGES = {
        "default": {"BACKEND": "storages.backends.s3.S3Storage"},
        "staticfiles": {"BACKEND": _staticfiles_backend},
    }
elif not DEBUG:
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": _staticfiles_backend},
    }

# --------------------------------------------------------------------------- #
# Security (production)
# --------------------------------------------------------------------------- #
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("DJANGO_CSRF_COOKIE_SECURE", not DEBUG)
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", False)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = env_int("DJANGO_SECURE_HSTS_SECONDS", 0 if DEBUG else 31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_HSTS_PRELOAD = not DEBUG

# --------------------------------------------------------------------------- #
# Email
# --------------------------------------------------------------------------- #
EMAIL_BACKEND = os.getenv(
    "DJANGO_EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "localhost")
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
# Stop waiting for the mail server after this many seconds.
EMAIL_TIMEOUT = env_int("EMAIL_TIMEOUT", 10)
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "Rwanda Vehicle Connect <no-reply@rwandavehicleconnect.rw>")
SERVER_EMAIL = os.getenv("SERVER_EMAIL", DEFAULT_FROM_EMAIL)

# --------------------------------------------------------------------------- #
# SMS notifications (console | africastalking | twilio)
# --------------------------------------------------------------------------- #
SMS_PROVIDER = os.getenv("SMS_PROVIDER", "console").strip().lower()
SMS_SENDER_ID = os.getenv("SMS_SENDER_ID", "RwandaVC")
SMS_TIMEOUT = env_int("SMS_TIMEOUT", 10)
AFRICASTALKING_USERNAME = os.getenv("AFRICASTALKING_USERNAME", "")
AFRICASTALKING_API_KEY = os.getenv("AFRICASTALKING_API_KEY", "")
AFRICASTALKING_BASE_URL = os.getenv("AFRICASTALKING_BASE_URL", "https://api.africastalking.com")
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM_NUMBER = os.getenv("TWILIO_FROM_NUMBER", "")

# --------------------------------------------------------------------------- #
# Cache
# --------------------------------------------------------------------------- #
REDIS_URL = os.getenv("REDIS_URL", "")
if REDIS_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "rwanda-vehicle-connect",
        }
    }

# --------------------------------------------------------------------------- #
# Celery
# --------------------------------------------------------------------------- #
CELERY_BROKER_URL = REDIS_URL or "redis://127.0.0.1:6379/0"
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", REDIS_URL or "redis://127.0.0.1:6379/1")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
# Without a running Redis broker, run tasks inline so cleanup and e-mails still work.
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", not bool(REDIS_URL))
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_TIME_LIMIT = env_int("CELERY_TASK_TIME_LIMIT", 300)
CELERY_TASK_SOFT_TIME_LIMIT = env_int("CELERY_TASK_SOFT_TIME_LIMIT", 240)

# --------------------------------------------------------------------------- #
# Django REST Framework
# --------------------------------------------------------------------------- #
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "apps.accounts.authentication.ExpiringTokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticatedOrReadOnly",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 12,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": os.getenv("DRF_ANON_THROTTLE_RATE", "120/min"),
        "user": os.getenv("DRF_USER_THROTTLE_RATE", "600/min"),
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Rwanda Vehicle Connect API",
    "DESCRIPTION": (
        "Public and authenticated JSON endpoints for vehicle rentals, shared "
        "passenger transport, notifications and payments. Current version: v1 "
        "(mounted at /api/v1/ with /api/ kept as an alias)."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
}

# --------------------------------------------------------------------------- #
# API tokens
# --------------------------------------------------------------------------- #
# DRF auth tokens expire after this many days/hours. The scheduled task
# `expire_api_tokens` removes stale rows; ExpiringTokenAuthentication rejects
# them on use.
API_TOKEN_EXPIRY_DAYS = env_int("API_TOKEN_EXPIRY_DAYS", 30)

# Two-factor authentication (TOTP) issuer name shown in authenticator apps.
OTP_TOTP_ISSUER = os.getenv("OTP_TOTP_ISSUER", "Rwanda Vehicle Connect")
API_TOKEN_EXPIRY_HOURS = env_int("API_TOKEN_EXPIRY_HOURS", API_TOKEN_EXPIRY_DAYS * 24)

# --------------------------------------------------------------------------- #
# Error tracking (Sentry) - optional. Set SENTRY_DSN to enable.
# --------------------------------------------------------------------------- #
SENTRY_DSN = os.getenv("SENTRY_DSN", "").strip()
SENTRY_ENVIRONMENT = os.getenv("SENTRY_ENVIRONMENT", "production" if not DEBUG else "development")
SENTRY_TRACES_SAMPLE_RATE = float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.0" if DEBUG else "0.1"))
if SENTRY_DSN:
    try:
        import sentry_sdk
        from sentry_sdk.integrations.django import DjangoIntegration
        from sentry_sdk.integrations.logging import LoggingIntegration

        sentry_sdk.init(
            dsn=SENTRY_DSN,
            environment=SENTRY_ENVIRONMENT,
            traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE,
            integrations=[DjangoIntegration(), LoggingIntegration(event_level=None)],
            send_default_pii=False,
        )
    except Exception:  # pragma: no cover - keep app running if SDK is missing
        pass

# --------------------------------------------------------------------------- #
# Payments (gateways are NOT connected unless credentials are configured)
# --------------------------------------------------------------------------- #
PAYMENTS = {
    # "sandbox" = local HMAC-signed test gateway (development only).
    # "mtn_momo" / "airtel_money" require the credentials below.
    "GATEWAY": os.getenv("PAYMENT_GATEWAY", "sandbox"),
    "CALLBACK_BASE_URL": os.getenv("PAYMENT_CALLBACK_BASE_URL", "http://127.0.0.1:8000"),
    "SANDBOX_SECRET": os.getenv("SANDBOX_GATEWAY_SECRET", ""),
    "MTN_MOMO": {
        "BASE_URL": os.getenv("MTN_MOMO_BASE_URL", "https://sandbox.momodeveloper.mtn.com"),
        "SUBSCRIPTION_KEY": os.getenv("MTN_MOMO_SUBSCRIPTION_KEY", ""),
        "API_USER": os.getenv("MTN_MOMO_API_USER", ""),
        "API_KEY": os.getenv("MTN_MOMO_API_KEY", ""),
        "TARGET_ENVIRONMENT": os.getenv("MTN_MOMO_TARGET_ENV", "sandbox"),
        "CURRENCY": "EUR",  # MTN MoMo sandbox uses EUR; set to RWF in production config.
    },
    "AIRTEL": {
        "BASE_URL": os.getenv("AIRTEL_MONEY_BASE_URL", "https://openapi.airtel.africa"),
        "CLIENT_ID": os.getenv("AIRTEL_MONEY_CLIENT_ID", ""),
        "CLIENT_SECRET": os.getenv("AIRTEL_MONEY_CLIENT_SECRET", ""),
        "COUNTRY": "RW",
        "CURRENCY": "RWF",
    },
}

# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "{levelname} {asctime} {name} {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simple"},
    },
    "root": {"handlers": ["console"], "level": os.getenv("DJANGO_LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
        "apps": {"handlers": ["console"], "level": os.getenv("APP_LOG_LEVEL", "INFO"), "propagate": False},
    },
}
