import pytest


@pytest.fixture(autouse=True)
def fast_password_hashing(settings):
    """The real hasher is slow on purpose. That makes the tests slow, and none of them needs it."""
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def no_analyst_password(monkeypatch):
    """A password in the environment or in a local .env file must not change the results."""
    monkeypatch.setenv("ANALYST_PASSWORD", "")
