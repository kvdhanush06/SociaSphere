import os
from pathlib import Path
from urllib.parse import urlsplit

BASE_DIR = Path(__file__).resolve().parent.parent


def env_flag(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in {'1', 'true', 'yes', 'on'}


def env_list(name, default=''):
    return [item.strip() for item in os.environ.get(name, default).split(',') if item.strip()]


DEBUG = env_flag('DEBUG', False)

SECRET_KEY = os.environ.get('SECRET_KEY')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = 'django-insecure-local-development-only'
    else:
        raise RuntimeError('SECRET_KEY must be set when DEBUG=False')

SITE_URL = os.environ.get('SITE_URL', 'https://sociasphere.allkvd.dev').rstrip('/')
SITE_NAME = os.environ.get('SITE_NAME', 'SociaSphere')

ALLOWED_HOSTS = env_list('ALLOWED_HOSTS', 'localhost,127.0.0.1')
if not DEBUG:
    ALLOWED_HOSTS = env_list('ALLOWED_HOSTS', SITE_URL.split('//')[-1].split('/')[0])
if '*' in ALLOWED_HOSTS and not DEBUG:
    raise RuntimeError('ALLOWED_HOSTS must not contain * outside DEBUG')

# Everything the browser is allowed to POST from is derived from SITE_URL unless
# the operator overrides it. Keeping the default tied to SITE_URL stops the two
# values drifting apart across deploys, which silently breaks every form.
CSRF_TRUSTED_ORIGINS = env_list('CSRF_TRUSTED_ORIGINS') or [SITE_URL]

REDIS_URL = os.environ.get('REDIS_URL')
RATELIMIT_TRUSTED_PROXIES = env_list('RATELIMIT_TRUSTED_PROXIES')
HEALTH_METRICS_TOKEN = os.environ.get('HEALTH_METRICS_TOKEN', '')
TENOR_API_KEY = os.environ.get('TENOR_API_KEY', '')

# Skills cloud sync backend. When set, profile skills can be pushed to and
# pulled from a remote store. Supported values:
#   - 'accounts.cloud_backends'           (in-memory, dev only)
#   - 'accounts.cloud_backends.s3_push_skills' (S3-compatible, production)
SKILLS_CLOUD_BACKEND = os.environ.get('SKILLS_CLOUD_BACKEND', '')
SKILLS_CLOUD_S3_BUCKET = os.environ.get('SKILLS_CLOUD_S3_BUCKET', '')
SKILLS_CLOUD_S3_REGION = os.environ.get('SKILLS_CLOUD_S3_REGION', 'us-east-1')

# Set to 1 only when a proxy in front of the app sets X-Forwarded-Proto.
# Trusting it unconditionally would let any direct client claim TLS.
TRUST_FORWARDED_PROTO = env_flag('TRUST_X_FORWARDED_PROTO', False)

INSTALLED_APPS = [
    'daphne',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.sitemaps',
    'channels',
    'core',
    'accounts',
    'posts',
    'graphs',
    'feeds',
    'discovery',
    'notifications',
    'messaging',
    'communities',
    'moderation',
    'privacy',
    'seo',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'core.middleware.ContentSecurityPolicyMiddleware',
    'core.middleware.RequestTimingMiddleware',
    'core.middleware.SuspensionMiddleware',
]

ROOT_URLCONF = 'sociasphere.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.context_processors.socia_globals',
            ],
        },
    },
]

WSGI_APPLICATION = 'sociasphere.wsgi.application'
ASGI_APPLICATION = 'sociasphere.asgi.application'

DATABASE_PATH = Path(
    os.environ.get('DATABASE_PATH') or (BASE_DIR / 'db.sqlite3')
).resolve()

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': DATABASE_PATH,
        'OPTIONS': {
            # Django's sqlite backend opens in autocommit mode, so every write
            # is its own transaction. busy_timeout keeps concurrent writers from
            # failing outright while they wait on the WAL lock.
            'init_command': (
                'PRAGMA busy_timeout=10000;'
                'PRAGMA foreign_keys=ON;'
            ),
            'transaction_mode': 'IMMEDIATE',
        },
    }
}

if not DEBUG and 'DATABASE_PATH' not in os.environ:
    raise RuntimeError(
        'DATABASE_PATH must be set in production so the database lives on a '
        'persistent volume rather than inside the deployed source tree.'
    )

