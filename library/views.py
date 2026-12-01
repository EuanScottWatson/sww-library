"""
Render the dashboard, catalogue, reading forms, and explicit edition selections.
"""

from collections import Counter
from calendar import month_abbr
from dataclasses import dataclass
from datetime import date
from urllib.error import URLError

from django.core import signing
from django.contrib import messages
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Max, OuterRef, Q, Subquery
from django.db.models import Case, Exists, IntegerField, Value, When
from django.db.models.functions import Coalesce
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .author_registry import AuthorRegistry
from .forms import BookCreateForm, BookDetailsForm, ReadingRecordForm
from .covers import is_supported_cover_url
from .metadata import BookMetadata, lookup_isbn_metadata
from .models import Author, Book, ReadingRecord, Shelf
from .profiles import selected_user, editing_user
from .services.reading import ReadingMetrics
from .services.catalogue import CatalogueMetadata
from .openlibrary import edition_details, edition_isbn, edition_summary, is_paperback, isbn13, work_id


@dataclass(frozen=True)
class ProfileReadingTotals:
    """
    Summarise completed reading activity for one household profile.

    Args:
        profile: Household account represented by the summary.
        finished_reads: Number of completed reading records, including rereads.
        pages: Pages credited across those completed reading records.

    Returns:
        Immutable per-profile totals for the dashboard household summary.
    """

    profile: User
    finished_reads: int
    pages: int


def dashboard(request: HttpRequest) -> HttpResponse:
    """
    Summarise reading activity for the selected profile and year.

    Args:
        request: HTTP request with optional user and year parameters.

    Returns:
        Rendered dashboard page.
    """
    user, users = selected_user(request)
    records = ReadingRecord.objects.select_related("book").prefetch_related("book__shelves", "book__authors").filter(user=user)
    read = list(records.filter(status=ReadingRecord.Status.READ))
    current = records.filter(status=ReadingRecord.Status.READING).order_by("-started_on", "book__title")
    finished = [record for record in read if record.finished_on is not None]
    years = sorted({record.finished_on.year for record in finished}, reverse=True)
    try:
        selected_year = int(request.GET.get("year", years[0] if years else 0))
    except ValueError:
        selected_year = years[0] if years else 0
    year_records = [record for record in finished if record.finished_on.year == selected_year]
    pages_read = sum(ReadingMetrics.pages(record) for record in read)
    months = Counter(record.finished_on.month for record in year_records)
    chart = [{"label": month_abbr[month], "value": months[month]} for month in range(1, 13) if months[month]]
    max_value = max((item["value"] for item in chart), default=1)
    household_records = ReadingRecord.objects.filter(status=ReadingRecord.Status.READ).select_related("user", "book")
    totals_by_user: dict[int, list[int]] = {reader.id: [0, 0] for reader in users}
    for record in household_records:
        totals_by_user[record.user_id][0] += 1
        totals_by_user[record.user_id][1] += (
            ReadingMetrics.pages(record)
        )
    profile_totals = [
        ProfileReadingTotals(reader, *totals_by_user[reader.id])
        for reader in users
    ]
    household_read = sum(item.finished_reads for item in profile_totals)
    household_pages = sum(item.pages for item in profile_totals)
    context = {
        "profile": user, "profiles": users, "read_count": len(read), "current": current,
        "want_count": records.filter(status=ReadingRecord.Status.WANT).count(), "pages_read": pages_read,
        "average_rating": ReadingMetrics.average(read),
        "reading_shelves": Shelf.objects.filter(user=user).annotate(book_count=Count("books", distinct=True)).order_by("-book_count", "name")[:4] if user else [],
        "chart": chart, "max_value": max_value, "years": years, "selected_year": selected_year,
        "recent": sorted(read, key=lambda record: record.finished_on or date.min, reverse=True)[:4],
        "household_read": household_read, "household_pages": household_pages,
        "profile_totals": profile_totals,
    }
    return render(request, "library/dashboard.html", context)


