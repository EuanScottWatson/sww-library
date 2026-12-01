"""
Render author profiles and directory cards and refresh biographical information.
"""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date

from django.contrib import messages
from django.db.models import Count, F
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .author_metadata import WikipediaAuthorLookup
from .author_registry import openlibrary_id_is_available
from .models import Author, Book, ReadingRecord
from .openlibrary import find_author_summary
from .profiles import selected_user
from .services.reading import ReadingMetrics


@dataclass(frozen=True)
class AuthorReadBook:
    """
    Summarise one book's read history for an author profile.

    Args:
        book: Catalogue book linked to the author.
        read_count: Number of completed reading records, including rereads.
        pages_read: Pages credited across the completed reads.
        latest_read: Most recent recorded finish date.
        rating: Latest available rating out of ten.

    Returns:
        An immutable per-book reading summary for the author page.
    """

    book: Book
    read_count: int
    pages_read: int
    latest_read: date | None
    rating: int | None


@dataclass(frozen=True)
class AuthorStatusBook:
    """
    Hold progress and dates for a book in a non-completed author section.

    Args:
        book: Catalogue book linked to the author.
        current_page: Latest page recorded, or zero when not started.
        total_pages: Effective page count, when known.
        progress_percent: Completion percentage, or None without page data.
        started_on: Recorded start date, when available.
        finished_on: Recorded finish date, when available.

    Returns:
        An immutable author book entry for a want, reading, or DNF section.
    """

    book: Book
    current_page: int
    total_pages: int | None
    progress_percent: int | None
    started_on: date | None
    finished_on: date | None


def author_detail(request: HttpRequest, author_id: int) -> HttpResponse:
    """
    Display one author's biography and books grouped by reading status.

    Args:
        request: HTTP request.
        author_id: Local author profile identifier.

    Returns:
        Rendered author page.
    """
    author = get_object_or_404(Author, pk=author_id)
    user, users = selected_user(request)
    records = ReadingRecord.objects.filter(
        book__authors=author,
        user=user,
    ).select_related("book").prefetch_related("book__authors").order_by(
        F("finished_on").desc(nulls_last=True), "-id"
    )
    summaries: dict[int, AuthorReadBook] = {}
    records = list(records)
    latest_ratings = ReadingMetrics.latest_ratings(record for record in records if record.status == ReadingRecord.Status.READ)
    status_books: dict[str, dict[int, AuthorStatusBook]] = {
        ReadingRecord.Status.READING: {},
        ReadingRecord.Status.WANT: {},
        ReadingRecord.Status.DNF: {},
    }
    for record in records:
        if record.status != ReadingRecord.Status.READ:
            total_pages = record.book.effective_page_count
            current_page = record.current_page or 0
            progress_percent = ReadingMetrics.progress(record)
            status_books[record.status].setdefault(record.book_id, AuthorStatusBook(
                book=record.book,
                current_page=current_page,
                total_pages=total_pages,
                progress_percent=progress_percent,
                started_on=record.started_on,
                finished_on=record.finished_on,
            ))
            continue
        summary = summaries.get(record.book_id)
        pages = ReadingMetrics.pages(record)
        summaries[record.book_id] = AuthorReadBook(
            book=record.book,
            read_count=(summary.read_count if summary else 0) + 1,
            pages_read=(summary.pages_read if summary else 0) + pages,
            latest_read=summary.latest_read if summary else record.finished_on,
            rating=summary.rating if summary else record.rating,
        )
    books = [replace(summary, rating=latest_ratings.get(summary.book.id))
             for summary in summaries.values()]
    books.sort(key=lambda item: (item.latest_read or date.min, item.book.title.casefold()), reverse=True)
    sorted_status_books: dict[str, list[AuthorStatusBook]] = {
        status: sorted(
            entries.values(),
            key=lambda item: (item.started_on or date.min, item.book.title.casefold()),
            reverse=True,
        )
        for status, entries in status_books.items()
    }
    context = {
        "author": author,
        "profile": user,
        "profiles": users,
        "books": books,
        "currently_reading": sorted_status_books[ReadingRecord.Status.READING],
        "want_to_read": sorted_status_books[ReadingRecord.Status.WANT],
        "did_not_finish": sorted_status_books[ReadingRecord.Status.DNF],
        "books_read": len(summaries),
        "read_count": sum(record.status == ReadingRecord.Status.READ for record in records),
        "total_pages": sum(book.pages_read for book in books),
        "average_rating": ReadingMetrics.average(record for record in records if record.status == ReadingRecord.Status.READ),
    }
    return render(request, "library/author_detail.html", context)


@dataclass
class AuthorDirectoryAccumulator:
    """
    Collect one reader's totals for an author directory card.

    Args:
        read_book_ids: Unique completed book identifiers for the author.
        want_book_ids: Unique books marked want to read.
        reading_book_ids: Unique books currently being read.
        dnf_book_ids: Unique books marked did not finish.
        read_sessions: Number of completed reading records for the author.
        pages_read: Pages credited across those completed reading records.

    Returns:
        A mutable accumulator for one author card's reading totals.
    """

    read_book_ids: set[int] = field(default_factory=set)
    want_book_ids: set[int] = field(default_factory=set)
    reading_book_ids: set[int] = field(default_factory=set)
    dnf_book_ids: set[int] = field(default_factory=set)
    read_sessions: int = 0
    pages_read: int = 0


