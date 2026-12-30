"""Settings for iudb.

Everything that differs between installations comes from environment variables
(see .env.example). The database is selected via DATABASE_URL:

    sqlite:////data/iudb.sqlite3                     (default)
    postgres://USER:PASSWORD@HOST:5432/DATABASE
    mysql://USER:PASSWORD@HOST:3306/DATABASE         (MariaDB or MySQL)
"""

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "ja", "on"}


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DEBUG = env_bool("IUDB_DEBUG", False)

SECRET_KEY = env("IUDB_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG or env_bool("IUDB_TESTING"):
        SECRET_KEY = "unsicherer-entwicklungsschluessel-nicht-produktiv-nutzen"
    else:
        raise ImproperlyConfigured("IUDB_SECRET_KEY muss gesetzt sein (siehe .env.example).")

# "localhost" is always allowed so the Docker health check works.
ALLOWED_HOSTS = sorted(set(env_list("IUDB_ALLOWED_HOSTS", "127.0.0.1")) | {"localhost"})
CSRF_TRUSTED_ORIGINS = env_list("IUDB_CSRF_TRUSTED_ORIGINS")

DATA_DIR = Path(env("IUDB_DATA_DIR", BASE_DIR / "data"))

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "axes",
    "core",
    "accounts",
    "ingest",
    "scans",
    "techtree",
    "universe",
    "logistics",
    "economy",
    "fleet",
    "planning",
    "mcp",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "accounts.acting.ActingMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "axes.middleware.AxesMiddleware",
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
                "core.context_processors.site",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# --- Database ------------------------------------------------------------------------------------

DATABASES = {
    "default": dj_database_url.parse(
        env("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'iudb.sqlite3').as_posix()}"),
        conn_max_age=int(env("IUDB_DB_CONN_MAX_AGE", "60")),
        conn_health_checks=True,
    )
}
_engine = DATABASES["default"]["ENGINE"]
if _engine.endswith("sqlite3"):
    _db_name = DATABASES["default"].get("NAME")
    if _db_name and _db_name != ":memory:":
        Path(_db_name).parent.mkdir(parents=True, exist_ok=True)
    # WAL allows concurrent reads while writing; IMMEDIATE avoids
    # "database is locked" errors with concurrent writers.
    DATABASES["default"]["CONN_MAX_AGE"] = 0
    DATABASES["default"]["OPTIONS"] = {
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
        "transaction_mode": "IMMEDIATE",
    }
elif _engine.endswith("mysql"):
    DATABASES["default"]["OPTIONS"] = {
        "charset": "utf8mb4",
        "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Data retention (manage.py cleanup, manage.py backup) ----------------------------------------
# Days to keep; 0 keeps forever. Pasted texts are never deleted (they are compressed instead).
IUDB_KEEP_AUDIT_DAYS = int(env("IUDB_KEEP_AUDIT_DAYS", "365"))
IUDB_KEEP_LOGIN_LOG_DAYS = int(env("IUDB_KEEP_LOGIN_LOG_DAYS", "90"))
# Player scores older than this are thinned to the last value per player, category and day.
IUDB_SCORE_FULL_DAYS = int(env("IUDB_SCORE_FULL_DAYS", "30"))
# Planet status snapshots older than this are thinned to the last one per member, planet and day.
IUDB_PLANET_STATUS_FULL_DAYS = int(env("IUDB_PLANET_STATUS_FULL_DAYS", "30"))
# SQLite backups made by manage.py backup: directory and number of files to keep.
IUDB_BACKUP_DIR = Path(env("IUDB_BACKUP_DIR", DATA_DIR / "backups"))
IUDB_BACKUP_KEEP = int(env("IUDB_BACKUP_KEEP", "14"))

# --- Player activity (universe/activity.py) -------------------------------------------------------
# Hours without a gain in points up to which a player counts as active, and after which as
# probably inactive; in between as quiet.
IUDB_ACTIVITY_ACTIVE_HOURS = int(env("IUDB_ACTIVITY_ACTIVE_HOURS", "24"))
IUDB_ACTIVITY_INACTIVE_HOURS = int(env("IUDB_ACTIVITY_INACTIVE_HOURS", "72"))

# --- Users and security -------------------------------------------------------------------------

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Login throttling: locked for 1 hour after 5 failed attempts per username + IP.
AXES_FAILURE_LIMIT = int(env("IUDB_LOGIN_FAILURE_LIMIT", "5"))
AXES_COOLOFF_TIME = 1  # hours
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_TEMPLATE = "accounts/locked_out.html"
# Behind a reverse proxy, take the real client IP from X-Forwarded-For
# (IUDB_PROXY_COUNT = number of trusted proxies in front, usually 1).
IUDB_PROXY_COUNT = int(env("IUDB_PROXY_COUNT", "0"))
AXES_CLIENT_IP_CALLABLE = "core.net.client_ip"

SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

# IUDB_HTTPS=true as soon as the site is served via HTTPS (reverse proxy).
if env_bool("IUDB_HTTPS", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env_bool("IUDB_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = int(env("IUDB_HSTS_SECONDS", "2592000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^metrics$"]

# HSTS for subdomains and preload deliberately off: iudb usually runs on a subdomain of a
# private domain whose other subdomains we do not know.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

# --- Language, time, files -----------------------------------------------------------------------

LANGUAGE_CODE = "de"
TIME_ZONE = env("IUDB_TIME_ZONE", "Europe/Berlin")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = Path(env("IUDB_STATIC_ROOT", BASE_DIR / "staticfiles"))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG or env_bool("IUDB_TESTING")
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

# Maximum size of a pasted text (characters). Game pages are rarely larger than 200 kB.
IUDB_MAX_PASTE_CHARS = int(env("IUDB_MAX_PASTE_CHARS", "500000"))
DATA_UPLOAD_MAX_MEMORY_SIZE = IUDB_MAX_PASTE_CHARS * 4 + 65536
# Requests per minute and access token the userscript may send (passive capture).
IUDB_CAPTURE_PER_MINUTE = int(env("IUDB_CAPTURE_PER_MINUTE", "60"))
# Requests per minute and access token to the MCP endpoint (AI assistants).
IUDB_MCP_PER_MINUTE = int(env("IUDB_MCP_PER_MINUTE", "60"))
# Days a connected assistant (OAuth) stays connected without being used.
IUDB_OAUTH_REFRESH_DAYS = int(env("IUDB_OAUTH_REFRESH_DAYS", "60"))

# Prometheus metrics at /metrics: off unless a token is set. The scraper sends it as
# "Authorization: Bearer <token>". See docs/operations.md, "Monitoring".
IUDB_METRICS_TOKEN = env("IUDB_METRICS_TOKEN", "")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("IUDB_LOG_LEVEL", "INFO")},
}