@dataclass(frozen=True)
class LibraryBookEntry:
    """
    Hold one book and the selected reader's progress for a library row.

    Args:
        book: Catalogue book with its effective page count and rating annotation.
        status: Reading status selected for this book and reader.
        status_label: Human-readable reading status for the row.
        page_count: Effective total page count, when known.
        progress_percent: Completed percentage, or None when it cannot be calculated.
        progress_pages: Page progress description shown under the book details.
        rating: Latest rating from the selected reader, when available.
        read_count: Number of completed reading records for this reader.

    Returns:
        A display-ready library row without modifying catalogue records.
    """

    book: Book
    status: str
    status_label: str
    page_count: int | None
    progress_percent: int | None
    progress_pages: str
    rating: int | None
    read_count: int


def book_list(request: HttpRequest) -> HttpResponse:
    """
    Browse only books connected to the selected reader's records or shelves.

    Args:
        request: HTTP request with optional search and filter parameters.

    Returns:
        Rendered catalogue page.
    """
    user, users = selected_user(request)
    query = request.GET.get("q", "").strip()
    author_id = request.GET.get("author", "")
    shelf_id = request.GET.get("shelf", "")
    sort = request.GET.get("sort", "latest")
    books = Book.objects.prefetch_related("authors", "shelves")
    if user:
        profile_records = ReadingRecord.objects.filter(book=OuterRef("pk"), user=user)
        profile_shelves = Shelf.objects.filter(books=OuterRef("pk"), user=user)
        books = books.annotate(
            has_profile_record=Exists(profile_records),
            has_profile_shelf=Exists(profile_shelves),
        ).filter(Q(has_profile_record=True) | Q(has_profile_shelf=True))
    else:
        books = books.none()
    if query:
        books = books.filter(Q(title__icontains=query) | Q(authors__name__icontains=query)
                             | Q(isbn13__icontains=query) | Q(asin__icontains=query)).distinct()
    if author_id.isdigit():
        books = books.filter(authors__id=author_id)
    if shelf_id.isdigit() and user:
        books = books.filter(shelves__id=shelf_id, shelves__user=user)
    if user:
        latest = ReadingRecord.objects.filter(book=OuterRef("pk"), user=user, rating__isnull=False, status__in=(ReadingRecord.Status.READ, ReadingRecord.Status.DNF)).order_by("-finished_on", "-id")
        selected_reading = ReadingRecord.objects.filter(book=OuterRef("pk"), user=user).order_by(
            Case(When(status=ReadingRecord.Status.READING, then=Value(0)),
                 default=Value(1), output_field=IntegerField()), "-id"
        )
        in_progress = ReadingRecord.objects.filter(
            book=OuterRef("pk"), user=user, status=ReadingRecord.Status.READING
        ).order_by("-started_on", "-id")
        books = books.annotate(
            my_rating=Subquery(latest.values("rating")[:1]),
            latest_finished=Max("reading_records__finished_on", filter=Q(reading_records__user=user, reading_records__status=ReadingRecord.Status.READ)),
            read_count=Count("reading_records", filter=Q(reading_records__user=user, reading_records__status=ReadingRecord.Status.READ), distinct=True),
            current_reading=Exists(in_progress),
            current_started=Subquery(in_progress.values("started_on")[:1]),
            selected_status=Subquery(selected_reading.values("status")[:1]),
            selected_current_page=Subquery(selected_reading.values("current_page")[:1]),
        )
        authors = Author.objects.filter(books__reading_records__user=user, books__reading_records__status=ReadingRecord.Status.READ).annotate(
            read_count=Count("books", filter=Q(books__reading_records__user=user, books__reading_records__status=ReadingRecord.Status.READ), distinct=True)
        ).filter(read_count__gte=2).order_by("-read_count", "name")
        shelves = Shelf.objects.filter(user=user).annotate(
            book_count=Count("books", distinct=True),
            read_count=Count("books", filter=Q(books__reading_records__user=user, books__reading_records__status=ReadingRecord.Status.READ), distinct=True),
        ).order_by("name")
    else:
        authors, shelves = [], []
        selected_reading = ReadingRecord.objects.filter(book=OuterRef("pk")).order_by(
            Case(When(status=ReadingRecord.Status.READING, then=Value(0)),
                 default=Value(1), output_field=IntegerField()), "-id"
        )
        in_progress = ReadingRecord.objects.filter(
            book=OuterRef("pk"), status=ReadingRecord.Status.READING
        ).order_by("-started_on", "-id")
        books = books.annotate(
            latest_finished=Max("reading_records__finished_on", filter=Q(reading_records__status=ReadingRecord.Status.READ)),
            read_count=Count("reading_records", filter=Q(reading_records__status=ReadingRecord.Status.READ), distinct=True),
            current_reading=Exists(in_progress),
            current_started=Subquery(in_progress.values("started_on")[:1]),
            selected_status=Subquery(selected_reading.values("status")[:1]),
            selected_current_page=Subquery(selected_reading.values("current_page")[:1]),
        )
    first_author = Author.objects.filter(books=OuterRef("pk")).order_by("name").values("name")[:1]
    books = books.annotate(author_sort=Subquery(first_author), effective_pages=Coalesce("page_count_override", "page_count"))
    books = books.annotate(reading_order=Case(
        When(current_reading=True, then=Value(0)),
        When(latest_finished__isnull=False, then=Value(1)),
        default=Value(2),
        output_field=IntegerField(),
    ))
    sort_orders = {
        "latest": ("reading_order", F("current_started").desc(nulls_last=True),
                   F("latest_finished").desc(nulls_last=True), "title"),
        "oldest": ("reading_order", F("current_started").asc(nulls_last=True),
                   F("latest_finished").asc(nulls_last=True), "title"),
        "title": ("title",),
        "title_desc": ("-title",),
        "author": (F("author_sort").asc(nulls_last=True), "title"),
        "author_desc": (F("author_sort").desc(nulls_last=True), "title"),
        "rating": (F("my_rating").desc(nulls_last=True), "title"),
        "rating_asc": (F("my_rating").asc(nulls_last=True), "title"),
        "published": (F("published_year").desc(nulls_last=True), "title"),
        "published_asc": (F("published_year").asc(nulls_last=True), "title"),
        "pages": (F("effective_pages").desc(nulls_last=True), "title"),
        "pages_asc": (F("effective_pages").asc(nulls_last=True), "title"),
    }
    if not user and sort.startswith("rating"):
        sort = "latest"
    if sort not in sort_orders:
        sort = "latest"
    books = books.order_by(*sort_orders[sort])
    entries: list[LibraryBookEntry] = []
    for book in books:
        page_count = book.effective_pages
        status = book.selected_status or ReadingRecord.Status.WANT
        current_page = book.selected_current_page or 0
        progress_percent = ReadingMetrics.progress_values(status, current_page, page_count)
        if status == ReadingRecord.Status.READ:
            progress_pages = f"{page_count:,} of {page_count:,} pages" if page_count else "Read"
            status_label = "Read"
        elif status == ReadingRecord.Status.READING:
            progress_pages = (f"{current_page:,} of {page_count:,} pages" if page_count
                              else f"{current_page:,} pages recorded")
            status_label = "In progress"
        else:
            progress_pages = (f"{current_page:,} of {page_count:,} pages" if status == ReadingRecord.Status.DNF and page_count
                              else f"0 of {page_count:,} pages" if page_count else "Not started")
            status_label = "Did not finish" if status == ReadingRecord.Status.DNF else "Want to read"
        entries.append(LibraryBookEntry(
            book=book,
            status=status,
            status_label=status_label,
            page_count=page_count,
            progress_percent=progress_percent,
            progress_pages=progress_pages,
            rating=getattr(book, "my_rating", None),
            read_count=book.read_count,
        ))
    sort_options = (("latest", "Latest read"), ("oldest", "First read"), ("title", "Title A–Z"),
                    ("title_desc", "Title Z–A"), ("author", "Author A–Z"), ("author_desc", "Author Z–A"),
                    ("rating", "Rating high to low"), ("rating_asc", "Rating low to high"),
                    ("published", "Publication year: newest"), ("published_asc", "Publication year: oldest"),
                    ("pages", "Most pages"), ("pages_asc", "Fewest pages"))
    return render(request, "library/book_list.html", {"books": entries, "query": query, "profile": user, "profiles": users,
                                                       "authors_read_again": authors, "shelves": shelves,
                                                       "selected_author": author_id,
                                                       "selected_shelf": shelf_id,
                                                       "sort": sort, "sort_options": sort_options})


