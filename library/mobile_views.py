"""
Provide read-only catalogue data for the iPhone application.
"""

from collections.abc import Callable
from functools import wraps

from django.conf import settings
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.http import require_GET

from .models import Author, Book
from .profiles import selected_user


def mobile_access(view: Callable[[HttpRequest], HttpResponse]) -> Callable[[HttpRequest], HttpResponse]:
    """
    Return an explicit authentication error instead of an HTML login redirect.
    """

    @wraps(view)
    def wrapped(request: HttpRequest) -> HttpResponse:
        """
        Enforce the same sign-in policy as the website.
        """
        if settings.REQUIRE_LOGIN and not request.user.is_authenticated:
            return JsonResponse({"error": "Sign in to continue."}, status=401)
        return view(request)

    return wrapped


@require_GET
@mobile_access
def mobile_catalogue(request: HttpRequest) -> HttpResponse:
    """
    Return the selected reader's books and the available household profiles.
    """
    user, users = selected_user(request)
    books = (
        Book.objects.filter(Q(reading_records__user=user) | Q(shelves__user=user)).distinct()
        if user
        else Book.objects.none()
    )
    books = books.prefetch_related("authors").order_by("title", "id")
    return JsonResponse(
        {
            "profile": user.pk if user else None,
            "profiles": [{"id": item.pk, "name": item.first_name or item.username} for item in users],
            "books": [
                {
                    "id": book.pk,
                    "title": book.title,
                    "authors": ", ".join(author.name for author in book.authors.all()),
                    "cover": book.cover_card_url,
                    "isbn": book.isbn13 or "",
                    "asin": book.asin,
                }
                for book in books
            ],
        }
    )


@require_GET
@mobile_access
def mobile_authors(request: HttpRequest) -> HttpResponse:
    """
    Return authors with books in the shared catalogue.
    """
    authors = (
        Author.objects.annotate(book_count=Count("books", distinct=True))
        .filter(book_count__gt=0)
        .order_by("name", "id")
    )
    return JsonResponse(
        {"authors": [{"id": author.pk, "name": author.name, "book_count": author.book_count} for author in authors]}
    )
