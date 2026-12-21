"""Minimal Django settings for the Atlas tasks fixture."""

DEBUG = False

INSTALLED_APPS = [
    "django.contrib.auth",
    "rest_framework",
    "tasks",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]

ROOT_URLCONF = "config.urls"
