import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("GAMEHUB_DATA", BASE_DIR / "data"))
SECRET_KEY = os.environ["GAMEHUB_SECRET"]
DEBUG = False
ALLOWED_HOSTS = os.environ.get("GAMEHUB_HOSTS", "localhost,127.0.0.1").split(",")
PUBLIC = os.environ.get("GAMEHUB_HTTPS") == "1"
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "django.contrib.staticfiles", "hub"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware", "hub.middleware.SecurityHeaders",
]
ROOT_URLCONF = "hub.urls"
WSGI_APPLICATION = "hub.wsgi.application"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True,
              "OPTIONS": {"context_processors": ["django.template.context_processors.request"]}}]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": DATA_DIR / "games.sqlite3",
                         "OPTIONS": {"timeout": 12, "transaction_mode": "IMMEDIATE"}}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [{"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS":{"min_length": 10}}]
LANGUAGE_CODE = "ru"
USE_TZ = True
TIME_ZONE = "Europe/Moscow"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = PUBLIC
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = "Lax"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if PUBLIC else None
SECURE_SSL_REDIRECT = PUBLIC
SECURE_HSTS_SECONDS = 86400 if PUBLIC else 0
SECURE_REFERRER_POLICY = "no-referrer"
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DATA_UPLOAD_MAX_MEMORY_SIZE = 65536
LOGIN_URL = "/"
GAMEHUB_ORIGIN = os.environ.get("GAMEHUB_ORIGIN", "http://localhost:8000").rstrip("/")
EMAIL_HOST = os.environ.get("GAMEHUB_MAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("GAMEHUB_MAIL_PORT", "465"))
EMAIL_HOST_USER = os.environ.get("GAMEHUB_MAIL_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("GAMEHUB_MAIL_PASSWORD", "")
EMAIL_USE_SSL = True
EMAIL_TIMEOUT = 7
DEFAULT_FROM_EMAIL = f"Game Hub <{EMAIL_HOST_USER or 'hello@localhost'}>"
PASSWORD_RESET_TIMEOUT = 2 * 60 * 60