def book_detail(request: HttpRequest, book_id: int) -> HttpResponse:
    """
    Display one book and its household reading events.

    Args:
        request: HTTP request.
        book_id: Catalogue book identifier.

    Returns:
        Rendered book detail page.
    """
    book = get_object_or_404(Book.objects.prefetch_related("authors", "reading_records__user"), pk=book_id)
    user, _ = selected_user(request)
    shelves = list(Shelf.objects.filter(user=user)) if user else []
    selected_shelf_ids = set(book.shelves.filter(user=user).values_list("id", flat=True))
    return render(request, "library/book_detail.html", {"book": book, "profile": user,
                                                         "shelves": shelves, "selected_shelf_ids": selected_shelf_ids})


def book_edit(request: HttpRequest, book_id: int) -> HttpResponse:
    """
    Edit shared catalogue details while keeping reader records unchanged.

    Args:
        request: HTTP request with edited book fields on POST.
        book_id: Catalogue book identifier.

    Returns:
        The edit form or a redirect to the updated book detail page.
    """
    book = get_object_or_404(Book.objects.prefetch_related("authors"), pk=book_id)
    user, _ = selected_user(request)
    form = BookDetailsForm(request.POST if request.method == "POST" else None, instance=book)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Book details updated.")
        detail_url = reverse("book_detail", args=[book.id])
        return redirect(f"{detail_url}?user={user.id}" if user else detail_url)
    return render(request, "library/book_edit.html", {"book": book, "form": form, "profile": user})


