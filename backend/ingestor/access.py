"""Who may see and change what.

Every user belongs to one client through a Membership. The client is always taken from the
logged-in user, never from the request.
"""

from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request

from .models import Client


class ClientMember(BasePermission):
    """The default for every view: read with a membership, change data only with can_edit."""

    message = "Your account may not do this."

    def has_permission(self, request, view) -> bool:
        membership = getattr(request.user, "membership", None)
        return membership is not None and (request.method in SAFE_METHODS or membership.can_edit)


def client_of(request: Request) -> Client:
    """The client of the logged-in user.

    A request may still carry a client_id. Any other value than the user's own client is refused, with
    the same answer whether that client exists or not.
    """
    client = request.user.membership.client
    for source in (request.query_params, request.POST):
        if source.get("client_id") not in (None, "", str(client.pk)):
            raise PermissionDenied("You have no access to this client.")
    return client
