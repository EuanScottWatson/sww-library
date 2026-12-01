"""
Define catalogue books, authors, and household reading records.
"""

from django.conf import settings
from django.db import models
from django.urls import reverse


class Author(models.Model):
    """
    Store an author profile and optional biography metadata.

    Args:
        name: Name shown in the catalogue.
        bio: Biography text from a trusted metadata source.
        photo_url: Author portrait selected by the biography provider.
        openlibrary_id: Linked Open Library author identifier.
        birth_date: Birth date text from the source, when known.
        death_date: Death date text from the source, when known.
        wikipedia_url: Optional reference link provided by Open Library.

    Returns:
        An author profile linked to catalogue books.
    """

    name = models.CharField(max_length=200, unique=True)
    bio = models.TextField(blank=True)
    photo_url = models.CharField(max_length=2_000, blank=True)
    openlibrary_id = models.CharField(max_length=32, blank=True, null=True, unique=True)
    birth_date = models.CharField(max_length=80, blank=True)
    death_date = models.CharField(max_length=80, blank=True)
    wikipedia_url = models.URLField(blank=True)

    def __str__(self) -> str:
        """
        Return the author's display name.

        Args:
            No parameters.

        Returns:
            Author name shown in forms and administration.
        """
        return self.name


class Series(models.Model):
    """
    Group books belonging to a named series.

    Args:
        name: Unique series title.

    Returns:
        A series linked to its catalogue books.
    """

    name = models.CharField(max_length=200, unique=True)

    class Meta:
        """
        Set the human readable plural name for series.
        """

        verbose_name_plural = "series"

    def __str__(self) -> str:
        """
        Return the series title.

        Args:
            No parameters.

        Returns:
            Series name shown in forms and administration.
        """
        return self.name


class Book(models.Model):
    """
    Store a book's catalogue data, selected edition, and manual corrections.

    Args:
        goodreads_book_id: Stable source identifier for repeatable imports.
        asin: Amazon identifier retained when an edition has no verified ISBN.
        page_count: Page count from the source or selected edition.
        page_count_override: Optional user supplied correction.
        edition_locked: Whether a person selected this edition manually.
        cover_locked: Whether a person selected the displayed cover manually.
        published_year: Original publication year of the book, not the edition.

    Returns:
        A book whose effective page count honours the correction.
    """

    title = models.CharField(max_length=255)
    subtitle = models.CharField(max_length=255, blank=True)
    authors = models.ManyToManyField(Author, related_name="books")
    series = models.ForeignKey(Series, null=True, blank=True, on_delete=models.SET_NULL, related_name="books")
    series_number = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    isbn13 = models.CharField(max_length=13, blank=True, unique=True, null=True)
    asin = models.CharField(max_length=10, blank=True, db_index=True)
    goodreads_book_id = models.CharField(max_length=32, blank=True, null=True, unique=True)
    openlibrary_work_id = models.CharField(max_length=32, blank=True, db_index=True)
    openlibrary_edition_id = models.CharField(max_length=32, blank=True)
    edition_locked = models.BooleanField(default=False)
    cover_locked = models.BooleanField(default=False)
    publisher = models.CharField(max_length=120, blank=True)
    published_year = models.PositiveIntegerField(null=True, blank=True)
    page_count = models.PositiveIntegerField(null=True, blank=True)
    page_count_override = models.PositiveIntegerField(null=True, blank=True)
    cover_url = models.CharField(blank=True, max_length=2_000)
    synopsis = models.TextField(blank=True)
    metadata_state = models.JSONField(default=dict, blank=True)
    cover_storage = models.JSONField(default=dict, blank=True)

    class Meta:
        """
        Set the default catalogue ordering.
        """

        ordering = ["title"]

    @property
    def effective_page_count(self) -> int | None:
        """
        Return the manually corrected page count when one exists.

        Args:
            No parameters.

        Returns:
            Corrected or source page count, if available.
        """
        return self.page_count_override or self.page_count

    def cover_display_url(self, variant: str = "card") -> str:
        """
        Prefer a preserved variant only while it matches the selected cover.

        Args:
            variant: Card or detail image size.

        Returns:
            Authenticated local image URL, or the selected provider URL.
        """
        state = self.cover_storage
        if state.get("source") == self.cover_url and state.get("digest"):
            return reverse("book_cover", args=[self.pk, variant]) + "?v=" + state["digest"][:16]
        return self.cover_url

    @property
    def cover_card_url(self) -> str:
        """
        Resolve the card-sized version of the selected cover.

        Args:
            No parameters; the cover belongs to this book.

        Returns:
            Card image URL suitable for lists and dashboards.
        """
        return self.cover_display_url("card")

    @property
    def cover_detail_url(self) -> str:
        """
        Resolve the larger version of the selected cover.

        Args:
            No parameters; the cover belongs to this book.

        Returns:
            Detail image URL without upscaling its original resolution.
        """
        return self.cover_display_url("detail")

    def __str__(self) -> str:
        """
        Return the catalogue title.

        Args:
            No parameters.

        Returns:
            Book title shown in forms and administration.
        """
        return self.title


class ReadingRecord(models.Model):
    """
    Store one reader's status, progress, dates, rating, and review for a book.

    Args:
        user: Reader account associated with this reading event.
        book: Catalogue book associated with this reading event.
        status: Want, reading, read, or did not finish status.
        current_page: Last recorded page when available.

    Returns:
        A reading event retained independently of other reads of the same book.
    """

    class Status(models.TextChoices):
        """
        Name the supported reading states.
        """

        WANT = "want", "Want to read"
        READING = "reading", "Currently reading"
        READ = "read", "Read"
        DNF = "dnf", "Did not finish"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reading_records")
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="reading_records")
    source_book_num = models.PositiveIntegerField(null=True, blank=True, unique=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.WANT)
    rating = models.PositiveSmallIntegerField(null=True, blank=True)
    started_on = models.DateField(null=True, blank=True)
    finished_on = models.DateField(null=True, blank=True)
    current_page = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)

    def __str__(self) -> str:
        """
        Name the reader and book for this reading event.

        Args:
            No parameters.

        Returns:
            Human readable reading record label.
        """
        return f"{self.user} — {self.book}"


class Shelf(models.Model):
    """
    Group one reader's books under a name they chose.

    Args:
        user: Account that owns the shelf.
        name: Shelf name copied from Goodreads or entered locally.
        books: Catalogue books placed on this shelf.

    Returns:
        A reusable, per-reader catalogue grouping.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="shelves")
    name = models.CharField(max_length=100)
    books = models.ManyToManyField(Book, related_name="shelves", blank=True)

    class Meta:
        """
        Keep shelf names unique for each reader.
        """

        constraints = [models.UniqueConstraint(fields=["user", "name"], name="unique_reader_shelf")]
        ordering = ["name"]

    def __str__(self) -> str:
        """
        Return the shelf owner's name and its label.

        Args:
            No parameters.

        Returns:
            A readable shelf name for administration.
        """
        return f"{self.user}: {self.name}"