@require_POST
def book_shelves(request: HttpRequest, book_id: int) -> HttpResponse:
    """
    Save one reader's shelf membership for a catalogue book.

    Args:
        request: POST with checked shelf identifiers and optional new shelf name.
        book_id: Catalogue book whose shelves are being changed.

    Returns:
        Redirect to the book details after saving memberships.
    """
    book = get_object_or_404(Book, pk=book_id)
    user = editing_user(request)
    if user is None:
        messages.error(request, "Choose a reading profile first.")
        return redirect("book_detail", book_id=book.id)
    selected = {int(value) for value in request.POST.getlist("shelves") if value.isdigit()}
    new_name = request.POST.get("new_shelf", "").strip()
    if len(new_name) > 100:
        messages.error(request, "Shelf names must be at most 100 characters.")
        return redirect("book_detail", book_id=book.id)
    with transaction.atomic():
        if new_name:
            shelf, _ = Shelf.objects.get_or_create(user=user, name=new_name)
            selected.add(shelf.id)
        for shelf in Shelf.objects.filter(user=user):
            if shelf.id in selected:
                shelf.books.add(book)
            else:
                shelf.books.remove(book)
    messages.success(request, "Shelves updated.")
    return redirect(f"{reverse('book_detail', args=[book.id])}?user={user.id}")


@require_POST
def refresh_book_metadata(request: HttpRequest, book_id: int) -> HttpResponse:
    """
    Open a reviewable metadata comparison instead of silently applying changes.

    Args:
        request: Existing refresh action request.
        book_id: Catalogue book to review.

    Returns:
        Redirect to the explicit metadata review page.
    """
    get_object_or_404(Book, pk=book_id)
    return redirect("metadata_review", book_id=book_id)