@dataclass(frozen=True)
class AuthorDirectoryEntry:
    """
    Hold the catalogue and reading totals shown on an author card.

    Args:
        author: Author profile with optional portrait and life dates.
        catalogue_books: Distinct books by this author in the shared catalogue.
        books_read: Distinct books completed by the selected reader.
        want_to_read: Distinct books marked want to read by the selected reader.
        currently_reading: Distinct books being read by the selected reader.
        did_not_finish: Distinct books marked did not finish by the selected reader.
        read_sessions: Completed reads by the selected reader, including rereads.
        pages_read: Pages credited across the selected reader's completed reads.

    Returns:
        An immutable author directory card.
    """

    author: Author
    catalogue_books: int
    books_read: int
    want_to_read: int
    currently_reading: int
    did_not_finish: int
    read_sessions: int
    pages_read: int


def author_list(request: HttpRequest) -> HttpResponse:
    """
    Browse catalogue authors with portraits and reader-specific totals.

    Args:
        request: HTTP request with optional reader, search, and sort parameters.

    Returns:
        Rendered author directory page.
    """
    user, users = selected_user(request)
    query = request.GET.get("q", "").strip()
    sort = request.GET.get("sort", "name")
    sort_options = (
        ("name", "Author name"),
        ("books", "Books read"),
        ("sessions", "Reading sessions"),
        ("pages", "Pages read"),
    )
    if sort not in {value for value, label in sort_options}:
        sort = "name"

    totals: dict[int, AuthorDirectoryAccumulator] = defaultdict(AuthorDirectoryAccumulator)
    records = ReadingRecord.objects.filter(user=user).select_related("book").prefetch_related("book__authors")
    for record in records:
        for author in record.book.authors.all():
            entry = totals[author.id]
            if record.status == ReadingRecord.Status.READ:
                pages = ReadingMetrics.pages(record)
                entry.read_book_ids.add(record.book_id)
                entry.read_sessions += 1
                entry.pages_read += pages
            elif record.status == ReadingRecord.Status.WANT:
                entry.want_book_ids.add(record.book_id)
            elif record.status == ReadingRecord.Status.READING:
                entry.reading_book_ids.add(record.book_id)
            elif record.status == ReadingRecord.Status.DNF:
                entry.dnf_book_ids.add(record.book_id)

    authors = Author.objects.annotate(
        catalogue_books=Count("books", distinct=True),
    ).filter(catalogue_books__gt=0).order_by("name")
    entries = [
        AuthorDirectoryEntry(
            author=author,
            catalogue_books=author.catalogue_books,
            books_read=len(totals[author.id].read_book_ids),
            want_to_read=len(totals[author.id].want_book_ids),
            currently_reading=len(totals[author.id].reading_book_ids),
            did_not_finish=len(totals[author.id].dnf_book_ids),
            read_sessions=totals[author.id].read_sessions,
            pages_read=totals[author.id].pages_read,
        )
        for author in authors
        if not query or query.casefold() in author.name.casefold()
    ]
    sort_keys = {
        "name": lambda entry: (entry.author.name.casefold(),),
        "books": lambda entry: (-entry.books_read, entry.author.name.casefold()),
        "sessions": lambda entry: (-entry.read_sessions, entry.author.name.casefold()),
        "pages": lambda entry: (-entry.pages_read, entry.author.name.casefold()),
    }
    entries.sort(key=sort_keys[sort])
    context = {
        "profile": user,
        "profiles": users,
        "authors": entries,
        "query": query,
        "sort": sort,
        "sort_options": sort_options,
    }
    return render(request, "library/author_list.html", context)


@require_POST
def refresh_author_biography(request: HttpRequest, author_id: int) -> HttpResponse:
    """
    Fetch and save an exact-match Wikipedia biography for one author.

    Args:
        request: HTTP POST requesting a biography refresh.
        author_id: Local author profile identifier.

    Returns:
        Redirect to the author profile with a result message.
    """
    author = get_object_or_404(Author, pk=author_id)
    user, _ = selected_user(request)
    try:
        summary = find_author_summary(author.name)
    except (OSError, ValueError):
        summary = None
    try:
        biography = WikipediaAuthorLookup().find_biography(author.name)
    except (OSError, ValueError):
        biography = None
    update_fields = []
    if summary:
        if not author.openlibrary_id and openlibrary_id_is_available(author, summary.id):
            author.openlibrary_id = summary.id
            update_fields.append("openlibrary_id")
        for field_name in ("bio", "birth_date", "death_date", "wikipedia_url", "photo_url"):
            if not getattr(author, field_name) and getattr(summary, field_name):
                setattr(author, field_name, getattr(summary, field_name))
                update_fields.append(field_name)
    if biography:
        if not author.bio:
            author.bio = biography.text
            update_fields.append("bio")
        if not author.wikipedia_url:
            author.wikipedia_url = biography.url
            update_fields.append("wikipedia_url")
        photo_url = biography.photo_url or biography.wikidata_photo_url
        if not author.photo_url and photo_url:
            author.photo_url = photo_url
            update_fields.append("photo_url")
        if not author.birth_date and biography.birth_date:
            author.birth_date = biography.birth_date
            update_fields.append("birth_date")
        if not author.death_date and biography.death_date:
            author.death_date = biography.death_date
            update_fields.append("death_date")
    if update_fields:
        author.save(update_fields=list(dict.fromkeys(update_fields)))
        messages.success(request, "Author information updated from Open Library and Wikipedia.")
    else:
        messages.info(request, "No matching author metadata or portrait was found.")
    profile_url = reverse("author_detail", args=[author.id])
    return redirect(f"{profile_url}?user={user.id}" if user else profile_url)


