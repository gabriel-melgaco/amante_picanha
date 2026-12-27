"""
Django settings.
Everything is driven by environment variables (compose env_file / CI).
"""
import os
import sys
from pathlib import Path

from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured

from accounts.email import (
    DUMMY_EMAIL_BACKEND,
    validate_frontend_base_url,
    validate_mailbox,
)

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'dev-insecure')
DEBUG = os.environ.get('DJANGO_DEBUG', 'true').lower() != 'false'
SITE_ENVIRONMENT = os.environ.get('SITE_ENVIRONMENT', 'sandbox').strip().lower()
if SITE_ENVIRONMENT not in ('sandbox', 'production'):
    raise ImproperlyConfigured('SITE_ENVIRONMENT deve ser sandbox ou production.')
ALLOWED_HOSTS = [h.strip() for h in os.environ.get('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if h.strip()]


def _env_positive_int(name, default):
    raw = os.environ.get(name, str(default))
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ImproperlyConfigured(f'{name} deve ser um inteiro positivo.') from None
    if value < 1:
        raise ImproperlyConfigured(f'{name} deve ser um inteiro positivo.')
    return value


def _env_nonnegative_int(name, default):
    raw = os.environ.get(name, str(default))
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ImproperlyConfigured(f'{name} deve ser um inteiro não negativo.') from None
    if value < 0:
        raise ImproperlyConfigured(f'{name} deve ser um inteiro não negativo.')
    return value


# Privacy-preserving audience collection. Disabled until explicitly reviewed
# and enabled in the environment; identifiers use a short-lived daily HMAC.
AUDIENCE_TRACKING_ENABLED = (
    os.environ.get('AUDIENCE_TRACKING_ENABLED', 'false').lower() == 'true'
)
AUDIENCE_HMAC_SECRET = os.environ.get('AUDIENCE_HMAC_SECRET', '') or SECRET_KEY
AUDIENCE_SESSION_INACTIVITY_MINUTES = _env_positive_int(
    'AUDIENCE_SESSION_INACTIVITY_MINUTES', 30
)
AUDIENCE_VISITOR_RETENTION_HOURS = _env_positive_int(
    'AUDIENCE_VISITOR_RETENTION_HOURS', 48
)
AUDIENCE_AGGREGATE_RETENTION_DAYS = _env_positive_int(
    'AUDIENCE_AGGREGATE_RETENTION_DAYS', 180
)
AUDIENCE_RATE_LIMIT_PER_MINUTE = _env_positive_int(
    'AUDIENCE_RATE_LIMIT_PER_MINUTE', 30
)
AUDIENCE_TRUSTED_PROXY_COUNT = _env_nonnegative_int(
    'AUDIENCE_TRUSTED_PROXY_COUNT', 0
)
AUDIENCE_INTERNAL_IPS = [
    item.strip()
    for item in os.environ.get('AUDIENCE_INTERNAL_IPS', '').split(',')
    if item.strip()
]

INSTALLED_APPS = [
    'analytics',
    'content',
    'categories',
    'products',
    'listings',
    'shipping',
    'accounts',
    'clients',
    'orders',
    'payments',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.sites',
    'django_celery_beat',
    'allauth',
    'allauth.account',
    'allauth.headless',
    'allauth.socialaccount',
    'allauth.socialaccount.providers.google',
    'rest_framework',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'accounts.middleware.AccountsAPIGateMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'allauth.account.middleware.AccountMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

AUTH_USER_MODEL = 'accounts.User'
SITE_ID = 1

AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
    'allauth.account.auth_backends.AuthenticationBackend',
]

# Keep the authentication API closed until email delivery is operational.
ACCOUNTS_API_ENABLED = os.environ.get('ACCOUNTS_API_ENABLED', 'false').lower() == 'true'
# Maximum JSON body accepted by the private clients API (bytes). Larger
# payloads are refused with 413 before the JSON is parsed.
CLIENTS_API_MAX_BODY_BYTES = int(
    os.environ.get('CLIENTS_API_MAX_BODY_BYTES', '16384')
)
# Administrative category writes accept the same small JSON body budget.
CATEGORIES_API_MAX_BODY_BYTES = int(
    os.environ.get('CATEGORIES_API_MAX_BODY_BYTES', '16384')
)
# Administrative product/variant/stock JSON writes.
PRODUCTS_API_MAX_BODY_BYTES = int(
    os.environ.get('PRODUCTS_API_MAX_BODY_BYTES', '16384')
)
# Administrative listing JSON writes.
LISTINGS_API_MAX_BODY_BYTES = int(
    os.environ.get('LISTINGS_API_MAX_BODY_BYTES', '16384')
)
# Administrative shipping JSON writes.
SHIPPING_API_MAX_BODY_BYTES = int(
    os.environ.get('SHIPPING_API_MAX_BODY_BYTES', '16384')
)
# Customer shipping quote API body/rate limits (isolated cache keys).
SHIPPING_QUOTE_API_MAX_BODY_BYTES = int(
    os.environ.get('SHIPPING_QUOTE_API_MAX_BODY_BYTES', '32768')
)
SHIPPING_QUOTE_RATE_LIMIT_USER = int(
    os.environ.get('SHIPPING_QUOTE_RATE_LIMIT_USER', '10')
)
SHIPPING_QUOTE_RATE_LIMIT_IP = int(
    os.environ.get('SHIPPING_QUOTE_RATE_LIMIT_IP', '30')
)
SHIPPING_QUOTE_RATE_WINDOW_SECONDS = int(
    os.environ.get('SHIPPING_QUOTE_RATE_WINDOW_SECONDS', '60')
)
# Local order creation API. Only quote_id, service_id and operation_id are
# accepted; the limit is isolated from the other private JSON APIs.
ORDERS_API_MAX_BODY_BYTES = int(
    os.environ.get('ORDERS_API_MAX_BODY_BYTES', '16384')
)
ORDERS_OPERATION_LEASE_SECONDS = int(
    os.environ.get('ORDERS_OPERATION_LEASE_SECONDS', '120')
)
ORDERS_OPERATION_WAIT_SECONDS = float(
    os.environ.get('ORDERS_OPERATION_WAIT_SECONDS', '8')
)
ORDERS_EXPIRY_BATCH_SIZE = int(
    os.environ.get('ORDERS_EXPIRY_BATCH_SIZE', '100')
)
# Payment API limits and bounded reconciliation/hold policy.
PAYMENTS_API_MAX_BODY_BYTES = int(
    os.environ.get('PAYMENTS_API_MAX_BODY_BYTES', '16384')
)
PAYMENTS_WEBHOOK_MAX_BODY_BYTES = int(
    os.environ.get('PAYMENTS_WEBHOOK_MAX_BODY_BYTES', '65536')
)
PAYMENTS_WEBHOOK_RETENTION_DAYS = int(
    os.environ.get('PAYMENTS_WEBHOOK_RETENTION_DAYS', '30')
)
PAYMENTS_WEBHOOK_SIGNATURE_TOLERANCE_SECONDS = int(
    os.environ.get('PAYMENTS_WEBHOOK_SIGNATURE_TOLERANCE_SECONDS', '300')
)
PAYMENTS_API_RATE_LIMIT_USER = int(
    os.environ.get('PAYMENTS_API_RATE_LIMIT_USER', '20')
)
PAYMENTS_API_RATE_WINDOW_SECONDS = int(
    os.environ.get('PAYMENTS_API_RATE_WINDOW_SECONDS', '60')
)
PAYMENTS_OPERATION_RECOVERY_WINDOW_SECONDS = int(
    os.environ.get('PAYMENTS_OPERATION_RECOVERY_WINDOW_SECONDS', '120')
)
PAYMENTS_OPERATION_RECOVERY_RATE_LIMIT_USER = int(
    os.environ.get('PAYMENTS_OPERATION_RECOVERY_RATE_LIMIT_USER', '60')
)
PAYMENTS_OPERATION_RECOVERY_RATE_WINDOW_SECONDS = int(
    os.environ.get('PAYMENTS_OPERATION_RECOVERY_RATE_WINDOW_SECONDS', '60')
)
PAYMENTS_PREPARING_LEASE_SECONDS = int(
    os.environ.get('PAYMENTS_PREPARING_LEASE_SECONDS', '120')
)
PAYMENTS_RECONCILE_BATCH_SIZE = int(
    os.environ.get('PAYMENTS_RECONCILE_BATCH_SIZE', '100')
)
PAYMENTS_RECONCILE_MAX_ATTEMPTS = int(
    os.environ.get('PAYMENTS_RECONCILE_MAX_ATTEMPTS', '10')
)
PAYMENTS_RECONCILE_INTERVAL_SECONDS = int(
    os.environ.get('PAYMENTS_RECONCILE_INTERVAL_SECONDS', '60')
)
PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS = int(
    os.environ.get(
        'PAYMENTS_POST_APPROVAL_RECONCILE_INTERVAL_SECONDS', '21600'
    )
)
# Successful observations must cover the whole window; monitoring fails closed
# when the configured check cap cannot cover ceil(window / interval) + 1.
PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS = int(
    os.environ.get('PAYMENTS_POST_APPROVAL_RECONCILE_WINDOW_DAYS', '30')
)
PAYMENTS_POST_APPROVAL_RECONCILE_BATCH_SIZE = int(
    os.environ.get('PAYMENTS_POST_APPROVAL_RECONCILE_BATCH_SIZE', '20')
)
PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS = int(
    os.environ.get('PAYMENTS_POST_APPROVAL_RECONCILE_MAX_CHECKS', '121')
)
# A final observation must cover the window end. Beat ticks delayed up to and
# including this exact grace boundary may still perform that last check;
# beyond it an uncovered window raises a gap incident even when all earlier
# GETs succeeded. The inclusive boundary costs at most one tick of extra delay.
PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS = int(
    os.environ.get('PAYMENTS_POST_APPROVAL_RECONCILE_GRACE_SECONDS', '300')
)
PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS = int(
    os.environ.get('PAYMENTS_POST_APPROVAL_RETRY_BASE_SECONDS', '60')
)
PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS = int(
    os.environ.get('PAYMENTS_POST_APPROVAL_RETRY_MAX_SECONDS', '3600')
)
# Product/variant image uploads are decoded by Pillow before being stored.
PRODUCTS_IMAGE_MAX_BYTES = int(
    os.environ.get('PRODUCTS_IMAGE_MAX_BYTES', str(10 * 1024 * 1024))
)
PRODUCTS_IMAGE_MAX_DIMENSION = int(
    os.environ.get('PRODUCTS_IMAGE_MAX_DIMENSION', '8000')
)
PRODUCTS_IMAGE_MAX_PIXELS = int(
    os.environ.get('PRODUCTS_IMAGE_MAX_PIXELS', '48000000')
)
# ViaCEP lookup. The provider URL is fixed in clients.postal_codes; these
# values only control the outbound timeout and the local safeguards.
CLIENTS_POSTAL_CODE_TIMEOUT_SECONDS = float(
    os.environ.get('CLIENTS_POSTAL_CODE_TIMEOUT_SECONDS', '3')
)
CLIENTS_POSTAL_CODE_CACHE_SECONDS = int(
    os.environ.get('CLIENTS_POSTAL_CODE_CACHE_SECONDS', '86400')
)
CLIENTS_POSTAL_CODE_RATE_LIMIT = int(
    os.environ.get('CLIENTS_POSTAL_CODE_RATE_LIMIT', '20')
)
CLIENTS_POSTAL_CODE_RATE_WINDOW_SECONDS = int(
    os.environ.get('CLIENTS_POSTAL_CODE_RATE_WINDOW_SECONDS', '60')
)
ACCOUNTS_FRONTEND_BASE_URL = validate_frontend_base_url(
    os.environ.get('ACCOUNTS_FRONTEND_BASE_URL', 'http://localhost:5173')
)

# Melhor Envio OAuth integration (Phase 2). Disabled by default; when enabled,
# incomplete/invalid server configuration fails closed at startup without
# printing secret values.
from shipping.melhor_envio_config import load_melhor_envio_settings

MELHOR_ENVIO = load_melhor_envio_settings(os.environ)
MELHOR_ENVIO_ENABLED = MELHOR_ENVIO['MELHOR_ENVIO_ENABLED']
MELHOR_ENVIO_ENVIRONMENT = MELHOR_ENVIO['MELHOR_ENVIO_ENVIRONMENT']
MELHOR_ENVIO_CLIENT_ID = MELHOR_ENVIO['MELHOR_ENVIO_CLIENT_ID']
MELHOR_ENVIO_CLIENT_SECRET = MELHOR_ENVIO['MELHOR_ENVIO_CLIENT_SECRET']
MELHOR_ENVIO_REDIRECT_URI = MELHOR_ENVIO['MELHOR_ENVIO_REDIRECT_URI']
MELHOR_ENVIO_USER_AGENT = MELHOR_ENVIO['MELHOR_ENVIO_USER_AGENT']
MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS = MELHOR_ENVIO['MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS']
MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS = MELHOR_ENVIO['MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS']
MELHOR_ENVIO_READ_TIMEOUT_SECONDS = MELHOR_ENVIO['MELHOR_ENVIO_READ_TIMEOUT_SECONDS']
del MELHOR_ENVIO
# Melhor Envio webhook intake limits and retention.
MELHOR_ENVIO_WEBHOOK_MAX_BODY_BYTES = int(
    os.environ.get('MELHOR_ENVIO_WEBHOOK_MAX_BODY_BYTES', '65536')
)
MELHOR_ENVIO_WEBHOOK_RETENTION_DAYS = int(
    os.environ.get('MELHOR_ENVIO_WEBHOOK_RETENTION_DAYS', '30')
)
MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS = int(
    os.environ.get('MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS', '5')
)

# Mercado Pago Orders API. Disabled by default in every environment; secrets
# stay server-side and are empty while disabled.
from payments.config import load_mercado_pago_settings

MERCADO_PAGO = load_mercado_pago_settings(os.environ)
MERCADOPAGO_ENABLED = MERCADO_PAGO['MERCADOPAGO_ENABLED']
MERCADOPAGO_ENVIRONMENT = MERCADO_PAGO['MERCADOPAGO_ENVIRONMENT']
MERCADOPAGO_PUBLIC_KEY = MERCADO_PAGO['MERCADOPAGO_PUBLIC_KEY']
MERCADOPAGO_ACCESS_TOKEN = MERCADO_PAGO['MERCADOPAGO_ACCESS_TOKEN']
MERCADOPAGO_WEBHOOK_SECRET = MERCADO_PAGO['MERCADOPAGO_WEBHOOK_SECRET']
MERCADOPAGO_SELLER_USER_ID = MERCADO_PAGO['MERCADOPAGO_SELLER_USER_ID']
MERCADOPAGO_TIMEOUT_SECONDS = MERCADO_PAGO['MERCADOPAGO_TIMEOUT_SECONDS']
del MERCADO_PAGO

# Google is a separate gate. It only operates when the accounts API is also
# enabled and all three values below are valid.
GOOGLE_OAUTH_ENABLED = os.environ.get('GOOGLE_OAUTH_ENABLED', 'false').lower() == 'true'
GOOGLE_OAUTH_CLIENT_ID = os.environ.get('GOOGLE_OAUTH_CLIENT_ID', '')
GOOGLE_OAUTH_CLIENT_SECRET = os.environ.get('GOOGLE_OAUTH_CLIENT_SECRET', '')
GOOGLE_OAUTH_CALLBACK_URL = os.environ.get('GOOGLE_OAUTH_CALLBACK_URL', '')

SOCIALACCOUNT_PROVIDERS = {
    'google': {
        'SCOPE': ['openid', 'profile', 'email'],
        'AUTH_PARAMS': {
            'access_type': 'online',
            'prompt': 'select_account',
        },
        'OAUTH_PKCE_ENABLED': True,
        'VERIFIED_EMAIL': False,
        'EMAIL_AUTHENTICATION': False,
        'provider_class': 'accounts.social.GoogleProvider',
    }
}
if GOOGLE_OAUTH_ENABLED and GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET:
    SOCIALACCOUNT_PROVIDERS['google']['APP'] = {
        'client_id': GOOGLE_OAUTH_CLIENT_ID,
        'secret': GOOGLE_OAUTH_CLIENT_SECRET,
    }
SOCIALACCOUNT_ADAPTER = 'accounts.social.UserSocialAccountAdapter'
SOCIALACCOUNT_AUTO_SIGNUP = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION = False
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = False
SOCIALACCOUNT_LOGIN_ON_GET = False
SOCIALACCOUNT_STORE_TOKENS = False

EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', DUMMY_EMAIL_BACKEND)
DEFAULT_FROM_EMAIL = validate_mailbox(
    os.environ.get(
        'DEFAULT_FROM_EMAIL', 'Amante Picanha <no-reply@localhost>'
    ),
    field='DEFAULT_FROM_EMAIL',
)
RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '')
RESEND_REPLY_TO = os.environ.get('RESEND_REPLY_TO', '')
ANYMAIL = {
    'RESEND_API_KEY': RESEND_API_KEY,
    'REQUESTS_TIMEOUT': 10,
}
if RESEND_REPLY_TO:
    ANYMAIL['SEND_DEFAULTS'] = {
        'reply_to': [
            validate_mailbox(RESEND_REPLY_TO, field='RESEND_REPLY_TO')
        ],
    }
ACCOUNT_EMAIL_SUBJECT_PREFIX = '[Amante Picanha] '

ACCOUNT_LOGIN_METHODS = {'email'}
ACCOUNT_SIGNUP_FIELDS = ['email*', 'password1*']
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_EMAIL_VERIFICATION = 'mandatory'
ACCOUNT_PREVENT_ENUMERATION = True
ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS = 3
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = False
ACCOUNT_EMAIL_UNKNOWN_ACCOUNTS = True
ACCOUNT_EMAIL_NOTIFICATIONS = False
ACCOUNT_LOGIN_ON_PASSWORD_RESET = False
PASSWORD_RESET_TIMEOUT = 60 * 60
ACCOUNT_ADAPTER = 'accounts.adapters.UserAccountAdapter'
ACCOUNT_SIGNUP_FORM_CLASS = 'accounts.forms.ForbiddenFieldsSignupForm'

HEADLESS_ONLY = True
HEADLESS_CLIENTS = ('browser',)
HEADLESS_FRONTEND_URLS = {
    'account_confirm_email': (
        f'{ACCOUNTS_FRONTEND_BASE_URL}/account/verify-email/{{key}}'
    ),
    'account_reset_password': (
        f'{ACCOUNTS_FRONTEND_BASE_URL}/account/password/reset'
    ),
    'account_reset_password_from_key': (
        f'{ACCOUNTS_FRONTEND_BASE_URL}/account/password/reset/key/{{key}}'
    ),
    'account_signup': f'{ACCOUNTS_FRONTEND_BASE_URL}/account/signup',
    'socialaccount_login_error': (
        f'{ACCOUNTS_FRONTEND_BASE_URL}/account/google/return/login'
    ),
    'socialaccount_login_cancelled': (
        f'{ACCOUNTS_FRONTEND_BASE_URL}/account/google/return/login'
    ),
}

# Explicit thresholds are documented in docs/superpowers/specs/.
ACCOUNT_RATE_LIMITS = {
    'login': '30/m/ip',
    'login_failed': '10/m/ip,5/5m/key',
    'signup': '10/m/ip',
    'reset_password': '10/m/ip,3/m/key',
    'confirm_email': '1/60s/key',
}

# Per-process until a shared cache is provisioned for a multi-worker rollout.
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
    }
}

