"""
Replace matching Open Library cover links with exact ISBN Google images.
"""

import json

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand

from library.covers import GoogleBooksCovers
from library.models import Book


@dataclass(frozen=True)
class PaperbackCoverUpgrade:
    """
    Record whether one exact-paperback cover image was replaced.

    Args:
        book_id: Local catalogue book identifier.
        title: Catalogue book title.
        replaced: True when Google supplied an image for the exact ISBN.
        isbn13: Paperback ISBN that was required to match the volume.

    Returns:
        An immutable paperback cover upgrade result.
    """

    book_id: int
    title: str
    replaced: bool
    isbn13: str


class Command(BaseCommand):
    """
    Prefer a verified Google image for a known paperback ISBN.

    Args:
        No construction parameters.

    Returns:
        A command that updates only matching cover URLs and writes a report.
    """

    help = "Try a full-size Google image for books with an Open Library cover and known paperback ISBN."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register an optional maximum number of books to search.

        Args:
            parser: Django management command argument parser.

        Returns:
            The parser configured with a search limit.
        """
        parser.add_argument("--limit", type=int)
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Search exact ISBNs and replace only covers with large image files.

        Args:
            args: Unused positional command arguments.
            options: Optional maximum number of books to search.

        Returns:
            Summary counts for replacements and searched editions.
        """
        books = Book.objects.filter(
            cover_url__startswith="https://covers.openlibrary.org/", isbn13__isnull=False
        ).exclude(isbn13="").exclude(cover_locked=True).prefetch_related("authors").order_by("id")
        if options.get("limit"):
            books = books[:options["limit"]]
        provider = GoogleBooksCovers.from_config()
        results = []
        for book in books:
            author = book.authors.first()
            try:
                match = provider.find_cover(book.title, author.name if author else "", book.isbn13,
                                            strict_isbn=True)
            except (OSError, ValueError):
                match = None
            if match:
                book.cover_url = match.url
                book.save(update_fields=["cover_url"])
            results.append(PaperbackCoverUpgrade(book.id, book.title, bool(match), book.isbn13))
        report_path = Path("data/paperback-cover-upgrade-report.json")
        report_path.write_text(json.dumps([asdict(result) for result in results], indent=2), encoding="utf-8")
        replaced = sum(result.replaced for result in results)
        return f"Replaced {replaced:,} of {len(results):,} covers with exact ISBN images. See {report_path}."
