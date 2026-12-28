import sys
from pathlib import Path
import tomllib

from base.silk import enable_silk, should_record  # noqa: F401

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


VERSION = "unknown"
CHANGELOG_DIR = BASE_DIR / "../changelog"
# adopt path to your pyproject.toml
pyproject_toml_file = BASE_DIR / "../pyproject.toml"
if pyproject_toml_file.is_file():  # pragma: no branch
    with open(pyproject_toml_file, "rb") as f:
        data = tomllib.load(f)
    # PEP 621 [project], or Poetry's own [tool.poetry].
    VERSION = data.get("project", {}).get("version") or data.get("tool", {}).get("poetry", {}).get(
        "version", VERSION
    )

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = "django-insecure-35c6=m7c4nu++9cw5ipmxz$klg_8(rf%b1*1(%rvq&cqcml$cd"

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = True

ALLOWED_HOSTS = []

# Application definition

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "rest_framework",
    "drf_spectacular",
    "oauth2_provider",
    "crispy_forms",
    "django_celery_results",
    "django_celery_beat",
    "auditlog",
    "axes",
    "access_log",
    "base",
    "holidays",
    "locations",
    "machines",
    "people",
    "space",
    "tokens",
    "users",
    "comments",
    "api",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "users.middleware.LanguageMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "auditlog.middleware.AuditlogMiddleware",
    # Must be last: turns axes lockouts into the lockout response.
    "axes.middleware.AxesMiddleware",
]

AUTHENTICATION_BACKENDS = [
    # Must come first, so locked-out logins are rejected before checking the password.
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

# Lock out a username from an IP after repeated failed logins.
# Locking by username+IP (not IP alone) means people sharing the space's network
# don't lock each other out, and an attacker can't lock a user out everywhere.
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1  # hours
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
# The login form posts the email as "username"; axes would otherwise look for
# a credential named after USERNAME_FIELD ("email") and record no username.
AXES_USERNAME_FORM_FIELD = "username"
# Behind a reverse proxy REMOTE_ADDR is the proxy, which would turn the
# username+IP lockout into a username-only one. Resolve the client address like
# DRF's throttles instead, honouring REST_FRAMEWORK["NUM_PROXIES"].
AXES_CLIENT_IP_CALLABLE = "base.client_ip.get_client_ip"

ROOT_URLCONF = "rfiding.urls"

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
                "space.processors.space_state_processor",
                "base.processors.menu_processor",
                "base.processors.version_processor",
            ],
        },
    },
]

WSGI_APPLICATION = "rfiding.wsgi.application"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# Per-process and therefore NOT shared between web and Celery workers. Anything
# that must be consistent across processes (e.g. holidays.utils.is_today_holiday)
# needs a shared backend - settings.prod.py overrides this with Redis.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# Internationalization
# https://docs.djangoproject.com/en/5.0/topics/i18n/

LANGUAGE_CODE = "en-us"

LANGUAGES = [
    ("en", "English"),
    ("de", "Deutsch"),
]

TIME_ZONE = "UTC"

USE_I18N = True
TIME_FORMAT = "H:i"

USE_TZ = True

LOCALE_PATHS = [
    BASE_DIR / "locale",
]

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.0/howto/static-files/

STATIC_URL = "public/"

STATICFILES_DIRS = [
    BASE_DIR / "static",
]

# Default primary key field type
# https://docs.djangoproject.com/en/5.0/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "users.RFIDingUser"
LOGIN_REDIRECT_URL = "/"

INTERNAL_IPS = [
    "127.0.0.1",
]