def book_create(request: HttpRequest) -> HttpResponse:
    """
    Add a book and its first reading record for the signed-in profile.

    Args:
        request: HTTP GET for the form or POST with book and reading details.

    Returns:
        The new book detail page or a form with validation errors.
    """
    authenticated_reader = request.user if request.user.is_authenticated else None
    profile = authenticated_reader or selected_user(request)[0]
    entered_isbn = (request.POST.get("isbn", "") if request.method == "POST" else request.GET.get("isbn", "")).strip()
    metadata: BookMetadata | None = None
    lookup_error = ""
    reject_format = False
    needs_lookup = request.method == "POST" and not all(
        request.POST.get(field, "").strip() for field in ("title", "author")
    )
    if entered_isbn and needs_lookup:
        try:
            metadata = lookup_isbn_metadata(entered_isbn)
        except ValueError as exc:
            lookup_error = str(exc)
            reject_format = "non-paperback" in lookup_error
        except (URLError, OSError) as exc:
            lookup_error = f"ISBN lookup did not return book details: {exc}. You can enter them yourself."
    payload = request.POST.copy() if request.method == "POST" else None
    if payload is not None and metadata:
        for field, value in metadata.form_values().items():
            if not payload.get(field) and value is not None:
                payload[field] = value
    initial = metadata.form_values() if metadata else {"isbn": entered_isbn}
    book_form = BookCreateForm(payload, initial=initial)
    if request.method == "POST" and reject_format:
        book_form.add_error("isbn", lookup_error)
    if request.method == "POST" and book_form.is_valid():
        selected_cover = book_form.cleaned_data.get("cover_url", "")
        if selected_cover and not is_supported_cover_url(selected_cover):
            book_form.add_error("cover_url", "Choose a cover from the images shown above.")
    total_pages = book_form.cleaned_data.get("page_count") if request.method == "POST" else initial.get("page_count")
    reading_form = ReadingRecordForm(request.POST or None, initial={"user": profile, "status": ReadingRecord.Status.WANT},
                                    total_pages=total_pages)
    if authenticated_reader:
        reading_form.fields["user"].queryset = User.objects.filter(pk=authenticated_reader.pk)
        reading_form.fields["user"].disabled = True
    existing_book = None
    if request.method == "POST" and book_form.is_valid() and reading_form.is_valid():
        details = book_form.cleaned_data
        if details["isbn"]:
            existing_book = Book.objects.filter(isbn13=details["isbn"]).first()
        if existing_book is None:
            existing_book = Book.objects.filter(title__iexact=details["title"],
                                                authors__name__iexact=details["author"]).first()
        if existing_book:
            book_form.add_error("title", "This book is already in the library. Add a reading record to the existing entry.")
        else:
            with transaction.atomic():
                book = Book.objects.create(title=details["title"].strip(), subtitle=details["subtitle"].strip(),
                                           isbn13=details["isbn"] or None,
                                           page_count=details["page_count"], published_year=details["published_year"],
                                           publisher=details["publisher"], cover_url=details["cover_url"],
                                           cover_locked=bool(details["cover_url"]),
                                           synopsis=details["synopsis"],
                                           openlibrary_work_id=metadata.work_id if metadata else "",
                                           openlibrary_edition_id=metadata.edition_id if metadata else "",
                                           edition_locked=bool(metadata and metadata.edition_id))
                book.authors.add(AuthorRegistry().get_or_create(details["author"]))
                try:
                    lookup = signing.loads(details.get("lookup_token", ""), salt="library.isbn-fill.v1", max_age=3600)
                except signing.BadSignature:
                    lookup = {"fields": {}, "sources": {}}
                field_names = {"title": "title", "subtitle": "subtitle", "author_names": "author", "isbn13": "isbn", "publisher": "publisher", "published_year": "published_year", "synopsis": "synopsis", "page_count": "page_count"}
                for name, form_name in field_names.items():
                    from_lookup = details.get(form_name) == lookup["fields"].get(form_name) and bool(details.get(form_name))
                    CatalogueMetadata.mark(book, [name], lookup["sources"].get(name, "ISBN provider lookup") if from_lookup else "Manual entry", locked=not from_lookup or name == "page_count")
                if book.cover_url:
                    CatalogueMetadata.mark(book, ["cover_url"], "Manual cover selection", locked=True)
                book.save(update_fields=["metadata_state"])

                record = reading_form.save(commit=False)
                record.book = book
                record.user = authenticated_reader or reading_form.cleaned_data["user"]
                record.save()
            messages.success(request, "Book added.")
            return redirect("book_detail", book_id=book.id)
    cover_options = []
    return render(request, "library/book_create.html", {"book_form": book_form,
                                                         "reading_form": reading_form, "existing_book": existing_book,
                                                         "metadata": metadata, "lookup_error": lookup_error,
                                                         "entered_isbn": entered_isbn, "profile": profile,
                                                         "cover_options": cover_options})


