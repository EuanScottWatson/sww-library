"""
Check existing catalogue cover files against the minimum display dimensions.
"""

import json

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand
from django.db.models import Q

from library.covers import remote_image_dimensions
from library.models import Book


@dataclass(frozen=True)
class CoverQuality:
    """
    Record whether one current cover meets the library's size threshold.

    Args:
        book_id: Local catalogue book identifier.
        title: Book title shown in the library.
        url: Current cover URL.
        width: Image width in pixels, when available.
        height: Image height in pixels, when available.
        acceptable: True when the linked image is at least 700 by 1,050 pixels.

    Returns:
        An immutable cover-quality audit row.
    """

    book_id: int
    title: str
    url: str
    width: int | None
    height: int | None
    acceptable: bool


class Command(BaseCommand):
    """
    Audit linked covers without changing any catalogue records.

    Args:
        No construction parameters.

    Returns:
        A command that writes image quality results to a JSON report.
    """

    help = "Audit current book cover sizes without changing the catalogue."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register an optional maximum number of cover URLs to inspect.

        Args:
            parser: Django management command argument parser.

        Returns:
            The parser configured with the optional limit.
        """
        parser.add_argument("--limit", type=int)
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Inspect current cover dimensions and write an audit report.

        Args:
            args: Unused positional command arguments.
            options: Optional maximum number of cover URLs to inspect.

        Returns:
            Summary counts for the audit.
        """
        books = Book.objects.filter(
            Q(cover_url__startswith="https://books.google.com/")
            | Q(cover_url__startswith="https://ik.imagekit.io/")
        ).order_by("id")
        if options.get("limit"):
            books = books[:options["limit"]]
        results = []
        for book in books:
            dimensions = remote_image_dimensions(book.cover_url)
            width, height = dimensions if dimensions else (None, None)
            acceptable = bool(width and width >= 700 and height and height >= 1_050)
            results.append(CoverQuality(book.id, book.title, book.cover_url, width, height, acceptable))
        report_path = Path("data/cover-quality-report.json")
        report_path.write_text(json.dumps([asdict(result) for result in results], indent=2), encoding="utf-8")
        accepted = sum(result.acceptable for result in results)
        return f"{accepted:,} of {len(results):,} covers meet the size requirement; see {report_path}."