REST_FRAMEWORK = {
    # Use Django's standard `django.contrib.auth` permissions,
    # or allow read-only access for unauthenticated users.
    "DEFAULT_PERMISSION_CLASSES": ["api.permissions.DjangoModelPermissionsWithView"],
    # Session stays first so pre-existing session-authenticated dashboard-internal
    # DRF views (ajax autocomplete, etc.) keep their original 401-vs-403 behavior -
    # DRF picks authenticators[0].authenticate_header() for that, and OAuth2's header
    # would otherwise coerce every anonymous 403 into a 401. The new `/api/rest/`
    # viewsets pin `authentication_classes = [OAuth2Authentication]` explicitly
    # (see api.viewsets.base.OAuth2OnlyMixin) so they are OAuth2-only regardless of
    # this order.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "oauth2_provider.contrib.rest_framework.OAuth2Authentication",
    ],
    "DEFAULT_FILTER_BACKENDS": [
        "base.filtering.DRFFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "api.pagination.PageLengthPagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # Applied per view (OAuth2OnlyMixin, machine registration), not globally, so
    # the machine-facing access API isn't throttled.
    # Throttles identify anonymous clients by IP. With NUM_PROXIES unset DRF
    # trusts the client-supplied X-Forwarded-For, so anyone could dodge the
    # limits by sending a new value each time. 0 = use REMOTE_ADDR; behind a
    # reverse proxy set it to the number of proxies (see settings.prod.py).
    "NUM_PROXIES": 0,
    "DEFAULT_THROTTLE_RATES": {
        "user": "1000/hour",
        "machine_register": "30/hour",
        # Wrong space secrets per client; right ones are never limited.
        "space_state_secret": "10/hour",
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Rfiding Admin API",
    "DESCRIPTION": "REST API covering the data and actions available in the Rfiding admin dashboard.",
    "VERSION": VERSION,
    "SERVE_INCLUDE_SCHEMA": False,
    "PREPROCESSING_HOOKS": ["api.schema.only_admin_api"],
    "ENUM_NAME_OVERRIDES": {
        "ThemeColorEnum": "users.models.THEME_COLORS",
    },
}

OAUTH2_PROVIDER = {
    "SCOPES": {
        "read": "Read access to your account and the data it can see in the dashboard",
        "write": "Write access to perform dashboard actions",
    },
    "ACCESS_TOKEN_EXPIRE_SECONDS": 60 * 60 * 8,
    # RFC 9700 (OAuth 2.0 Security Best Current Practice). These become the
    # defaults in django-oauth-toolkit 4.0. Clients use the authorization code
    # flow with PKCE (S256) or client credentials; the implicit and password
    # grants are rejected.
    "COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT": True,
    "COMPLIANT_BCP_RFC9700_PASSWORD_GRANT": True,
    "COMPLIANT_BCP_RFC9700_PKCE_METHOD": True,
    # Only in the Authorization header, never in the query string (and so in logs).
    "COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT": True,
    "COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS": True,
    # Only a SHA-256 checksum of new tokens is stored. Tokens issued before this
    # was enabled stay valid until they expire.
    "COMPLIANT_BCP_RFC9700_TOKEN_STORAGE": True,
    # Reusing an already rotated refresh token revokes all tokens descended from it.
    "REFRESH_TOKEN_REUSE_PROTECTION": True,
    "COMPLIANT_BCP_RFC9700_REFRESH_TOKEN": True,
}

SILENCED_SYSTEM_CHECKS = [
    # http redirect URIs stay allowed on purpose, for native apps' loopback
    # callbacks (http://127.0.0.1, RFC 8252).
    "oauth2_provider.W008",
]

CRISPY_ALLOWED_TEMPLATE_PACKS = "daisyui"
CRISPY_TEMPLATE_PACK = "daisyui"

SPACE_STATE_SECRET = "12345"
SPACE_NAME = "Makerspace"
SPACE_CONTACT = "01234 / 123456"

# Let members sign in with an e-mailed code to see their own qualifications.
ENABLE_SELF_SERVICE = True
# What members enter to request that e-mail: "email", "member_id" or "both".
PERSON_LOGIN_FIELDS = "email"

# Show a public page for each machine to visitors who aren't signed in, with its
# location, opening times and instructors.
ENABLE_PUBLIC_MACHINE_PAGES = True

# While machines run firmware that sends only the first 8 characters of longer
# tag UIDs (old firmware) next to firmware that sends the full UID: a token ID
# and a stored serial also match if the shorter one has this length and starts
# the longer one. A full UID that matches a short serial replaces it, so the
# tokens get their full UIDs over time. Set it to 8 only while such firmware is
# in use: a tag whose UID merely starts like a short serial takes that token over.
TOKEN_ID_LEGACY_LENGTH = None

# Prove to machines on the ESPHome native API that they are connected to this
# server, by signing their challenge with the machine's API key. Turn it off for
# firmware that doesn't implement it; the connection is still authenticated and
# encrypted with the machine's encryption key.
ESPHOME_VERIFY_SERVER = True

ASGI_APPLICATION = "rfiding.asgi.application"

CELERY_RESULT_BACKEND = "django-db"


def filter_unknown_token(record):
    return str(record.msg).startswith("Unknown token used")


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{name} {levelname} {asctime} {message}",
            "style": "{",
        },
        "simple": {
            "format": "{levelname} {message}",
            "style": "{",
        },
    },
    "filters": {
        "require_debug_false": {
            "()": "django.utils.log.RequireDebugFalse",
        },
        "require_debug_true": {
            "()": "django.utils.log.RequireDebugTrue",
        },
        "filter_unknown_tokens": {
            "()": "django.utils.log.CallbackFilter",
            "callback": filter_unknown_token,
        },
    },
    "handlers": {
        "console": {
            "filters": ["require_debug_true"],
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
        "console_verbose": {
            "filters": ["require_debug_true"],
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
        "mail_admins": {
            "filters": ["require_debug_false"],
            "class": "django.utils.log.AdminEmailHandler",
        },
        # Also in production: Celery and the machine manager log to stderr,
        # which ends up in their service logs.
        "console_always": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "INFO",
        },
        "tokens.models": {
            "filters": ["filter_unknown_tokens"],
            "handlers": ["console_verbose", "mail_admins"],
            "level": "INFO",
        },
        "rfiding.slow_queries": {
            "handlers": ["console_always"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}

# Celery workers and the machine manager log queries taking at least this many
# milliseconds (see base/slow_queries.py). Silk covers web requests. None turns
# it off.
SLOW_QUERY_THRESHOLD_MS = 500

# Tests deliberately trigger failures (lockouts, unreachable machines, raised
# exceptions) that would otherwise be printed to stderr by Python's last-resort
# handler. assertLogs still works, since it installs its own handler.
if "test" in sys.argv:  # pragma: no branch
    LOGGING["handlers"]["null"] = {"class": "logging.NullHandler"}
    LOGGING["root"] = {"handlers": ["null"]}
    LOGGING["loggers"]["rfiding.slow_queries"]["handlers"] = ["null"]

# Silk records requests with their SQL queries, viewable at /silk/. It is
# optional (the "profiling" dependency group) and only active once
# settings.py calls enable_silk().
SILKY_AUTHENTICATION = True
SILKY_AUTHORISATION = True
# Only superusers: recorded SQL includes its parameters, e.g. session keys,
# OAuth tokens and self-service keys.
SILKY_PERMISSIONS = lambda user: user.is_superuser  # noqa: E731
# Masked in recorded request bodies, in addition to Silk's defaults (password,
# token, key, ...). "code" is the self-service login code. Headers are only
# masked on an exact name match, so the secret headers are listed by name.
# Silk always masks Authorization and Cookie.
SILKY_SENSITIVE_KEYS = {
    "username", "api", "token", "key", "secret", "password", "signature", "code",
    "api-key", "x-health-token", "x-csrftoken",
}
SILKY_MAX_REQUEST_BODY_SIZE = 1024
SILKY_MAX_RESPONSE_BODY_SIZE = 1024
# Keep the newest 10,000 requests; older ones are cleaned up on 10% of requests.
SILKY_MAX_RECORDED_REQUESTS = 10**4
SILKY_MAX_RECORDED_REQUESTS_CHECK_PERCENT = 10
# Also record how long Silk itself takes to save each request.
SILKY_META = True
# Record every request; settings.prod.py only records a sample.
SILKY_INTERCEPT_PERCENT = 100
# Applies SILKY_INTERCEPT_PERCENT and skips the OAuth endpoints.
SILKY_INTERCEPT_FUNC = should_record
if "test" in sys.argv:  # pragma: no branch
    # Tests don't need recordings, and Silk's writes would slow them down.
    SILKY_INTERCEPT_PERCENT = 0

CELERY_BROKER_URL = "redis://localhost:6379/0"
