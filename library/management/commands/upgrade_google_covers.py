"""
Replace low-resolution Google Books cover links with full-size matches.
"""

import json

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from library.covers import GoogleBooksCovers
from library.models import Book


@dataclass(frozen=True)
class CoverUpgrade:
    """
    Record the result of refreshing one low-resolution cover.

    Args:
        book_id: Local catalogue book identifier.
        title: Catalogue title used for the replacement search.
        status: Replacement outcome.
        old_url: Cover URL before the refresh.
        new_url: Verified high-resolution URL, if a replacement was found.

    Returns:
        An immutable cover replacement report row.
    """

    book_id: int
    title: str
    status: str
    old_url: str
    new_url: str


class Command(BaseCommand):
    """
    Upgrade low-resolution Google covers from the preceding quality audit.

    Args:
        No construction parameters.

    Returns:
        A command that writes verified replacements and clears unreplaceable thumbnails.
    """

    help = "Replace audited low-resolution Google Books covers with larger matches."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register an optional maximum number of covers to replace.

        Args:
            parser: Django management command argument parser.

        Returns:
            The parser configured with the optional limit.
        """
        parser.add_argument("--limit", type=int)
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Search audited thumbnails for high-resolution replacements.

        Args:
            args: Unused positional command arguments.
            options: Optional maximum number of audited rows to process.

        Returns:
            Summary counts for replaced and removed thumbnail URLs.
        """
        audit_path = Path("data/cover-quality-report.json")
        if not audit_path.exists():
            raise CommandError("Run audit_cover_quality before replacing existing covers.")
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        unresolved_rows = [row for row in audit if not row["acceptable"]
                           and row["url"].startswith("https://books.google.com/")]
        if options.get("limit"):
            unresolved_rows = unresolved_rows[:options["limit"]]
        provider = GoogleBooksCovers.from_config()
        results = []
        for row in unresolved_rows:
            book = Book.objects.prefetch_related("authors").get(pk=row["book_id"])
            if book.cover_locked or book.cover_url != row["url"]:
                continue
            author = book.authors.first()
            try:
                match = provider.find_cover(book.title, author.name if author else "", book.isbn13)
            except (OSError, ValueError):
                match = None
            old_url = book.cover_url
            if match:
                book.cover_url = match.url
                book.save(update_fields=["cover_url"])
                status = "replaced"
                new_url = match.url
            else:
                book.cover_url = ""
                book.save(update_fields=["cover_url"])
                status = "thumbnail_removed"
                new_url = ""
            results.append(CoverUpgrade(book.id, book.title, status, old_url, new_url))
        report_path = Path("data/google-cover-upgrade-report.json")
        report_path.write_text(json.dumps([asdict(result) for result in results], indent=2), encoding="utf-8")
        replaced = sum(result.status == "replaced" for result in results)
        removed = sum(result.status == "thumbnail_removed" for result in results)
        return f"Replaced {replaced:,} covers and removed {removed:,} small thumbnails. See {report_path}."
