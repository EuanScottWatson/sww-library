"""
Find missing book covers without changing ISBNs or reading records.
"""

import json

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand

from library.covers import GoogleBooksCovers, find_work_cover
from library.models import Book
from library.services.catalogue import CatalogueMetadata


class Command(BaseCommand):
    """
    Add a matching cover to books whose catalogue entry has no image.

    Args:
        No construction parameters.

    Returns:
        A command that records cover matches and unresolved books.
    """

    help = "Fill empty cover URLs from matching Google Books volumes or Open Library works."

    def add_arguments(self, parser: Any) -> Any:
        """
        Select the cover provider and an optional batch size.

        Args:
            parser: Django command argument parser.

        Returns:
            Parser configured with provider and limit options.
        """
        parser.add_argument("--provider", choices=("google", "openlibrary"), default="google")
        parser.add_argument("--limit", type=int)
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Search missing covers through the selected provider and save a report.

        Args:
            args: Unused positional arguments.
            options: Selected provider and optional maximum number of books.

        Returns:
            A printed summary and JSON report of the cover search.
        """
        books = Book.objects.filter(cover_url="").prefetch_related("authors").order_by("id")
        if options["limit"]:
            books = books[:options["limit"]]
        google = GoogleBooksCovers.from_config() if options["provider"] == "google" else None
        report = []
        for book in books:
            if CatalogueMetadata.is_locked(book, "cover_url"):
                continue
            authors = list(book.authors.all())
            author = authors[0].name if authors else ""
            try:
                match = (google.find_cover(book.title, author, book.isbn13) if google
                         else find_work_cover(book.title, author, book.openlibrary_work_id))
                if match:
                    book.cover_url = match.url
                    CatalogueMetadata.mark(book, ["cover_url"], f"{options['provider']} · cover lookup")
                    book.save(update_fields=["cover_url", "metadata_state"])
                report.append({"book_id": book.id, "title": book.title,
                               "cover_url": match.url if match else "", "source": match.source if match else "",
                               "work_id": match.work_id if match else ""})
            except (OSError, ValueError) as exc:
                report.append({"book_id": book.id, "title": book.title, "error": str(exc)})
            self.stdout.write(f"{len(report):,}: {book.title} — {'cover' if book.cover_url else 'missing'}")
        output = Path("data/cover-report.json")
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        matched = sum(bool(item.get("cover_url")) for item in report)
        return f"Added {matched:,} covers to {len(report):,} books. See {output}."
