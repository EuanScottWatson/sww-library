"""
Fill missing covers for Goodreads books that have not been finished.
"""

import json

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand
from django.db.models import Q

from library.cover_backfill import CoverChoice, GoodreadsCoverFinder
from library.covers import GoogleBooksCovers
from library.models import Book, ReadingRecord


class Command(BaseCommand):
    """
Use exact Goodreads ISBN covers for books to read or not finished.

    Args:
        limit: Optional maximum number of empty-cover books to process.
        without_google: Whether to avoid Google Books during rate limits.

    Returns:
        A report of saved covers and still unresolved books.
    """

    help = "Fill missing covers for to-read and did-not-finish books without touching chosen covers."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register a batch limit and optional Google Books bypass.

        Args:
            parser: Django command argument parser.

        Returns:
            Parser accepting a book limit and provider bypass.
        """
        parser.add_argument("--limit", type=int)
        parser.add_argument("--without-google", action="store_true")
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Find covers concurrently and save only still-empty catalogue images.

        Args:
            args: Unused positional Django command arguments.
            options: Optional batch limit and Google Books bypass.

        Returns:
            Counts of new covers and unresolved books with a report path.
        """
        books = Book.objects.filter(
            cover_url="", cover_locked=False, goodreads_book_id__isnull=False,
            reading_records__status__in=(ReadingRecord.Status.WANT, ReadingRecord.Status.DNF),
        ).exclude(
            Q(reading_records__status=ReadingRecord.Status.READ)
            | Q(reading_records__status=ReadingRecord.Status.READING)
        ).prefetch_related("authors").distinct().order_by("id")
        if options["limit"]:
            books = books[:options["limit"]]
        jobs = []
        for book in books:
            author = next(iter(book.authors.all()), None)
            jobs.append((book.id, book.title, author.name if author else "", book.isbn13 or ""))
        try:
            google = GoogleBooksCovers.from_config() if not options["without_google"] else None
        except ValueError:
            google = None
        finder = GoodreadsCoverFinder(google)
        report: list[dict[str, str | int]] = []
        with ThreadPoolExecutor(max_workers=6) as workers:
            futures = {workers.submit(finder.find, title, author, isbn): (book_id, title, isbn)
                       for book_id, title, author, isbn in jobs}
            for future in as_completed(futures):
                book_id, title, isbn = futures[future]
                try:
                    choice: CoverChoice | None = future.result()
                    saved = (Book.objects.filter(pk=book_id, cover_url="", cover_locked=False)
                             .update(cover_url=choice.url)) if choice else 0
                    report.append({"book_id": book_id, "title": title, "isbn13": isbn,
                                   "cover_url": choice.url if saved and choice else "",
                                   "source": choice.source if saved and choice else "",
                                   "width": choice.width if saved and choice else 0,
                                   "height": choice.height if saved and choice else 0})
                except (OSError, ValueError) as exc:
                    report.append({"book_id": book_id, "title": title, "isbn13": isbn,
                                   "error": str(exc)})
                self.stdout.write(f"{len(report):,}/{len(jobs):,}: {title}")
        report.sort(key=lambda item: int(item["book_id"]))
        output = Path("data/unread-cover-report.json")
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        matched = sum(bool(item.get("cover_url")) for item in report)
        return f"Added {matched:,} covers to {len(report):,} unread books; {len(report) - matched:,} remain without a cover. See {output}."
