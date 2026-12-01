"""
Render metadata previews and serve privately stored selected cover variants.
"""

import re

from django.contrib import messages
from django.db import IntegrityError
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, HttpResponseNotModified
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET

from .metadata import lookup_isbn_metadata
from .models import Book
from .services.catalogue import CatalogueMetadata
from .services.cover_storage import CoverStorage


def metadata_review(request: HttpRequest, book_id: int) -> HttpResponse:
    """
    Preview provider values and apply only fields explicitly selected by a reader.

    Args:
        request: GET for the review page/results or POST with a signed preview.
        book_id: Shared catalogue book being reviewed.

    Returns:
        Immediate review shell, comparison fragment, or redirect after saving.
    """
    book = get_object_or_404(Book.objects.prefetch_related("authors"), pk=book_id)
    if request.method == "POST":
        try:
            CatalogueMetadata.apply(book.pk, request.POST.get("preview_token", ""), request.POST.getlist("fields"))
            messages.success(request, "Selected metadata changes saved.")
            return redirect("book_detail", book_id=book.pk)
        except (ValueError, IntegrityError) as exc:
            messages.error(request, str(exc) if isinstance(exc, ValueError) else "That ISBN already belongs to another catalogue book.")
            return redirect("metadata_review", book_id=book.pk)
    if request.GET.get("lookup") != "1":
        return render(request, "library/metadata_review.html", {"book": book})
    try:
        metadata = lookup_isbn_metadata(request.GET.get("isbn", book.isbn13 or ""))
        rows, token = CatalogueMetadata.preview(book, metadata)
        return render(request, "library/partials/metadata_preview.html", {"book": book, "rows": rows, "token": token})
    except (OSError, ValueError):
        return HttpResponse("Book details could not be loaded. You can still edit every field manually.", status=502, content_type="text/plain")


@require_GET
def book_cover(request: HttpRequest, book_id: int, variant: str) -> HttpResponse:
    """
    Serve a saved cover size without exposing the persistent data directory.

    Args:
        request: Authenticated image request.
        book_id: Catalogue book whose selected cover should be shown.
        variant: Card or detail display size.

    Returns:
        Private cached WebP image, or a 404 when no matching image is stored.
    """
    book = get_object_or_404(Book, pk=book_id)
    state = book.cover_storage
    digest = state.get("digest", "")
    if variant not in ("card", "detail") or not re.fullmatch(r"[a-f0-9]{64}", digest) or state.get("source") != book.cover_url:
        raise Http404("Stored cover not available.")
    etag = f'"{digest}-{variant}"'
    if request.headers.get("If-None-Match") == etag:
        response = HttpResponseNotModified()
        response["Cache-Control"] = "private, max-age=86400"
        response["ETag"] = etag
        return response
    path = CoverStorage.directory() / f"{digest}.{variant}.webp"
    try:
        response = FileResponse(path.open("rb"), content_type="image/webp")
    except FileNotFoundError as exc:
        raise Http404("Stored cover file not available.") from exc
    response["Cache-Control"] = "private, max-age=86400"
    response["ETag"] = etag
    return response