def reading_add(request: HttpRequest, book_id: int) -> HttpResponse:
    """
    Add a new reading record to a book already in the catalogue.

    Args:
        request: HTTP GET for the form or POST with reading details.
        book_id: Catalogue book identifier.

    Returns:
        Reading form or a redirect to the book after saving.
    """
    book = get_object_or_404(Book, pk=book_id)
    authenticated_reader = request.user if request.user.is_authenticated else None
    profile = authenticated_reader or selected_user(request)[0]
    form = ReadingRecordForm(request.POST or None, initial={"user": profile, "status": ReadingRecord.Status.WANT},
                             total_pages=book.effective_page_count)
    if authenticated_reader:
        form.fields["user"].queryset = User.objects.filter(pk=authenticated_reader.pk)
        form.fields["user"].disabled = True
    if request.method == "POST" and form.is_valid():
        record = form.save(commit=False)
        record.book = book
        record.user = authenticated_reader or form.cleaned_data["user"]
        record.save()
        messages.success(request, "Reading record added.")
        detail_url = reverse("book_detail", args=[book.id])
        return redirect(f"{detail_url}?user={profile.id}" if profile else detail_url)
    return render(request, "library/reading_form.html", {"form": form, "book": book,
                                                          "profile": profile, "editing": False})


def reading_edit(request: HttpRequest, record_id: int) -> HttpResponse:
    """
    Update a read or finish it today using the book's recorded page count.

    Args:
        request: HTTP GET for the form or POST with updated details or finish_now.
        record_id: Reading record identifier.

    Returns:
        Reading form or a redirect to its book after saving.
    """
    records = ReadingRecord.objects.select_related("book", "user")
    if request.user.is_authenticated:
        records = records.filter(user=request.user)
    record = get_object_or_404(records, pk=record_id)
    payload = request.POST.copy() if request.method == "POST" else None
    finish_now = bool(payload and payload.get("finish_now") == "1")
    if finish_now:
        payload["status"] = ReadingRecord.Status.READ
        payload["finished_on"] = timezone.localdate().strftime("%d/%m/%Y")
        if record.book.effective_page_count is not None:
            payload["current_page"] = str(record.book.effective_page_count)
    form = ReadingRecordForm(payload, instance=record)
    form.fields["user"].disabled = True
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Book marked as read." if finish_now else "Reading updated.")
        return redirect("book_detail", book_id=record.book_id)
    return render(request, "library/reading_form.html", {"form": form, "book": record.book,
                                                         "record": record, "editing": True})


def parse_page_count(value: str) -> int | None:
    """
    Parse a manually entered page count and reject invalid values.

    Args:
        value: Form field containing an optional positive page count.

    Returns:
        A positive page count or None when the field is blank.
    """
    cleaned = value.strip().replace(",", "")
    if not cleaned:
        return None
    if not cleaned.isdecimal() or not 0 < int(cleaned) <= 1_000_000:
        raise ValueError("Enter a page count between 1 and 1,000,000.")
    return int(cleaned)


