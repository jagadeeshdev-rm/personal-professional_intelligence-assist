"""Django settings. All config from environment via python-decouple."""

from pathlib import Path

from celery.schedules import crontab
from decouple import Csv, config

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config("DJANGO_SECRET_KEY")
DEBUG = config("DJANGO_DEBUG", default=False, cast=bool)
ALLOWED_HOSTS = config("DJANGO_ALLOWED_HOSTS", default="localhost,127.0.0.1", cast=Csv())

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "corsheaders",
    # Domain apps (modular monolith)
    "apps.identity",
    "apps.workspaces",
    "apps.personal",
    "apps.organizations",
    "apps.access_control",
    "apps.projects",
    "apps.professional_tasks",
    "apps.scheduling",
    "apps.integrations",
    "apps.intelligence",
    "apps.reporting",
    "apps.notifications",
    "apps.audit",
    "apps.assistant",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": config("DB_NAME", default="upi_platform"),
        "USER": config("DB_USER", default="upi_app"),
        "PASSWORD": config("DB_PASSWORD", default=""),
        "HOST": config("DB_HOST", default="127.0.0.1"),
        "PORT": config("DB_PORT", default="3306"),
        "OPTIONS": {"charset": "utf8mb4", "init_command": "SET sql_mode='STRICT_TRANS_TABLES'"},
        "TEST": {"CHARSET": "utf8mb4", "COLLATION": "utf8mb4_unicode_ci"},
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"  # store UTC; render per-user timezone
USE_I18N = True
USE_TZ = True

AUTH_USER_MODEL = "identity.User"

EMAIL_BACKEND = config("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = config("DEFAULT_FROM_EMAIL", default="no-reply@upi.local")
FRONTEND_URL = config("FRONTEND_URL", default="http://localhost:5173")
# Dev convenience only: set REQUIRE_EMAIL_VERIFICATION=False in .env to allow login before verifying.
REQUIRE_EMAIL_VERIFICATION = config("REQUIRE_EMAIL_VERIFICATION", default=True, cast=bool)
EMAIL_VERIFICATION_TTL_HOURS = config("EMAIL_VERIFICATION_TTL_HOURS", default=48, cast=int)
INVITE_TTL_HOURS = config("INVITE_TTL_HOURS", default=168, cast=int)

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],  # deny by default
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Falcon Intelligence API",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

CORS_ALLOWED_ORIGINS = config("CORS_ALLOWED_ORIGINS", default="http://localhost:5173", cast=Csv())
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS = config("CSRF_TRUSTED_ORIGINS", default="http://localhost:5173", cast=Csv())

# Provider token encryption (Fernet) — used from Phase 3.
FERNET_KEY = config("FERNET_KEY", default="")

# ---- Celery (Memurai/Redis on Windows; run worker with --pool=solo) ----
CELERY_BROKER_URL = config("CELERY_BROKER_URL", default="redis://127.0.0.1:6379/0")
CELERY_RESULT_BACKEND = config("CELERY_RESULT_BACKEND", default="redis://127.0.0.1:6379/1")
CELERY_TASK_ALWAYS_EAGER = config("CELERY_TASK_ALWAYS_EAGER", default=False, cast=bool)
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_TIME_LIMIT = 600
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TIMEZONE = "UTC"
CELERY_BEAT_SCHEDULE = {
    # Polling is the source of truth; webhooks only speed it up.
    "integrations-reconcile": {"task": "integrations.reconcile", "schedule": 15 * 60},
    "integrations-refresh-tokens": {"task": "integrations.refresh_tokens", "schedule": 10 * 60},
    "notifications-fire-reminders": {"task": "notifications.fire_reminders", "schedule": 60},
    "notifications-daily-summaries": {"task": "notifications.daily_summaries", "schedule": 300},
    "personal-refresh-schedules": {"task": "personal.refresh_schedules", "schedule": 900},
    "reporting-weekly-summaries": {"task": "reporting.weekly_summaries", "schedule": crontab(day_of_week=1, hour=7, minute=0)},
    "intelligence-process-pending": {"task": "intelligence.process_pending", "schedule": 300},
    "integrations-renew-watches": {"task": "integrations.renew_watches", "schedule": 60 * 60},
    "hello-world": {"task": "integrations.hello_world", "schedule": 60.0},
}

# ---- Provider integrations (Phase 3) ----
GOOGLE_CLIENT_ID = config("GOOGLE_CLIENT_ID", default="")
GOOGLE_CLIENT_SECRET = config("GOOGLE_CLIENT_SECRET", default="")
GOOGLE_REDIRECT_URI = config(
    "GOOGLE_REDIRECT_URI", default=f"{FRONTEND_URL}/api/v1/integrations/google/callback/"
)
MS_CLIENT_ID = config("MS_CLIENT_ID", default="")
MS_CLIENT_SECRET = config("MS_CLIENT_SECRET", default="")
MS_TENANT = config("MS_TENANT", default="common")
MS_REDIRECT_URI = config(
    "MS_REDIRECT_URI", default=f"{FRONTEND_URL}/api/v1/integrations/microsoft/callback/"
)
OAUTH_STATE_MAX_AGE = 600  # seconds
AUTOSYNC_MIN_SECONDS = config("AUTOSYNC_MIN_SECONDS", default=120, cast=int)  # min gap between auto-syncs
AUTOSYNC_THREADED = config("AUTOSYNC_THREADED", default=True, cast=bool)  # False in tests: run inline
SYNC_INITIAL_DAYS = config("SYNC_INITIAL_DAYS", default=30, cast=int)

# Webhooks (off until polling is proven in your environment; needs public HTTPS)
WEBHOOKS_ENABLED = config("WEBHOOKS_ENABLED", default=False, cast=bool)
WEBHOOK_BASE_URL = config("WEBHOOK_BASE_URL", default="")
WEBHOOK_SHARED_SECRET = config("WEBHOOK_SHARED_SECRET", default="")
GMAIL_PUBSUB_TOPIC = config("GMAIL_PUBSUB_TOPIC", default="")


# --- AI (Phase 4) ---
GEMINI_API_KEY = config("GEMINI_API_KEY", default="")
GEMINI_MODEL = config("GEMINI_MODEL", default="gemini-2.5-flash")
GEMINI_EMBED_MODEL = config("GEMINI_EMBED_MODEL", default="gemini-embedding-001")
AI_ENABLED = config("AI_ENABLED", default=bool(GEMINI_API_KEY), cast=bool)
AI_PROVIDER_CLASS = config("AI_PROVIDER_CLASS", default="apps.intelligence.providers.gemini.GeminiProvider")
AI_EMBED_DIM = config("AI_EMBED_DIM", default=768, cast=int)
AI_MIN_CONFIDENCE = config("AI_MIN_CONFIDENCE", default=0.5, cast=float)
AI_AUTO_CONFIDENCE = config("AI_AUTO_CONFIDENCE", default=0.8, cast=float)
# Qdrant: local on-disk mode is single-process (only the Celery worker opens it). Set QDRANT_URL for a server.
QDRANT_PATH = config("QDRANT_PATH", default=str(BASE_DIR / "qdrant_data"))
QDRANT_URL = config("QDRANT_URL", default="")
