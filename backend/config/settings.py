"""
Django settings for Breathe ESG Ingestor.

Environment variables (set via .env locally, Render dashboard in production):
  DJANGO_SECRET_KEY   — any long random text (without it, a new key is made at every start)
  DATABASE_URL        — Render PostgreSQL URL  (falls back to SQLite for dev/test)
  DEBUG               — 'True' locally, 'False' in production
  ALLOWED_HOSTS       — comma-separated list (default: * for prototype)
  CORS_ALLOWED_ORIGINS — comma-separated addresses of the frontend
  ANALYST_PASSWORD    — password of the account that may change the sample data
"""

import os
from datetime import timedelta
from pathlib import Path

import dj_database_url
from decouple import Csv, config
from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent

# ------------------------------------------------------------------
# Security
# ------------------------------------------------------------------
SECRET_KEY = config(
    "DJANGO_SECRET_KEY",
    default=get_random_secret_key(),
)
DEBUG = config("DEBUG", default=False, cast=bool)

# Allow all hosts — prototype deployment on Render / Vercel
# Override via ALLOWED_HOSTS env var (comma-separated) if needed
ALLOWED_HOSTS = config("ALLOWED_HOSTS", default="*", cast=Csv())

# Always include the Render-assigned domain regardless of env var
RENDER_HOSTNAME = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if RENDER_HOSTNAME and RENDER_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_HOSTNAME)

# ------------------------------------------------------------------
# Applications
# ------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    "knox",
    "corsheaders",
    # ESG apps
    "ingestor",
]

# ------------------------------------------------------------------
# Middleware — WhiteNoise must come directly after SecurityMiddleware
# ------------------------------------------------------------------
MIDDLEWARE = [
    "ingestor.middleware.RequestLogMiddleware",  # first, so that it times everything below
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",   # ← serves static files in prod
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
]

# ------------------------------------------------------------------
# CORS — only the frontend may call the API from a browser
# ------------------------------------------------------------------
CORS_ALLOWED_ORIGINS = config(
    "CORS_ALLOWED_ORIGINS",
    default="https://breathe-esg-ingestor.vercel.app,http://localhost:5173",
    cast=Csv(),
)

# ------------------------------------------------------------------
# Django REST Framework
# ------------------------------------------------------------------
# In production (DEBUG=False) use JSON only — avoids TemplateDoesNotExist for
# rest_framework/api.html and is safer for public-facing APIs.
_drf_renderers = ["rest_framework.renderers.JSONRenderer"]
if DEBUG:
    _drf_renderers.append("rest_framework.renderers.BrowsableAPIRenderer")

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": _drf_renderers,
    "DEFAULT_AUTHENTICATION_CLASSES": ["knox.auth.TokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["ingestor.access.ClientMember"],
    "DEFAULT_THROTTLE_RATES": {"login": "10/min", "demo-login": "60/min"},
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
}

# Login tokens. knox stores only a hash of each token.
REST_KNOX = {"TOKEN_TTL": timedelta(hours=10)}

# ------------------------------------------------------------------
# Templates (required for DRF browsable API and Django error pages)
# ------------------------------------------------------------------
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    },
]

# ------------------------------------------------------------------
# URL routing & WSGI
# ------------------------------------------------------------------
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# ------------------------------------------------------------------
# Database
# Locally: SQLite  |  Render: PostgreSQL via DATABASE_URL env var
# ------------------------------------------------------------------
_default_db = f"sqlite:///{BASE_DIR / 'db.sqlite3'}"
DATABASE_URL = config("DATABASE_URL", default=_default_db)

DATABASES = {
    "default": dj_database_url.parse(
        DATABASE_URL,
        conn_max_age=600,
        conn_health_checks=True,
    )
}

# ------------------------------------------------------------------
# Static files (WhiteNoise serves from STATIC_ROOT in production)
# ------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# ------------------------------------------------------------------
# Internationalisation
# ------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# ------------------------------------------------------------------
# Default primary key
# ------------------------------------------------------------------
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ------------------------------------------------------------------
# Logging (structured output for Render log drain)
# ------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "render": {
            "format": "{asctime} {levelname} {name} {message}",
            "style": "{",
        }
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "render",
        }
    },
    "root": {
        "handlers": ["console"],
        "level": config("LOG_LEVEL", default="INFO"),
    },
    "loggers": {
        "ingestor": {
            "handlers": ["console"],
            "level": "DEBUG" if DEBUG else "INFO",
            "propagate": False,
        }
    },
}