# X-Forwarded-For is ignored unless an explicit trusted-proxy boundary exists.
ALLAUTH_TRUSTED_PROXY_COUNT = 0

# Trust X-Forwarded-Proto only behind a proxy that overwrites it and is the
# only public entry point; see deploy/nginx.conf and deploy/.env.example.
SECURE_PROXY_SSL_HEADER = (
    ('HTTP_X_FORWARDED_PROTO', 'https')
    if os.environ.get('DJANGO_TRUST_PROXY_SSL_HEADER', 'false').lower() == 'true'
    else None
)

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_HTTPONLY = False
CSRF_FAILURE_VIEW = 'clients.csrf.csrf_failure'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('POSTGRES_DB', 'amante_picanha'),
        'USER': os.environ.get('POSTGRES_USER', 'amante'),
        'PASSWORD': os.environ.get('POSTGRES_PASSWORD', 'amante'),
        'HOST': os.environ.get('POSTGRES_HOST', 'db'),
        'PORT': os.environ.get('POSTGRES_PORT', '5432'),
    }
}

# Storage: MinIO (S3) quando configurado; senão filesystem local (dev/CI).
if os.environ.get('S3_BUCKET'):
    STORAGES = {
        'default': {
            'BACKEND': 'storages.backends.s3.S3Storage',
            'OPTIONS': {
                'access_key': os.environ.get('S3_ACCESS_KEY_ID'),
                'secret_key': os.environ.get('S3_SECRET_ACCESS_KEY'),
                'endpoint_url': os.environ.get('S3_ENDPOINT_URL', 'http://minio:9000'),
                'bucket_name': os.environ['S3_BUCKET'],
                'default_acl': 'private',
                'url_protocol': os.environ.get('S3_URL_PROTOCOL', 'http:'),
                'custom_domain': os.environ.get('S3_CUSTOM_DOMAIN'),
            },
        },
        'staticfiles': {
            'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
        },
    }
