"""Slow down password guessing: after MAX_FAILURES wrong passwords for a username, that
username is refused (even with the right password) for LOCKOUT_MINUTES."""
from datetime import timedelta

from django.contrib.auth.backends import ModelBackend
from django.utils import timezone

from .models import LoginFailure

MAX_FAILURES = 5
LOCKOUT_MINUTES = 15


def _key(username):
    return (username or '').strip().lower()[:150]


def is_locked(username):
    key = _key(username)
    if not key:
        return False
    since = timezone.now() - timedelta(minutes=LOCKOUT_MINUTES)
    return LoginFailure.objects.filter(username=key, created_at__gte=since).count() >= MAX_FAILURES


class LockoutBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        username = username or kwargs.get('email')
        if username is None or password is None:
            return None
        if is_locked(username):
            return None
        user = super().authenticate(request, username=username, password=password, **kwargs)
        key = _key(username)
        if user is None:
            if key:
                LoginFailure.objects.create(username=key)
                # keep the table small
                LoginFailure.objects.filter(
                    created_at__lt=timezone.now() - timedelta(days=1)).delete()
        else:
            LoginFailure.objects.filter(username=key).delete()
        return user
