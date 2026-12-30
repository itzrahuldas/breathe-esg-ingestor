"""The accounts of the sample data, and the reset that both seed commands share."""

from decouple import config
from django.contrib.auth import get_user_model
from knox.models import AuthToken

from .models import ActivityRow, AuditLog, Client, Membership, RawUpload

ANALYST, DEMO = "analyst", "demo"
PUBLISHED_PASSWORD = "demo1234"  # earlier versions gave it to the analyst and printed it in the README


def ensure_accounts(client: Client):
    """Create or update the two accounts of the sample client. Returns the analyst.

    analyst  may change data. The password comes from ANALYST_PASSWORD. Without it, nobody can log in
             as analyst until someone sets one: python manage.py changepassword analyst
    demo     may only look around. It has no password, POST /api/demo-login/ opens it.
    """
    analyst = _account(ANALYST, client, can_edit=True)
    password = config("ANALYST_PASSWORD", default="")
    if password:
        if not analyst.check_password(password):
            analyst.set_password(password)
            AuthToken.objects.filter(user=analyst).delete()
    elif not analyst.password or analyst.check_password(PUBLISHED_PASSWORD):
        analyst.set_unusable_password()
        AuthToken.objects.filter(user=analyst).delete()
    analyst.is_staff = analyst.is_superuser = False
    analyst.save()

    demo = _account(DEMO, client, can_edit=False)
    demo.set_unusable_password()
    demo.save()
    return analyst


def _account(username: str, client: Client, can_edit: bool):
    user, _ = get_user_model().objects.get_or_create(username=username)
    Membership.objects.update_or_create(user=user, defaults={"client": client, "can_edit": can_edit})
    return user


def delete_client(slug: str) -> None:
    """Delete one client with all its data. Other clients are not touched."""
    for model in (AuditLog, ActivityRow, RawUpload):  # in this order, because each refers to the next
        model.objects.filter(client__slug=slug).delete()
    Client.objects.filter(slug=slug).delete()
