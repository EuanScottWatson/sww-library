"""
Replace edition publication years with original years from a Goodreads export.
"""

from pathlib import Path
from typing import Any

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from library.goodreads_import import GoodreadsImporter, read_csv
from library.models import Book


class Command(BaseCommand):
    """
    Backfill catalogue years using Goodreads' original-publication field.

    Args:
        No construction parameters.

    Returns:
        A command that previews or updates matched catalogue publication years.
    """

    help = "Backfill first-publication years from a Goodreads library export."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register the Goodreads export, reader, and apply options.

        Args:
            parser: Django management command argument parser.

        Returns:
            The configured argument parser.
        """
        parser.add_argument("csv_path", type=Path)
        parser.add_argument("--user", default="euan")
        parser.add_argument("--apply", action="store_true")
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Preview or save Goodreads original publication years for matched books.

        Args:
            args: Unused positional management command values.
            options: Goodreads CSV path, reader account, and apply flag.

        Returns:
            A summary of matched books and records without source matches.
        """
        try:
            user = User.objects.get(username=options["user"])
            rows = read_csv(options["csv_path"])
        except User.DoesNotExist as error:
            raise CommandError(f"Reader {options['user']} does not exist.") from error
        except (OSError, ValueError, KeyError) as error:
            raise CommandError(f"Could not read Goodreads export: {error}") from error

        importer = GoodreadsImporter(user, rows, {})
        updates = {}
        unmatched_rows = []
        for row in rows:
            book, reason = importer.match(row)
            if book is None:
                unmatched_rows.append(row.title)
                continue
            importer.matched_ids.add(book.id)
            updates[book.id] = (book, row.published_year, reason)

        for book, first_year, reason in updates.values():
            self.stdout.write(
                f"{book.title}: {book.published_year or 'unknown'} → "
                f"{first_year or 'unknown'} ({reason})"
            )

        unmatched_books = Book.objects.exclude(id__in=updates).order_by("title")
        if options["apply"]:
            changed = 0
            for book, first_year, _ in updates.values():
                if book.published_year != first_year:
                    book.published_year = first_year
                    book.save(update_fields=["published_year"])
                    changed += 1
            self.stdout.write(self.style.SUCCESS(
                f"Updated first-publication years for {changed:,} books from Goodreads."
            ))
        else:
            self.stdout.write(self.style.WARNING(
                f"Preview only: {len(updates):,} books matched. Run with --apply to save."
            ))

        for title in unmatched_rows:
            self.stdout.write(f"Goodreads row not matched to the catalogue: {title}")
        for book in unmatched_books:
            self.stdout.write(f"Catalogue book not in this Goodreads export: {book.title}")
        return f"Source rows unmatched: {len(unmatched_rows):,}; catalogue books unmatched: {unmatched_books.count():,}."