if REDIS_URL:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': REDIS_URL,
            'KEY_PREFIX': 'sociasphere',
            'TIMEOUT': 300,
        }
    }
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels_redis.core.RedisChannelLayer',
            'CONFIG': {'hosts': [REDIS_URL]},
        }
    }
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'KEY_PREFIX': 'sociasphere',
            'TIMEOUT': 300,
        }
    }
    CHANNEL_LAYERS = {'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/'

LANGUAGE_CODE = 'en-us'
TIME_ZONE = os.environ.get('TIME_ZONE', 'UTC')
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGE_BACKEND = os.environ.get(
    'STORAGE_BACKEND', 'django.core.files.storage.FileSystemStorage'
)

STORAGES = {
    'default': {'BACKEND': STORAGE_BACKEND},
    'staticfiles': {
        'BACKEND': (
            'django.contrib.staticfiles.storage.StaticFilesStorage'
            if DEBUG
            else 'whitenoise.storage.CompressedManifestStaticFilesStorage'
        ),
    },
}

MEDIA_URL = '/media/'
MEDIA_ROOT = Path(os.environ.get('MEDIA_ROOT') or (BASE_DIR / 'media')).resolve()
MEDIA_HOST = os.environ.get('MEDIA_HOST', '').rstrip('/')
MEDIA_HOST_ORIGIN = ''
if MEDIA_HOST:
    try:
        media_host = urlsplit(MEDIA_HOST)
        media_host.port
    except ValueError as exc:
        raise RuntimeError('MEDIA_HOST must be a valid absolute URL') from exc
    allowed_media_schemes = {'https'} | ({'http'} if DEBUG else set())
    if (
        media_host.scheme not in allowed_media_schemes
        or not media_host.hostname
        or media_host.username
        or media_host.password
        or media_host.query
        or media_host.fragment
    ):
        raise RuntimeError('MEDIA_HOST must be an absolute HTTPS URL in production')
    MEDIA_HOST_ORIGIN = '%s://%s' % (media_host.scheme, media_host.netloc)

DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 2000
DATA_UPLOAD_MAX_NUMBER_FILES = 8

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_HTTPONLY = False
CSRF_FAILURE_VIEW = 'core.views.csrf_failure'

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
X_FRAME_OPTIONS = 'DENY'
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin'
SECURE_CROSS_ORIGIN_RESOURCE_POLICY = 'same-origin'
PERMISSIONS_POLICY = 'geolocation=(), microphone=(), camera=(), payment=(), usb=()'

SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
# Kept off: the deployment host may be shared, and preloading a subdomain
# policy affects every other tenant on it.
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_SSL_REDIRECT = not DEBUG
if TRUST_FORWARDED_PROTO:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# 'unsafe-inline' is needed for the small number of style attributes Bootstrap
# components use. Scripts never get it; they use the per-request nonce.
CSP = {
    'default-src': ["'self'"],
    'base-uri': ["'self'"],
    'object-src': ["'none'"],
    'frame-ancestors': ["'none'"],
    'form-action': ["'self'"],
    'script-src': ["'self'", 'https://cdn.jsdelivr.net', 'https://cdnjs.cloudflare.com'],
    'style-src': ["'self'", "'unsafe-inline'", 'https://cdn.jsdelivr.net', 'https://kit.fontawesome.com'],
    'img-src': ["'self'", 'data:', 'blob:', 'https://media.tenor.com', 'https://c.tenor.com'],
    'media-src': ["'self'", 'blob:', 'https://media.tenor.com', 'https://c.tenor.com'],
    'connect-src': ["'self'", 'ws:', 'wss:'],
    'font-src': ["'self'", 'data:', 'https://cdn.jsdelivr.net', 'https://ka-f.fontawesome.com'],
}
CSP['script-src'].append('https://kit.fontawesome.com')
CSP['connect-src'].append('https://ka-f.fontawesome.com')

# Set to 1 to send the policy as report-only while tuning it.
CSP_REPORT_ONLY = env_flag('CSP_REPORT_ONLY', False)

if MEDIA_HOST_ORIGIN:
    CSP['img-src'].append(MEDIA_HOST_ORIGIN)
    CSP['media-src'].append(MEDIA_HOST_ORIGIN)

# Bytes. Upload forms and validators share these limits.
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 4096 * 4096
MAX_IMAGES_PER_POST = 4
MAX_VIDEO_BYTES = 50 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024

EMAIL_BACKEND = os.environ.get(
    'EMAIL_BACKEND',
    'django.core.mail.backends.smtp.EmailBackend'
    if not DEBUG
    else 'django.core.mail.backends.console.EmailBackend',
)
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = env_flag('EMAIL_USE_TLS', True)
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'no-reply@sociasphere.local')

ERROR_REPORTING_WEBHOOK = os.environ.get('ERROR_REPORTING_WEBHOOK', '')

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'plain': {
            'format': '{asctime} {levelname} {name} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'plain',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': os.environ.get('LOG_LEVEL', 'INFO'),
    },
    'loggers': {
        # Django's request logger is turned off by default and is very noisy;
        # core.middleware.RequestTimingMiddleware is what reports timings.
        'django.request': {
            'handlers': ['console'],
            'level': 'ERROR',
            'propagate': False,
        },
        'django.security': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
        'sociasphere': {
            'handlers': ['console'],
            'level': os.environ.get('LOG_LEVEL', 'INFO'),
            'propagate': False,
        },
    },
}
