"""
Expose small provider requests used by Identify and Add book search interfaces.
"""

from dataclasses import replace

from django.core import signing

from django.http import HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET

from .metadata import lookup_isbn_metadata
from .cover_discovery import BookCoverOption
from .models import Book
from .openlibrary import isbn13
from .services.discovery import BookDiscovery


@require_GET
def discover_books(request: HttpRequest) -> JsonResponse:
    """
    Return one source's results without waiting for any other provider.

    Args:
        request: Source, ISBN, title, author, and optional book query parameters.

    Returns:
        JSON containing metadata or independently appendable result fragments.
    """
    source = request.GET.get("source", "")
    identifier = request.GET.get("isbn", "").strip()[:32]
    normalized = isbn13(identifier) if identifier else ""
    if identifier and not normalized:
        return JsonResponse({"error": "Enter a valid ISBN-10 or ISBN-13."}, status=400)
    if source == "metadata":
        try:
            metadata = lookup_isbn_metadata(normalized)
            existing = Book.objects.filter(isbn13=normalized).first()
            return JsonResponse({"fields": metadata.form_values(), "source": "ISBN provider lookup", "existing_book": existing.id if existing else None, "token": signing.dumps({"fields": metadata.form_values(), "sources": metadata.sources}, salt="library.isbn-fill.v1", compress=True)})
        except (OSError, ValueError):
            return JsonResponse({"error": "Book details could not be loaded. You can enter them yourself."}, status=502)
    if source not in BookDiscovery.SOURCES:
        return JsonResponse({"error": "Unknown book source."}, status=400)
    book_id = request.GET.get("book", "")
    book = get_object_or_404(Book, pk=book_id) if book_id.isdigit() else None
    title = request.GET.get("q", book.title if book else "").strip()[:255]
    author = request.GET.get("author", "").strip()[:200]
    if not title and not normalized:
        return JsonResponse({"error": "Enter an ISBN or book title."}, status=400)
    result = BookDiscovery().search(source, normalized, title, author, book.openlibrary_edition_id if book else "")
    if book and book.cover_url:
        result.covers = [replace(option, display_url=book.cover_card_url) if option.url == book.cover_url else option for option in result.covers]
    if source == "publishers" and book and book.cover_url and all(option.url != book.cover_url for option in result.covers):
        result.covers.append(BookCoverOption(book.cover_url, book.title, "Current catalogue cover", book.isbn13 or "", book.cover_card_url))
    context = {"book": book, "cover_options": result.covers, "choices": result.editions, "requested_isbn": normalized, "query": title}
    response = JsonResponse({
        "covers": render_to_string("library/partials/cover_options.html", context, request=request),
        "editions": render_to_string("library/partials/edition_results.html", context, request=request) if book else "",
        "error": result.error,
        "count": len(result.covers),
    })
    response["Cache-Control"] = "no-store"
    return response
