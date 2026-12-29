"""SmartPark Enterprise - settings (prototype, SQLite)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env_file():
    env = BASE_DIR / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env_file()

DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
if not DEBUG and SECRET_KEY.startswith("dev-only"):
    raise RuntimeError("Set DJANGO_SECRET_KEY when DJANGO_DEBUG=0")
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.core",
    "apps.accounts",
    "apps.parking",
    "apps.customers",
    "apps.pricing",
    "apps.parksessions",
    "apps.payments",
    "apps.reservations",
    "apps.reports",
    "apps.currency",
    "apps.portal",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.currency.middleware.ExchangeRateCacheMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.template.context_processors.i18n",
        "django.contrib.messages.context_processors.messages",
        "apps.core.context_processors.app_context",
    ]},
}]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ar"
LANGUAGES = [("ar", "العربية"), ("en", "English")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = os.environ.get("SMARTPARK_TIME_ZONE", "Asia/Damascus")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

from django.contrib.messages import constants as _m  # noqa: E402
MESSAGE_TAGS = {_m.ERROR: "danger"}

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 10          # signed-in sessions last at most 10 hours
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# --- HTTPS behind a reverse proxy (UI 5.1) ---------------------------------------------
# Opt-in via env: nothing here assumes the hosting setup. DJANGO_SECURE_SSL_REDIRECT=1
# enables the redirect AND trusts the proxy's X-Forwarded-Proto (both together, otherwise
# the app — which sees plain http behind the proxy — redirects forever). With SSL offloaded
# to nginx, prefer enforcing the scheme there and leave this 0.
if os.environ.get("DJANGO_SECURE_SSL_REDIRECT", "0") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "0"))
if _HSTS_SECONDS:                          # enable only when every (sub)domain serves HTTPS
    SECURE_HSTS_SECONDS = _HSTS_SECONDS
    SECURE_HSTS_INCLUDE_SUBDOMAINS = os.environ.get("DJANGO_HSTS_SUBDOMAINS", "0") == "1"
    SECURE_HSTS_PRELOAD = os.environ.get("DJANGO_HSTS_PRELOAD", "0") == "1"

# Origins (https://host) allowed to send the session cookie in cross-origin POSTs (UI 5.1).
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

# --- Shared cache (UI 5.3) -------------------------------------------------------------
# Development default: file-based cache — stdlib only, shared across processes on the same
# host, no extra service. Production recommendation: a real Redis server via DJANGO_REDIS_URL
# (django-redis; atomic counters make rate limits strict). Connectivity is verified by a
# system check (manage.py check) before the deployment can be adopted.
_REDIS_URL = os.environ.get("DJANGO_REDIS_URL", "")
if _REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": _REDIS_URL,
            "KEY_PREFIX": "smartpark",
            "TIMEOUT": 600,
            "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": os.environ.get("DJANGO_CACHE_BACKEND", "django.core.cache.backends.filebased.FileBasedCache"),
            "LOCATION": os.environ.get("DJANGO_CACHE_LOCATION", str(BASE_DIR / ".cache")),
            "TIMEOUT": 600,
        }
    }

# --- Logging & error alerting (UI 5.2, multi-worker note in UI 5.3) --------------------
# Stdlib logging only. Application log calls pass explicit scalar fields (ip, username) —
# never form data, so no password or secret can reach the log file or the admin emails.
# With several Gunicorn workers writing to one RotatingFileHandler, rotation can interleave;
# the file handler is therefore opt-out: DJANGO_LOG_FILE=0 logs to stdout/stderr only and
# leaves collection to systemd/journald or the container runtime (the recommended setup).
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_LEVEL = os.environ.get("DJANGO_LOG_LEVEL", "INFO")


def _parse_admins(raw):
    """'Ops <ops@x.com>, Dev <dev@x.com>' -> [('Ops', 'ops@x.com'), ...]; malformed entries are dropped."""
    out = []
    for entry in raw.split(","):
        entry = entry.strip()
        if entry.endswith(">") and "<" in entry:
            name, _, email = entry.rpartition("<")
            out.append((name.strip(), email[:-1].strip()))
    return out


ADMINS = _parse_admins(os.environ.get("DJANGO_ADMINS", ""))
SERVER_EMAIL = os.environ.get("DJANGO_SERVER_EMAIL", "smartpark@localhost")
EMAIL_BACKEND = os.environ.get("DJANGO_EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.environ.get("DJANGO_EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("DJANGO_EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.environ.get("DJANGO_EMAIL_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("DJANGO_EMAIL_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("DJANGO_EMAIL_TLS", "0") == "1"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "{asctime} {levelname} {name} {message}", "style": "{"},
    },
    "filters": {
        "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
        "file": {"class": "logging.handlers.RotatingFileHandler",
                 "filename": str(LOG_DIR / "smartpark.log"), "maxBytes": 5 * 1024 * 1024,
                 "backupCount": 5, "formatter": "standard", "encoding": "utf-8"},
        "mail_admins": {"class": "django.utils.log.AdminEmailHandler",
                        "filters": ["require_debug_false"], "level": "ERROR"},
    },
    "root": {"handlers": ["console"] if os.environ.get("DJANGO_LOG_FILE", "1") == "0" else ["console", "file"],
             "level": LOG_LEVEL},
    "loggers": {
        # Replace Django's default "django" logger: it attaches its own mail_admins handler, which would
        # double-send every django.request error email (the record propagates up to it). One route only.
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "django.request": {"handlers": ["mail_admins"], "level": "ERROR", "propagate": True},
    },
}