else:
    STORAGES = {
        'default': {
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
        },
        'staticfiles': {
            'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
        },
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'pt-br'
TIME_ZONE = 'America/Sao_Paulo'
USE_I18N = True
USE_TZ = True

CELERY_TESTING = (
    'test' in sys.argv
    or os.environ.get('DJANGO_TESTING', '').lower() == 'true'
)
# Worker/beat validate this at startup via config.celery.require_broker_url.
# Management commands such as check and collectstatic must still import
# settings without a broker, so no runtime default exists outside tests.
CELERY_BROKER_URL = os.environ.get('CELERY_BROKER_URL', '').strip()
if not CELERY_BROKER_URL and CELERY_TESTING:
    CELERY_BROKER_URL = 'memory://'
CELERY_BROKER_TRANSPORT_OPTIONS = {
    'global_keyprefix': 'amante_picanha:celery:',
}
CELERY_RESULT_BACKEND = None
CELERY_TASK_IGNORE_RESULT = True
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = TIME_ZONE
CELERY_ENABLE_UTC = True
CELERY_BEAT_SCHEDULER = 'django_celery_beat.schedulers:DatabaseScheduler'
CELERY_BEAT_SCHEDULE = {
    'melhor_envio_refresh_token': {
        'task': 'shipping.tasks.refresh_melhor_envio_token',
        'schedule': crontab(minute=0, hour='*/6'),
    },
    'melhor_envio_sync_catalog': {
        'task': 'shipping.tasks.sync_melhor_envio_catalog',
        'schedule': crontab(minute=15, hour=3),
    },
    'melhor_envio_cleanup_webhooks': {
        'task': 'shipping.tasks.cleanup_melhor_envio_webhook_events',
        'schedule': crontab(minute=45, hour=4),
    },
    'orders_expire_pending': {
        'task': 'orders.tasks.expire_pending_orders',
        'schedule': 60.0,
    },
    'orders_dispatch_pending_emails': {
        'task': 'orders.tasks.dispatch_pending_order_emails',
        'schedule': 60.0,
    },
    'payments_reconcile_pending': {
        'task': 'payments.tasks.reconcile_pending_payments',
        'schedule': 60.0,
    },
    'payments_cleanup_webhooks': {
        'task': 'payments.tasks.cleanup_payment_webhook_events',
        'schedule': crontab(minute=30, hour=4),
    },
}

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
# Local filesystem fallback for uploads when S3/MinIO is not configured.
MEDIA_ROOT = Path(os.environ.get('MEDIA_ROOT', str(BASE_DIR / 'media')))
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
