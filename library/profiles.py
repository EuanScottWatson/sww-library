"""
Resolve household browsing profiles separately from owners of personal edits.
"""

from django.contrib.auth.models import User
from django.db.models.query import QuerySet
from django.http import HttpRequest


def selected_user(request: HttpRequest) -> tuple[User | None, QuerySet[User]]:
    """
    Choose the requested reading profile or the first available profile.

    Args:
        request: HTTP request with an optional user query parameter.

    Returns:
        Selected user and all available users.
    """
    users = User.objects.order_by("first_name", "username")
    requested = request.GET.get("user")
    selected = users.filter(pk=requested).first() if requested and requested.isdigit() else None
    active_user = request.user if request.user.is_authenticated else None
    return selected or active_user or users.first(), users


def editing_user(request: HttpRequest) -> User | None:
    """
    Resolve the owner of personal edits independently of browsing filters.

    Args:
        request: Request whose authenticated account owns the change.

    Returns:
        Signed-in reader, or the selected development profile without sign-in.
    """
    return request.user if request.user.is_authenticated else selected_user(request)[0]