@require_POST
def book_pages(request: HttpRequest, book_id: int) -> HttpResponse:
    """
    Save or clear a manual page count for one catalogue book.

    Args:
        request: HTTP POST containing a page_count field.
        book_id: Catalogue book identifier.

    Returns:
        Redirect to the book detail page with a status message.
    """
    book = get_object_or_404(Book, pk=book_id)
    try:
        book.page_count_override = parse_page_count(request.POST.get("page_count", ""))
        CatalogueMetadata.mark(book, ["page_count_override"], "Manual page correction", locked=True)
        book.save(update_fields=["page_count_override", "metadata_state"])
        messages.success(request, "Page count updated.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("book_detail", book_id=book.id)


def book_identify(request: HttpRequest, book_id: int) -> HttpResponse:
    """
    Render the Identify shell, load provider results, or apply a selection.

    Args:
        request: HTTP GET for the immediate shell or lookup results, or POST with a selection.
        book_id: Catalogue book identifier.

    Returns:
        Immediate page, asynchronous HTML results, or a redirect after saving.
    """
    book = get_object_or_404(Book, pk=book_id)
    if request.method == "POST":
        if request.POST.get("provider") == "cover_selection":
            selected_cover = request.POST.get("cover_url", "")
            if selected_cover and (is_supported_cover_url(selected_cover) or selected_cover == book.cover_url):
                book.cover_url = selected_cover
                book.cover_locked = True
                CatalogueMetadata.mark(book, ["cover_url"], "Manual cover selection", locked=True)
                book.save(update_fields=["cover_url", "cover_locked", "metadata_state"])
                messages.success(request, "Cover updated. The ISBN, edition, and page count were left as they were.")
            else:
                messages.error(request, "Choose one of the displayed cover images.")
            return redirect("book_detail", book_id=book.id)
        identifier = request.POST.get("work_id", "")
        edition_id = request.POST.get("edition_id", "")
        if not (edition_id.startswith("OL") and edition_id.endswith("M")):
            messages.error(request, "Choose an edition from the list.")
            return redirect("book_identify", book_id=book.id)
        try:
            edition = edition_details(edition_id)
            confirmed_isbn = isbn13(request.POST.get("requested_isbn"))
            confirmed_unknown = (not edition.get("physical_format")
                                 and request.POST.get("confirm_paperback") == "on"
                                 and confirmed_isbn is not None
                                 and confirmed_isbn == edition_isbn(edition))
            if not is_paperback(edition) and not confirmed_unknown:
                messages.error(request, "Only paperback editions can be selected. Confirm the binding if the record does not list it.")
                return redirect("book_identify", book_id=book.id)
            linked_works = [work_id(item.get("key")) for item in edition.get("works", [])]
            identifier = (identifier or linked_works[0]) if linked_works else ""
            if linked_works and identifier not in linked_works:
                messages.error(request, "That edition does not belong to the selected work.")
                return redirect("book_identify", book_id=book.id)
            summary = edition_summary(edition)
            selected_cover = request.POST.get("cover_url", "").strip()
            if selected_cover and not is_supported_cover_url(selected_cover):
                raise ValueError("Choose a cover from the selected edition row.")
            if summary.isbn13 and Book.objects.filter(isbn13=summary.isbn13).exclude(pk=book.id).exists():
                messages.error(request, "That ISBN is already assigned to another book in the catalogue.")
                return redirect("book_identify", book_id=book.id)
            book.title = summary.title or book.title
            book.isbn13 = summary.isbn13
            book.openlibrary_work_id = identifier
            book.openlibrary_edition_id = edition_id
            book.edition_locked = True
            book.publisher = summary.publisher
            if selected_cover:
                book.cover_url = selected_cover
                book.cover_locked = True
            elif edition.get("covers"):
                book.cover_url = summary.cover_url
                book.cover_locked = True
            if book.page_count is None:
                book.page_count = summary.pages
            if request.POST.get("page_count", "").strip():
                book.page_count_override = parse_page_count(request.POST["page_count"])
            CatalogueMetadata.mark(book, ["title", "isbn13", "publisher"], "Open Library · manually selected edition", locked=True)
            if selected_cover or edition.get("covers"):
                CatalogueMetadata.mark(book, ["cover_url"], "Manual edition cover selection", locked=True)
            if request.POST.get("page_count", "").strip():
                CatalogueMetadata.mark(book, ["page_count_override"], "Manual page correction", locked=True)
            book.save()
            if selected_cover or edition.get("covers"):
                messages.success(request, "Edition and its displayed cover updated. Your recorded page count was kept.")
            else:
                messages.success(request, "Edition updated. No cover was supplied, so the existing cover was kept.")
            return redirect("book_detail", book_id=book.id)
        except (URLError, ValueError, IntegrityError, OSError) as exc:
            messages.error(request, f"Open Library could not update this edition: {exc}")
            return redirect("book_identify", book_id=book.id)

    query = request.GET.get("q", book.title).strip()
    requested_isbn = request.GET.get("isbn", "").strip()
    if not requested_isbn and "q" not in request.GET and "author" not in request.GET:
        requested_isbn = book.isbn13 or ""
    author = book.authors.first()
    author_query = request.GET.get("author", author.name if author else "").strip()
    if request.method == "GET":
        return render(request, "library/identify.html", {
            "book": book,
            "query": query,
            "requested_isbn": requested_isbn,
            "author_query": author_query,
        })
    return redirect("book_identify", book_id=book.id)
