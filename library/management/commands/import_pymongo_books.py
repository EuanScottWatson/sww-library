"""
Reconcile the original PyMongo reading export with the local catalogue.
"""

import ast
import json
import re

from datetime import date
from pathlib import Path
from typing import Any

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from library.author_registry import AuthorRegistry
from library.models import Book, ReadingRecord
from library.openlibrary import MatchResult, edition_summary, find_best_edition, normalise


MONTHS = {name: number for number, name in enumerate(
    ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1
)}


def source_authors(value: str) -> list[str]:
    """
    Split the simple joint author names found in the source export.

    Args:
        value: Author field from a source record.

    Returns:
        One or more author names.
    """
    return [part.strip() for part in re.split(r"\s+(?:&|and)\s+", value) if part.strip()]


class Command(BaseCommand):
    """
    Match source books to editions while retaining reading records.

    Args:
        source: Original PyMongo text export supplied on the command line.
        dry_run: Report matches without changing the database.

    Returns:
        A report and updated catalogue when dry_run is false.
    """

    help = "Reconcile a PyMongo book export with Open Library without deleting reading history."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register the source path and dry run option.

        Args:
            parser: Django command argument parser.

        Returns:
            The parser with command arguments registered.
        """
        parser.add_argument("source", type=Path)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--limit", type=int)
        return parser

    def read_source(self, source: Path) -> list[dict[str, Any]]:
        """
        Parse the original Python style MongoDB export without evaluation.

        Args:
            source: Path to the exported list of reading records.

        Returns:
            Parsed source records.
        """
        try:
            raw = source.read_text(encoding="utf-8")
            cleaned = re.sub(r"'[_]id': ObjectId\('[0-9a-f]+'\),?\s*", "", raw)
            records = ast.literal_eval(cleaned)
        except (OSError, ValueError, SyntaxError) as exc:
            raise CommandError(f"Cannot parse {source}: {exc}") from exc
        if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
            raise CommandError("The export must contain a list of book records.")
        return records

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Resolve editions and update books and reading events atomically.

        Args:
            args: Unused positional command arguments.
            options: Parsed source path, dry run flag, and optional limit.

        Returns:
            A summary printed to the command output.
        """
        rows = self.read_source(options["source"])
        authors = AuthorRegistry()
        if options.get("limit"):
            rows = rows[:options["limit"]]
        user, _ = User.objects.get_or_create(username="euan", defaults={"first_name": "Euan"})
        previous = {record.source_book_num: record for record in ReadingRecord.objects.select_related("book").filter(
            user=user, source_book_num__in=[row["book_num"] for row in rows]
        )}
        resolved: dict[tuple[str, str], MatchResult] = {}
        lookup_errors: dict[tuple[str, str], str] = {}
        used_isbns: dict[str, tuple[str, str]] = {}
        report: list[dict[str, Any]] = []
        for row in rows:
            key = (normalise(row["title"]), normalise(row["author"]))
            if key not in resolved:
                try:
                    current = previous.get(row["book_num"])
                    resolved[key] = find_best_edition(row, current.book.openlibrary_work_id if current else None)
                    if resolved[key].matched:
                        candidate_isbn = edition_summary(resolved[key].edition).isbn13
                        if candidate_isbn and candidate_isbn in used_isbns and used_isbns[candidate_isbn] != key:
                            resolved[key] = MatchResult(None, None, None, 0)
                            lookup_errors[key] = f"ISBN {candidate_isbn} was matched to another source book"
                        elif candidate_isbn:
                            used_isbns[candidate_isbn] = key
                except Exception as exc:
                    resolved[key] = MatchResult(None, None, None, 0)
                    lookup_errors[key] = str(exc)
                self.stdout.write(f"{len(resolved)}: {row['title']} — {'matched' if resolved[key].matched else 'source metadata'}")
            result = resolved[key]
            summary = edition_summary(result.edition) if result.matched else None
            report.append({"book_num": row["book_num"], "title": row["title"], "status": "matched" if result.matched else "needs-review",
                           "score": result.score, "isbn13": summary.isbn13 if summary else None, "edition_id": summary.id if summary else None,
                           **({"error": lookup_errors[key]} if key in lookup_errors else {})})
        report_path = Path("data/import-report.json")
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        if options["dry_run"]:
            return f"Dry run: {sum(item.matched for item in resolved.values()):,} matched; see {report_path}"

        catalogue: dict[tuple[str, str], Book] = {}
        with transaction.atomic():
            matched_numbers = [
                row["book_num"] for row in rows
                if resolved[(normalise(row["title"]), normalise(row["author"]))].matched
            ]
            Book.objects.filter(
                reading_records__user=user,
                reading_records__source_book_num__in=matched_numbers,
                edition_locked=False,
                goodreads_book_id__isnull=True,
            ).update(isbn13=None)
            for row in rows:
                key = (normalise(row["title"]), normalise(row["author"]))
                result = resolved[key]
                summary = edition_summary(result.edition) if result.matched else None
                existing = previous.get(row["book_num"])
                book = catalogue.get(key) or (existing.book if existing else None)
                if book is None:
                    book = Book()
                if key not in catalogue and not book.edition_locked and not book.goodreads_book_id:
                    book.title = row["title"].strip()
                    book.page_count = row.get("total_pages") or (summary.pages if summary else None)
                    book.published_year = row.get("year_published") if (row.get("year_published") or 0) > 1850 else None
                    if summary:
                        book.isbn13 = summary.isbn13
                        book.openlibrary_work_id = result.work_id or ""
                        book.openlibrary_edition_id = summary.id
                        book.publisher = summary.publisher
                        if not book.cover_locked:
                            book.cover_url = summary.cover_url
                        description = (result.work or {}).get("description", "")
                        book.synopsis = description.get("value", "") if isinstance(description, dict) else description
                    book.save()
                    book.authors.set([authors.get_or_create(name) for name in source_authors(row["author"])])
                catalogue[key] = book
                if book.goodreads_book_id:
                    continue
                pages_read, pages_left = row.get("pages_read") or 0, row.get("pages_left") or 0
                status = ReadingRecord.Status.READ if pages_left == 0 and row.get("year_finished") else ReadingRecord.Status.READING if pages_read else ReadingRecord.Status.WANT
                finished = date(row["year_finished"], MONTHS.get(row.get("month_finished"), 1), 1) if row.get("year_finished") else None
                record = existing or ReadingRecord(source_book_num=row["book_num"], user=user)
                record.book = book
                record.status = status
                record.rating = row.get("rating")
                record.finished_on = finished
                record.current_page = pages_read or None
                record.save()
        return f"Updated {len(catalogue):,} books and {len(rows):,} reading records; see {report_path}"
