"""Login, the read-only demo login and the account of the current user. Logout comes from knox."""

from django.contrib.auth import authenticate, get_user_model
from django.utils import timezone
from knox.models import AuthToken
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from .accounts import DEMO
from .serializers import LoginBodySerializer


class LoginThrottle(SimpleRateThrottle):
    """Limits the tries per username. An address could be faked with an X-Forwarded-For header."""

    scope = "login"

    def get_cache_key(self, request, view) -> str:
        body = LoginBodySerializer(data=request.data)
        username = body.validated_data["username"].lower() if body.is_valid() else ""
        return f"login:{username.encode().hex()}"


class DemoLoginThrottle(SimpleRateThrottle):
    """One limit for all visitors together, for the same reason."""

    scope = "demo-login"

    def get_cache_key(self, request, view) -> str:
        return "demo-login"


def _account(user) -> dict:
    membership = getattr(user, "membership", None)
    return {
        "username": user.get_username(),
        "client": membership.client.name if membership else None,
        "can_edit": bool(membership and membership.can_edit),
    }


def _new_session(user) -> Response:
    AuthToken.objects.filter(expiry__lt=timezone.now()).delete()
    _, token = AuthToken.objects.create(user)
    return Response({"token": token, **_account(user)})


class LoginView(APIView):
    """POST {"username", "password"} → {"token", "username", "client", "can_edit"}"""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [LoginThrottle]

    def post(self, request: Request) -> Response:
        body = LoginBodySerializer(data=request.data)
        body.is_valid(raise_exception=True)
        user = authenticate(request, **body.validated_data)
        if user is None:
            return Response({"error": "Wrong username or password."}, status=status.HTTP_401_UNAUTHORIZED)
        return _new_session(user)


class DemoLoginView(APIView):
    """POST → a token for the read-only demo account. It needs no password."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [DemoLoginThrottle]

    def post(self, request: Request) -> Response:
        demo = get_user_model().objects.filter(username=DEMO, is_active=True, membership__can_edit=False).first()
        if demo is None:
            return Response({"error": "This server has no demo account."}, status=status.HTTP_404_NOT_FOUND)
        return _new_session(demo)


class MeView(APIView):
    def get(self, request: Request) -> Response:
        return Response(_account(request.user))
