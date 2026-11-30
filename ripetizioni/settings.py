"""
Django settings for ripetizioni project.
"""

from pathlib import Path
import os
from dotenv import load_dotenv

# Carico le variabili d'ambiente dal file .env per non avere password in chiaro nel codice
load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

# --- SECURITY ---
# Se queste variabili mancano nel .env, os.getenv restituisce None o stringa vuota.
# In produzione è vitale che SECRET_KEY sia complessa e DEBUG sia False.
SECRET_KEY = os.getenv('SECRET_KEY')
DEBUG = os.getenv('DEBUG', 'False') == 'True'

# Domini da cui il sito risponde. Sovrascrivibile da .env con ALLOWED_HOSTS=dominio1,dominio2
ALLOWED_HOSTS = [
    h.strip() for h in
    os.getenv('ALLOWED_HOSTS', 'francescogori03.eu.pythonanywhere.com,localhost,127.0.0.1').split(',')
    if h.strip()
]

# In produzione (DEBUG=False) i cookie di sessione e CSRF viaggiano solo su HTTPS
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'core.apps.CoreConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'ripetizioni.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.context_processors.push',
            ],
        },
    },
]

WSGI_APPLICATION = 'ripetizioni.wsgi.application'


# Database
# Per ora usiamo SQLite che è comodo. Se il carico aumenta, migriamo a PostgreSQL.
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}


# Password validation

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization

LANGUAGE_CODE = 'it-it'
TIME_ZONE = 'Europe/Rome'
USE_I18N = True
USE_TZ = True


# Static files (CSS, JavaScript, Images)
# Quando lanciamo 'collectstatic', Django copia tutto qui.
STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / "static"

# Redirect dopo login/logout
LOGIN_REDIRECT_URL = 'dashboard'
LOGOUT_REDIRECT_URL = 'landing'

# --- EMAIL CONFIGURATION (SMTP Gmail) ---
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = 'smtp.gmail.com'
EMAIL_PORT = 587
EMAIL_USE_TLS = True

# Nota: EMAIL_PASSWORD deve essere una "App Password" di Google, non la password del login.
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_PASSWORD')

DEFAULT_FROM_EMAIL = f'FG Ripetizioni <{EMAIL_HOST_USER}>'
# --- NOTIFICHE PUSH (PWA) ---
# Genera le chiavi con: python manage.py genera_chiavi_vapid
# Se mancano, le notifiche push sono semplicemente disattivate.
VAPID_PUBLIC_KEY = os.getenv('VAPID_PUBLIC_KEY', '')
VAPID_PRIVATE_KEY = os.getenv('VAPID_PRIVATE_KEY', '')
VAPID_ADMIN_EMAIL = os.getenv('VAPID_ADMIN_EMAIL') or EMAIL_HOST_USER or 'admin@example.com'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Django messages → Bootstrap alert classes
from django.contrib.messages import constants as messages
MESSAGE_TAGS = {
    messages.DEBUG: 'secondary',
    messages.INFO: 'info',
    messages.SUCCESS: 'success',
    messages.WARNING: 'warning',
    messages.ERROR: 'danger',
}

# Logging: errori a console, utile per debug email failures
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {'class': 'logging.StreamHandler'},
    },
    'root': {
        'handlers': ['console'],
        'level': 'WARNING',
    },
}
