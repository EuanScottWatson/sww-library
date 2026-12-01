"""
Render household statistics using the shared reading metrics and timeline rules.
"""

from collections import Counter, defaultdict
from calendar import month_abbr
from dataclasses import dataclass, field
from datetime import date

from django.db.models import Case, F, IntegerField, Value, When
from django.db.models.functions import Coalesce
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone

from .models import Author, ReadingRecord, Shelf
from .profiles import selected_user
from .services.reading import ReadingMetrics
from .services.timeline import build_reading_timeline


@dataclass(frozen=True)
class ReadingHistoryRow:
    """
    Hold the display fields for one household reading history row.

    Args:
        reader: First name or account name of the reader.
        book_id: Catalogue identifier used to link to the book detail page.
        reader_id: Account identifier used to preserve the reader selection.
        ongoing: Whether the session is currently being read.
        start_date: Recorded start date, or the finished date when start is unknown.
        finish_date: Recorded finish date; ongoing sessions have no finish date.
        title: Book title from the catalogue.
        authors: Author profiles linked from this history row.
        published_year: Book publication year, when known.
        pages_read: Pages recorded as read for this history entry.
        total_pages: Effective book page count, when known.
        progress_percent: Completion percentage, or None when the total is unknown.
        rating: Reader's rating out of ten, when available.
        review: Reader's written notes for this entry.

    Returns:
        An immutable, display-ready reading history row.
    """

    book_id: int
    reader_id: int
    reader: str
    ongoing: bool
    start_date: date | None
    finish_date: date | None
    title: str
    authors: list[Author]
    published_year: int | None
    pages_read: int
    total_pages: int | None
    progress_percent: int | None
    rating: int | None
    review: str




@dataclass(frozen=True)
class AuthorRatingBreakdown:
    """
    Hold the selected reader's average rating for an author.

    Args:
        id: Database identifier used to filter reading history.
        name: Author's catalogue name.
        average: Mean rating across the author's distinct rated books.
        count: Number of distinct rated books by this author.

    Returns:
        An immutable author row for the ratings chart.
    """

    id: int
    name: str
    average: float
    count: int


@dataclass(frozen=True)
class ShelfBreakdown:
    """
    Summarise one selected reader's reading activity on a personal shelf.

    Args:
        id: Database identifier used to filter reading history.
        name: Shelf label chosen by the reader.
        reads: Number of completed reading records, including rereads.
        books: Number of distinct catalogue books on the shelf.
        pages: Total page count across completed reading records.
        average: Mean latest rating across distinct rated books, when present.

    Returns:
        An immutable shelf row for the statistics page.
    """

    id: int
    name: str
    reads: int
    books: int
    pages: int
    average: float | None


@dataclass
class ShelfReadAccumulator:
    """
    Collect read counts, pages, distinct books, and ratings for one shelf.

    Args:
        shelf: Reader-owned shelf being summarised.
        read_count: Completed read sessions accumulated so far.
        page_count: Pages recorded across those sessions.
        book_ids: Distinct catalogue books read from this shelf.
        rated_records: Rated sessions used for the latest rating per book.

    Returns:
        A mutable accumulator that can produce a display summary.
    """

    shelf: Shelf
    read_count: int = 0
    page_count: int = 0
    book_ids: set[int] = field(default_factory=set)
    rated_records: list[ReadingRecord] = field(default_factory=list)

    def add_read(self, record: ReadingRecord, pages: int) -> "ShelfReadAccumulator":
        """
        Add one completed reading record to this shelf's totals.

        Args:
            record: Completed reading session linked to a book on the shelf.
            pages: Page count credited to this session.

        Returns:
            This accumulator after including the supplied read.
        """
        self.read_count += 1
        self.page_count += pages
        self.book_ids.add(record.book_id)
        if record.rating:
            self.rated_records.append(record)
        return self

    def summary(self) -> ShelfBreakdown:
        """
        Convert accumulated shelf activity into a display-ready value.

        Args:
            No parameters; values come from this accumulator.

        Returns:
            Immutable shelf totals with an optional average rating.
        """
        average = ReadingMetrics.average(self.rated_records)
        return ShelfBreakdown(
            id=self.shelf.id,
            name=self.shelf.name,
            reads=self.read_count,
            books=len(self.book_ids),
            pages=self.page_count,
            average=average,
        )


def stats(request: HttpRequest) -> HttpResponse:
    """
    Build monthly, yearly, author, and page statistics.

    Args:
        request: HTTP request with optional user and year parameters.

    Returns:
        Rendered statistics page.
    """
    user, users = selected_user(request)
    records = list(ReadingRecord.objects.select_related("book").prefetch_related("book__authors", "book__shelves").filter(user=user, status=ReadingRecord.Status.READ).order_by("finished_on", "source_book_num", "id"))
    years = sorted({record.finished_on.year for record in records if record.finished_on}, reverse=True)
    try:
        selected_year = int(request.GET.get("year", years[0] if years else 0))
    except ValueError:
        selected_year = years[0] if years else 0
    year_records = [record for record in records if record.finished_on and record.finished_on.year == selected_year]
    monthly_books = Counter(record.finished_on.month for record in year_records)
    monthly_pages = Counter()
    yearly_books, yearly_pages = Counter(), Counter()
    author_ratings: dict[int, dict[int, int]] = defaultdict(dict)
    authors_by_id: dict[int, Author] = {}
    shelf_totals: dict[int, ShelfReadAccumulator] = {}
    cumulative_source = defaultdict(lambda: [0] * 12)
    pages_by_book = []
    latest_ratings = ReadingMetrics.latest_ratings(records)
    for record in records:
        pages = ReadingMetrics.pages(record)
        year = record.finished_on.year if record.finished_on else None
        if record.finished_on:
            month = record.finished_on.month
            monthly_pages[month] += pages if year == selected_year else 0
            yearly_books[year] += 1
            yearly_pages[year] += pages
            cumulative_source[year][month - 1] += pages
        pages_by_book.append({"book_id": record.book_id,
                              "title": record.book.title,
                              "authors": list(record.book.authors.all()),
                              "pages": pages, "year": year})
        for author in record.book.authors.all():
            authors_by_id[author.id] = author
            if record.book_id in latest_ratings:
                author_ratings[author.id][record.book_id] = latest_ratings[record.book_id]
        for shelf in record.book.shelves.all():
            if shelf.user_id == record.user_id:
                shelf_totals.setdefault(shelf.id, ShelfReadAccumulator(shelf)).add_read(record, pages)
    months = [{"number": month, "label": month_abbr[month], "books": monthly_books[month], "pages": monthly_pages[month]} for month in range(1, 13)]
    annual = [{"year": year, "books": yearly_books[year], "pages": yearly_pages[year]} for year in sorted(yearly_books)]
    rating_authors = sorted((AuthorRatingBreakdown(
        id=author_id,
        name=authors_by_id[author_id].name,
        average=ReadingMetrics.average_values(ratings.values()),
        count=len(ratings),
    ) for author_id, ratings in author_ratings.items() if len(ratings) >= 3),
        key=lambda item: (-item.average, item.name.casefold()))
    shelf_breakdown = sorted((totals.summary() for totals in shelf_totals.values()),
        key=lambda item: (-item.reads, -item.books, item.name.casefold()))
    cumulative_lines = []
    current_date = timezone.localdate()
    for year in sorted(cumulative_source):
        monthly_values = cumulative_source[year]
        data_months = [month for month, pages in enumerate(monthly_values, start=1) if pages > 0]
        if not data_months:
            continue
        running = 0
        values = []
        for pages in monthly_values:
            running += pages
            values.append(running)
        cumulative_lines.append({
            "year": year,
            "values": values,
            "monthly": monthly_values,
            "start_month": data_months[0],
            "end_month": current_date.month if year == current_date.year else 12,
        })
    drill_year_value = request.GET.get("drill_year", "")
    drill_month_value = request.GET.get("drill_month", "")
    drill_author_value = request.GET.get("drill_author", "")
    drill_shelf_value = request.GET.get("drill_shelf", "")
    drill_year = int(drill_year_value) if drill_year_value.isdigit() else None
    drill_month = int(drill_month_value) if drill_month_value.isdigit() else None
    drill_author_id = int(drill_author_value) if drill_author_value.isdigit() else None
    drill_shelf_id = int(drill_shelf_value) if drill_shelf_value.isdigit() else None
    if drill_year not in years:
        drill_year = None
        drill_month = None
    if drill_month is None or not 1 <= drill_month <= 12:
        drill_month = None
    if drill_author_id not in authors_by_id:
        drill_author_id = None
    if drill_shelf_id not in shelf_totals:
        drill_shelf_id = None
    has_drilldown = any((drill_year, drill_author_id, drill_shelf_id))
    history_query = (
        ReadingRecord.objects.select_related("book", "user")
        .prefetch_related("book__authors")
        .filter(user=user, status__in=(ReadingRecord.Status.READ, ReadingRecord.Status.READING))
        .annotate(
            activity_date=Coalesce("finished_on", "started_on"),
            ongoing_first=Case(
                When(status=ReadingRecord.Status.READING, then=Value(0)),
                default=Value(1), output_field=IntegerField(),
            ),
        )
        .order_by("ongoing_first", F("activity_date").desc(nulls_last=True), "-id")
    )
    timeline_records = list(history_query)
    if has_drilldown:
        history_query = history_query.filter(status=ReadingRecord.Status.READ)
        if drill_year:
            history_query = history_query.filter(finished_on__year=drill_year)
        if drill_month:
            history_query = history_query.filter(finished_on__month=drill_month)
        if drill_author_id:
            history_query = history_query.filter(book__authors__id=drill_author_id)
        if drill_shelf_id:
            history_query = history_query.filter(book__shelves__id=drill_shelf_id, book__shelves__user=user)
        history_query = history_query.distinct()
    history_records = list(history_query) if has_drilldown else timeline_records
    reading_history: list[ReadingHistoryRow] = []
    for record in history_records:
        total_pages = record.book.effective_page_count
        pages_read = ReadingMetrics.pages(record)
        progress_percent = ReadingMetrics.progress(record)
        reading_history.append(ReadingHistoryRow(
            book_id=record.book_id,
            reader_id=record.user_id,
            reader=record.user.first_name or record.user.username,
            ongoing=record.status == ReadingRecord.Status.READING,
            start_date=record.started_on or record.finished_on,
            finish_date=None if record.status == ReadingRecord.Status.READING else record.finished_on or record.started_on,
            title=record.book.title,
            authors=list(record.book.authors.all()),
            published_year=record.book.published_year,
            pages_read=pages_read,
            total_pages=total_pages,
            progress_percent=progress_percent,
            rating=record.rating,
            review=record.notes.strip(),
        ))
    filter_parts = []
    if drill_year:
        filter_parts.append(str(drill_year))
    if drill_month:
        filter_parts.append(month_abbr[drill_month])
    if drill_author_id:
        filter_parts.append(authors_by_id[drill_author_id].name)
    if drill_shelf_id:
        filter_parts.append(shelf_totals[drill_shelf_id].shelf.name)
    if has_drilldown and user:
        filter_parts.append(user.first_name or user.username)
    history_scope = " · ".join(part for part in filter_parts if part)
    context = {
        "profile": user, "profiles": users, "years": years, "selected_year": selected_year,
        "months": months, "max_month_books": max(1, *(item["books"] for item in months)), "max_month_pages": max(1, *(item["pages"] for item in months)),
        "annual": annual, "max_year_books": max(1, *(item["books"] for item in annual)), "max_year_pages": max(1, *(item["pages"] for item in annual)),
        "rating_authors": rating_authors, "max_author_rating": 10, "pages_by_book": pages_by_book, "max_book_pages": max((item["pages"] for item in pages_by_book), default=1),
        "shelf_breakdown": shelf_breakdown, "max_shelf_reads": max((item.reads for item in shelf_breakdown), default=1),
        "cumulative_lines": cumulative_lines, "total_books": len(records), "total_pages": sum(item["pages"] for item in pages_by_book),
        "longest_reads": sorted({item["book_id"]: item for item in pages_by_book}.values(), key=lambda item: item["pages"], reverse=True)[:12],
        "reading_history": reading_history,
        "history_scope": history_scope, "history_filtered": has_drilldown,
        "history_count": len(reading_history), "history_pages": sum(row.pages_read for row in reading_history),
        "drill_year": drill_year, "drill_month": drill_month,
        "drill_author_id": drill_author_id, "drill_shelf_id": drill_shelf_id,
        "timeline": build_reading_timeline(timeline_records),
    }
    return render(request, "library/stats.html", context)


